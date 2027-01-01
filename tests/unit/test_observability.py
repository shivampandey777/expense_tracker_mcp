from __future__ import annotations

import logging
import re

import pytest
from fastmcp.exceptions import ToolError
from sqlalchemy.exc import SQLAlchemyError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

from expense_tracker_mcp.domain.errors import ValidationError
from expense_tracker_mcp.observability.context import (
    get_request_id,
    reset_request_id,
    set_request_id,
)
from expense_tracker_mcp.observability.metrics import Metrics
from expense_tracker_mcp.observability.middleware import (
    RequestObservabilityMiddleware,
    path_group,
)
from expense_tracker_mcp.tools.common import tool_errors


def _make_app() -> Starlette:
    async def ok(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True})

    async def boom(_: Request) -> Response:
        raise RuntimeError("simulated crash with Bearer super-secret-token")

    async def api_boom(_: Request) -> Response:
        raise RuntimeError("simulated api crash with postgresql://user:pass@db/x")

    async def denied(request: Request) -> Response:
        if request.headers.get("x-forbidden"):
            return Response(status_code=403)
        return Response(
            status_code=401,
            headers={"WWW-Authenticate": 'Bearer scope="read:user"'},
        )

    app = Starlette(
        routes=[
            Route("/ok", ok, methods=["GET"]),
            Route("/boom", boom, methods=["GET"]),
            Route("/api/boom", api_boom, methods=["GET"]),
            Route("/mcp", denied, methods=["GET", "POST"]),
        ]
    )
    app.add_middleware(
        RequestObservabilityMiddleware, base_url="https://expense.example.test"
    )
    return app


def test_path_group_maps_routes_to_low_cardinality_labels() -> None:
    assert path_group("/mcp") == "mcp"
    assert path_group("/.well-known/oauth-authorization-server") == "oauth"
    assert path_group("/token") == "oauth"
    assert path_group("/api/dashboard/overview") == "dashboard_api"
    assert path_group("/api/status") == "health"
    assert path_group("/livez") == "health"
    assert path_group("/logo.svg") == "static"
    assert path_group("/dashboard/login") == "dashboard"
    assert path_group("/troubleshoot") == "pages"


def test_request_id_is_generated_echoed_and_validated() -> None:
    app = _make_app()
    with TestClient(app) as client:
        first = client.get("/ok")
        generated = first.headers["x-request-id"]
        assert re.fullmatch(r"[0-9a-f]{32}", generated)

        echoed = client.get("/ok", headers={"X-Request-ID": "trace-123_abc"})
        assert echoed.headers["x-request-id"] == "trace-123_abc"

        invalid = client.get("/ok", headers={"X-Request-ID": "bad id with spaces!"})
        assert invalid.headers["x-request-id"] != "bad id with spaces!"
        assert re.fullmatch(r"[0-9a-f]{32}", invalid.headers["x-request-id"])


