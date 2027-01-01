from __future__ import annotations

from starlette.testclient import TestClient

from conftest import MCP_HEADERS, MCP_INITIALIZE_BODY
from expense_tracker_mcp import __version__
from expense_tracker_mcp.app import create_http_app


def test_livez_status_metrics_and_troubleshoot_endpoints(
    dev_settings_factory,
) -> None:
    settings = dev_settings_factory()
    app = create_http_app(settings)
    with TestClient(app) as client:
        live = client.get("/livez", headers={"X-Request-ID": "req-livez-1"})
        assert live.status_code == 200
        assert live.headers["x-request-id"] == "req-livez-1"
        live_payload = live.json()
        assert live_payload["status"] == "ok"
        assert live_payload["version"] == __version__
        assert live_payload["request_id"] == "req-livez-1"

        status = client.get("/api/status")
        assert status.status_code == 200
        status_payload = status.json()
        assert status_payload["status"] == "ok"
        assert status_payload["version"] == __version__
        assert status_payload["connector_url"] == f"{settings.base_url}/mcp"
        assert status_payload["troubleshooting_url"] == (
            f"{settings.base_url}/troubleshoot"
        )
        assert status_payload["checks"] == {"liveness": "ok"}
        assert "metrics" in status_payload
        assert status_payload["request_id"] == status.headers["x-request-id"]
        for key in (
            "requests_total",
            "responses_total",
            "auth_failures_total",
            "rate_limited_total",
            "unhandled_errors_total",
            "tool_errors_total",
            "uptime_seconds",
        ):
            assert key in status_payload["metrics"]

        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert metrics.headers["content-type"].startswith("text/plain")
        assert "expense_tracker_requests_total" in metrics.text
        assert "expense_tracker_responses_total" in metrics.text
        assert "expense_tracker_uptime_seconds" in metrics.text
        assert "expense_tracker_tool_errors_total" in metrics.text

        troubleshoot = client.get("/troubleshoot")
        assert troubleshoot.status_code == 200
        assert "If Claude cannot call the connector" in troubleshoot.text
        assert f"{settings.base_url}/mcp" in troubleshoot.text
        assert "/static/troubleshoot.js" in troubleshoot.text
        assert "/api/status" in troubleshoot.text

        script = client.get("/static/troubleshoot.js")
        assert script.status_code == 200
        assert "loadStatus" in script.text

        landing = client.get("/")
        assert landing.status_code == 200
        assert "/troubleshoot" in landing.text
        assert "Having connection trouble?" in landing.text

        callback = client.get(
            "/dashboard/callback?code=abc&state=xyz",
            headers={"X-Request-ID": "req-error-page-1"},
        )
        assert callback.status_code == 400
        assert "Reference: req-error-page-1" in callback.text
        assert "/troubleshoot" in callback.text


def test_mcp_401_is_actionable_json_with_request_id(dev_settings_factory) -> None:
    settings = dev_settings_factory()
    app = create_http_app(settings)
    with TestClient(app) as client:
        response = client.post(
            "/mcp",
            json=MCP_INITIALIZE_BODY,
            headers={**MCP_HEADERS, "X-Request-ID": "req-mcp-live-1"},
        )
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer ")
    assert response.headers["x-request-id"] == "req-mcp-live-1"
    payload = response.json()
    assert payload["error"] == "unauthorized"
    assert "Reconnect" in payload["hint"]
    assert payload["connector_url"] == f"{settings.base_url}/mcp"
    assert payload["troubleshooting_url"] == f"{settings.base_url}/troubleshoot"
    assert payload["request_id"] == "req-mcp-live-1"


def test_rate_limit_response_is_actionable_and_health_is_exempt(
    dev_settings_factory,
) -> None:
    settings = dev_settings_factory(rate_limit_ip_per_minute=1)
    app = create_http_app(settings)
    with TestClient(app) as client:
        assert client.get("/api/status").status_code == 200
        limited = client.get("/api/status")
        assert limited.status_code == 429
        assert int(limited.headers["Retry-After"]) >= 1
        payload = limited.json()
        assert payload["error"] == "rate_limited"
        assert "wait" in payload["hint"].lower()
        assert payload["request_id"] == limited.headers["x-request-id"]
        # Liveness and the keep-alive logo do not consume the IP budget.
        assert client.get("/livez").status_code == 200
        assert client.get("/logo.svg").status_code == 200


def test_web_api_error_includes_request_id_and_hint(dev_settings_factory) -> None:
    settings = dev_settings_factory()
    app = create_http_app(settings)
    with TestClient(app) as client:
        response = client.get(
            "/api/dashboard/overview", headers={"X-Request-ID": "req-api-401"}
        )
    assert response.status_code == 401
    assert response.headers["x-request-id"] == "req-api-401"
    payload = response.json()
    assert payload["error"] == "Not authenticated"
    assert payload["code"] == "not_authenticated"
    assert "reconnect" in payload["hint"].lower()
    assert payload["request_id"] == "req-api-401"
