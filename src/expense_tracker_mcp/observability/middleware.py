"""ASGI middleware for request IDs, structured logs, metrics, and safe errors."""

from __future__ import annotations

import html
import json
import logging
import re
import time
import uuid
from typing import Any

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .context import reset_request_id, set_request_id
from .metrics import METRICS, Metrics

logger = logging.getLogger(__name__)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_JSON_API_PREFIXES = ("/api/", "/.well-known/")
_JSON_EXACT_PATHS = frozenset({"/mcp", "/register", "/authorize", "/token"})


def path_group(path: str) -> str:
    """Map a request path to a low-cardinality route group label."""
    if path == "/mcp" or path.startswith("/mcp/"):
        return "mcp"
    if (
        path.startswith("/.well-known/")
        or path in {"/register", "/authorize", "/token"}
        or path.startswith("/auth/")
        or path.startswith("/consent")
    ):
        return "oauth"
    if path in {"/healthz", "/livez", "/metrics", "/api/status"}:
        return "health"
    if path.startswith("/api/dashboard/"):
        return "dashboard_api"
    if path.startswith("/api/"):
        return "api"
    if path.startswith("/dashboard"):
        return "dashboard"
    if path.startswith("/static/") or path in {"/logo.svg", "/favicon.ico"}:
        return "static"
    return "pages"


def _with_request_id(message: Message, request_id: str) -> Message:
    headers = [
        (key, value)
        for key, value in message.get("headers", [])
        if key.lower() != b"x-request-id"
    ]
    headers.append((b"x-request-id", request_id.encode("ascii")))
    updated = dict(message)
    updated["headers"] = headers
    return updated


def _auth_error_payload(
    status_code: int,
    *,
    request_id: str,
    connector_url: str,
    troubleshooting_url: str,
) -> dict[str, Any]:
    if status_code == 403:
        code = "forbidden"
        message = "This connector is not allowed to access Expense Tracker MCP."
        hint = (
            "Reconnect the Expense Tracker connector and approve the requested "
            "read:user scope. If it still fails, open the troubleshooting page."
        )
    else:
        code = "unauthorized"
        message = "This connector is not signed in to Expense Tracker MCP."
        hint = (
            "Reconnect the Expense Tracker connector using the connector URL, "
            "complete GitHub sign-in, then retry in a new chat. If you just "
            "reconnected, close and reopen the chat so the client refreshes tools."
        )
    return {
        "error": code,
        "message": message,
        "hint": hint,
        "connector_url": connector_url,
        "troubleshooting_url": troubleshooting_url,
        "request_id": request_id,
    }


def _auth_response_start(
    message: Message, body: bytes, *, request_id: str
) -> Message:
    headers = [
        (key, value)
        for key, value in message.get("headers", [])
        if key.lower()
        not in {
            b"content-length",
            b"content-encoding",
            b"transfer-encoding",
            b"content-type",
            b"x-request-id",
        }
    ]
    headers.extend(
        [
            (b"content-type", b"application/json; charset=utf-8"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"x-request-id", request_id.encode("ascii")),
            (b"cache-control", b"no-store"),
        ]
    )
    updated = dict(message)
    updated["headers"] = headers
    return updated