def test_unhandled_json_error_is_actionable_and_redacted(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _make_app()
    caplog.set_level(
        logging.ERROR, logger="expense_tracker_mcp.observability.middleware"
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(
            "/api/boom", headers={"X-Request-ID": "req-api-boom"}
        )
    assert response.status_code == 500
    assert response.headers["x-request-id"] == "req-api-boom"
    payload = response.json()
    assert payload["error"] == "service_unavailable"
    assert "retry" in payload["hint"].lower()
    assert payload["troubleshooting_url"] == "https://expense.example.test/troubleshoot"
    assert payload["request_id"] == "req-api-boom"
    assert "postgresql://user:pass@db/x" not in response.text


def test_unhandled_html_error_is_actionable(caplog: pytest.LogCaptureFixture) -> None:
    app = _make_app()
    caplog.set_level(logging.ERROR)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")
    assert response.status_code == 500
    assert "Something went wrong" in response.text
    assert "Troubleshooting steps" in response.text
    assert "Reference:" in response.text
    assert response.headers["x-request-id"] in response.text
    assert "super-secret-token" not in response.text


def test_mcp_401_becomes_actionable_json_with_www_authenticate() -> None:
    app = _make_app()
    with TestClient(app) as client:
        response = client.post("/mcp", headers={"X-Request-ID": "req-mcp-401"})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == 'Bearer scope="read:user"'
    assert response.headers["x-request-id"] == "req-mcp-401"
    assert response.headers["content-type"].startswith("application/json")
    payload = response.json()
    assert payload["error"] == "unauthorized"
    assert "Reconnect" in payload["hint"]
    assert payload["connector_url"] == "https://expense.example.test/mcp"
    assert payload["troubleshooting_url"] == "https://expense.example.test/troubleshoot"
    assert payload["request_id"] == "req-mcp-401"


def test_mcp_403_becomes_forbidden_json() -> None:
    app = _make_app()
    with TestClient(app) as client:
        response = client.post("/mcp", headers={"x-forbidden": "1"})
    assert response.status_code == 403
    payload = response.json()
    assert payload["error"] == "forbidden"
    assert "scope" in payload["hint"]


def test_metrics_snapshot_and_prometheus_output() -> None:
    metrics = Metrics()
    metrics.record_request("mcp")
    metrics.record_request("health")
    metrics.record_response(200)
    metrics.record_response(401)
    metrics.increment_auth_failure()
    metrics.increment_rate_limited()
    metrics.increment_tool_error("domain")
    metrics.increment_unhandled_error()
    snapshot = metrics.snapshot()
    assert snapshot["requests_total"] == 2
    assert snapshot["responses_total"] == 2
    assert snapshot["status_classes"] == {"2xx": 1, "4xx": 1}
    assert snapshot["route_groups"] == {"health": 1, "mcp": 1}
    assert snapshot["auth_failures_total"] == 1
    assert snapshot["rate_limited_total"] == 1
    assert snapshot["tool_errors_total"] == 1
    assert snapshot["tool_error_kinds"] == {"domain": 1}
    assert snapshot["unhandled_errors_total"] == 1
    prometheus = metrics.prometheus()
    assert "expense_tracker_requests_total 2" in prometheus
    assert (
        'expense_tracker_responses_by_class_total{status_class="4xx"} 1'
        in prometheus
    )
    assert 'expense_tracker_requests_by_group_total{group="mcp"} 1' in prometheus
    assert 'expense_tracker_tool_errors_by_kind_total{kind="domain"} 1' in prometheus


def test_tool_errors_preserves_domain_and_tool_errors() -> None:
    with pytest.raises(ToolError, match="amount"), tool_errors():
        raise ValidationError("amount must be greater than zero")

    with pytest.raises(ToolError, match="custom tool error"), tool_errors():
        raise ToolError("custom tool error")


def test_tool_errors_maps_database_failure_with_hint_and_reference(
    caplog: pytest.LogCaptureFixture,
) -> None:
    token = set_request_id("req-db-1")
    try:
        caplog.set_level(logging.ERROR, logger="expense_tracker_mcp.tools.common")
        with pytest.raises(ToolError) as exc_info, tool_errors():
            raise SQLAlchemyError("secret-select-detail")
    finally:
        reset_request_id(token)
    message = str(exc_info.value)
    assert "database is temporarily unavailable" in message
    assert "30 seconds" in message
    assert "reconnect" in message.lower()
    assert "Reference: req-db-1" in message
    assert "secret-select-detail" not in message
    assert "secret-select-detail" not in caplog.text


def test_tool_errors_maps_unexpected_failure_with_hint(
    caplog: pytest.LogCaptureFixture,
) -> None:
    token = set_request_id("req-unexpected-1")
    try:
        caplog.set_level(logging.ERROR, logger="expense_tracker_mcp.tools.common")
        with pytest.raises(ToolError) as exc_info, tool_errors():
            raise RuntimeError("unexpected internal detail")
    finally:
        reset_request_id(token)
    message = str(exc_info.value)
    assert "unexpected error" in message
    assert "retry" in message.lower()
    assert "Reference: req-unexpected-1" in message
    assert "unexpected internal detail" not in message


def test_tool_errors_uses_active_request_id_context() -> None:
    token = set_request_id("ctx-123")
    try:
        assert get_request_id() == "ctx-123"
    finally:
        reset_request_id(token)
    assert get_request_id() is None

