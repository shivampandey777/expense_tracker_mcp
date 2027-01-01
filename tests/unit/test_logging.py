from __future__ import annotations

import json
import logging
import sys

from expense_tracker_mcp.observability.logging import (
    JsonFormatter,
    QueryStringRedactionFilter,
    SensitiveDataFilter,
    redact_text,
)


def make_access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=(("127.0.0.1", 12345), "GET", path, "1.1", 302),
        exc_info=None,
    )


def test_query_string_is_removed_from_access_log_paths() -> None:
    record = make_access_record("/auth/callback?code=secret-code&state=secret-state")
    assert QueryStringRedactionFilter().filter(record) is True
    # uvicorn's AccessFormatter unpacks five args; keep that shape intact.
    assert isinstance(record.args, tuple) and len(record.args) == 5
    formatted = record.getMessage()
    assert "code=secret-code" not in formatted
    assert "state=secret-state" not in formatted
    assert "/auth/callback" in formatted


def test_paths_without_query_string_are_untouched() -> None:
    record = make_access_record("/mcp")
    assert QueryStringRedactionFilter().filter(record) is True
    assert "/mcp" in record.getMessage()


def test_filter_tolerates_unexpected_args() -> None:
    record = logging.LogRecord(
        name="x",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    assert QueryStringRedactionFilter().filter(record) is True
    assert record.getMessage() == "hello world"


def test_sensitive_values_are_redacted_from_text() -> None:
    fake_github_token = "ghp" + "_" + "a" * 36
    fake_jwt = (
        "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0." + "sig12345"
    )
    raw = (
        "Authorization: Bearer abc.def-ghi_123 "
        "callback /auth?code=secret-code&state=ok "
        "access_token=super-secret-token "
        f"token {fake_github_token} jwt {fake_jwt}"
    )
    redacted = redact_text(raw)
    for secret in (
        "abc.def-ghi_123",
        "secret-code",
        "super-secret-token",
        fake_github_token,
        fake_jwt,
    ):
        assert secret not in redacted
    assert "[REDACTED]" in redacted
    assert "state=ok" in redacted


def test_sensitive_filter_scrubs_record_message_and_args() -> None:
    record = logging.LogRecord(
        name="app",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="upstream failed with %s",
        args=("Bearer top-secret-token",),
        exc_info=None,
    )
    assert SensitiveDataFilter().filter(record) is True
    assert "top-secret-token" not in record.getMessage()
    assert "[REDACTED]" in record.getMessage()


def test_json_formatter_emits_structured_line() -> None:
    record = logging.LogRecord(
        name="expense_tracker_mcp.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    line = JsonFormatter().format(record)
    payload = json.loads(line)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "expense_tracker_mcp.test"
    assert payload["message"] == "hello world"
    assert "timestamp" in payload


def test_json_formatter_includes_and_redacts_extra_fields() -> None:
    record = logging.LogRecord(
        name="expense_tracker_mcp.http",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="http_request",
        args=(),
        exc_info=None,
    )
    record.event = "http_request"
    record.request_id = "req-1"
    record.method = "POST"
    record.path = "/mcp"
    record.status_code = 200
    record.duration_ms = 1.5
    record.authorization = "Bearer super-secret-token"
    record.note = "callback /auth?code=secret-code&state=ok"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["event"] == "http_request"
    assert payload["request_id"] == "req-1"
    assert payload["status_code"] == 200
    assert payload["authorization"] == "[REDACTED]"
    assert "super-secret-token" not in json.dumps(payload)
    assert "secret-code" not in payload["note"]


def test_json_formatter_redacts_exception_text() -> None:
    try:
        raise ValueError(
            "failed connecting to postgresql://expense:supersecret@db.example/x "
            "with Bearer super-secret-token"
        )
    except ValueError:
        exc_info = sys.exc_info()
    record = logging.LogRecord(
        name="expense_tracker_mcp.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="failed",
        args=(),
        exc_info=exc_info,
    )
    payload = json.loads(JsonFormatter().format(record))
    assert "exception" in payload
    assert "supersecret" not in payload["exception"]
    assert "super-secret-token" not in payload["exception"]
    assert "[REDACTED]" in payload["exception"]


def test_dsn_credentials_are_redacted_from_text() -> None:
    text = (
        "connect postgresql://expense:supersecret@db.example/x "
        "and postgres://user:otherpass@host/db"
    )
    redacted = redact_text(text)
    assert "supersecret" not in redacted
    assert "otherpass" not in redacted
    assert "[REDACTED]@" in redacted