class RequestObservabilityMiddleware:
    """Attach request IDs, emit one structured log line per request, count metrics.

    Also converts empty FastMCP ``401``/``403`` responses on ``/mcp`` into
    actionable JSON (keeping the original ``WWW-Authenticate`` header intact)
    and turns unhandled exceptions into safe, actionable responses.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        base_url: str,
        metrics: Metrics = METRICS,
    ) -> None:
        self.app = app
        self.base_url = base_url.rstrip("/")
        self.connector_url = f"{self.base_url}/mcp"
        self.troubleshooting_url = f"{self.base_url}/troubleshoot"
        self.metrics = metrics

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        incoming = headers.get("x-request-id", "").strip()
        request_id = (
            incoming if _REQUEST_ID_RE.fullmatch(incoming) else uuid.uuid4().hex
        )
        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["request_id"] = request_id
        token = set_request_id(request_id)

        method = str(scope.get("method", "GET"))
        path = str(scope.get("path", ""))
        group = path_group(path)
        self.metrics.record_request(group)
        started = time.perf_counter()

        status_code = 0
        forwarded_started = False
        intercept_auth = False
        raw_status = 0
        buffered_start: Message | None = None
        buffered_body: list[bytes] = []

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, forwarded_started, intercept_auth
            nonlocal raw_status, buffered_start
            message_type = message.get("type")
            if message_type == "http.response.start":
                raw_status = int(message.get("status", 0))
                if path == "/mcp" and raw_status in (401, 403):
                    intercept_auth = True
                    buffered_start = message
                    buffered_body.clear()
                    return
                status_code = raw_status
                forwarded_started = True
                await send(_with_request_id(message, request_id))
                return
            if message_type == "http.response.body":
                if intercept_auth:
                    body = message.get("body", b"")
                    if body:
                        buffered_body.append(bytes(body))
                    if not message.get("more_body", False):
                        payload = _auth_error_payload(
                            raw_status,
                            request_id=request_id,
                            connector_url=self.connector_url,
                            troubleshooting_url=self.troubleshooting_url,
                        )
                        response_body = json.dumps(payload).encode("utf-8")
                        start = _auth_response_start(
                            buffered_start or {},
                            response_body,
                            request_id=request_id,
                        )
                        status_code = raw_status
                        forwarded_started = True
                        intercept_auth = False
                        await send(start)
                        await send(
                            {
                                "type": "http.response.body",
                                "body": response_body,
                                "more_body": False,
                            }
                        )
                    return
                await send(message)
                return
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            self.metrics.increment_unhandled_error()
            logger.exception(
                "unhandled_request_error",
                extra={
                    "event": "unhandled_request_error",
                    "request_id": request_id,
                    "method": method,
                    "path": path,
                    "route_group": group,
                },
            )
            if forwarded_started:
                raise
            status_code = 500
            await self._send_unhandled(scope, receive, send, request_id=request_id)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 2)
            reset_request_id(token)
            if status_code:
                self.metrics.record_response(status_code)
                log_method = (
                    logger.debug
                    if group in {"static", "health"} and status_code < 400
                    else logger.info
                )
                log_method(
                    "http_request",
                    extra={
                        "event": "http_request",
                        "request_id": request_id,
                        "method": method,
                        "path": path,
                        "route_group": group,
                        "status_code": status_code,
                        "duration_ms": duration_ms,
                    },
                )
                if status_code == 429:
                    self.metrics.increment_rate_limited()
                if path == "/mcp" and status_code in (401, 403):
                    self.metrics.increment_auth_failure()
                    logger.warning(
                        "mcp_auth_failure",
                        extra={
                            "event": "mcp_auth_failure",
                            "request_id": request_id,
                            "method": method,
                            "path": path,
                            "status_code": status_code,
                            "hint": (
                                "Connector token missing, expired, or rejected. "
                                "Reconnect the Expense Tracker connector in the "
                                "client, then retry in a new chat."
                            ),
                        },
                    )

    async def _send_unhandled(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        *,
        request_id: str,
    ) -> None:
        path = str(scope.get("path", ""))
        if path in _JSON_EXACT_PATHS or path.startswith(_JSON_API_PREFIXES):
            body = json.dumps(
                {
                    "error": "service_unavailable",
                    "message": (
                        "Expense Tracker MCP hit an unexpected server error "
                        "while handling this request."
                    ),
                    "hint": (
                        "Please retry in a few seconds. If it keeps happening, "
                        "reconnect the Expense Tracker connector and open the "
                        "troubleshooting page with the reference ID below."
                    ),
                    "troubleshooting_url": self.troubleshooting_url,
                    "request_id": request_id,
                }
            ).encode("utf-8")
            content_type = "application/json; charset=utf-8"
        else:
            safe_request_id = html.escape(request_id)
            body = (
                "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" "
                "content=\"width=device-width, initial-scale=1\">"
                "<title>Something went wrong — Expense Tracker MCP</title>"
                "<link rel=\"icon\" type=\"image/svg+xml\" href=\"/logo.svg\">"
                "<link rel=\"stylesheet\" href=\"/static/site.css\"></head>"
                "<body class=\"error-page\"><main class=\"error-card\">"
                "<img src=\"/logo.svg\" alt=\"Expense Tracker MCP\" width=\"72\" "
                "height=\"72\"><h1>Something went wrong</h1>"
                "<p>Expense Tracker MCP hit an unexpected server error. Please "
                "retry in a few seconds. If it keeps happening, reconnect the "
                "connector and open the troubleshooting page.</p>"
                f"<p class=\"micro-copy\">Reference: {safe_request_id}</p>"
                "<div class=\"error-actions\">"
                "<a class=\"btn btn-primary\" href=\"/troubleshoot\">"
                "Troubleshooting steps</a>"
                "<a class=\"btn btn-outline\" href=\"/\">Back to home</a>"
                "</div></main></body></html>"
            ).encode()
            content_type = "text/html; charset=utf-8"

        headers = [
            (b"content-type", content_type.encode("ascii")),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"x-request-id", request_id.encode("ascii")),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
        ]
        if content_type.startswith("text/html"):
            headers.append(
                (
                    b"content-security-policy",
                    b"default-src 'self'; img-src 'self' data:; "
                    b"style-src 'self' 'unsafe-inline'; script-src 'self'; "
                    b"connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                    b"form-action 'self'",
                )
            )
        await send(
            {
                "type": "http.response.start",
                "status": 500,
                "headers": headers,
            }
        )
        await send(
            {
                "type": "http.response.body",
                "body": body,
                "more_body": False,
            }
        )
