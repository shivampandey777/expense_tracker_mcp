"""Structured logging and redaction helpers."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime

from .context import get_request_id

_ACCESS_PATH_INDEX = 2

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "color_message",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)

_REDACTION_PATTERNS = (
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1[REDACTED]"),
    (
        re.compile(
            r"(?i)((?:access_token|refresh_token|id_token|client_secret|code|"
            r"password|api_key|apikey|secret)=)[^&\s\"']+"
        ),
        r"\1[REDACTED]",
    ),
    (
        # DSNs or URLs that embed credentials, e.g. postgresql://user:pass@host.
        re.compile(
            r"(?i)([a-z][a-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@"
        ),
        r"\1[REDACTED]@",
    ),
    (
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9_]{10,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        "[REDACTED]",
    ),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"),
        "[REDACTED]",
    ),
)

_SENSITIVE_EXTRA_KEYS = frozenset(
    {
        "authorization",
        "cookie",
        "token",
        "access_token",
        "refresh_token",
        "id_token",
        "code",
        "state",
        "secret",
        "client_secret",
        "password",
        "headers",
        "body",
        "query",
        "query_string",
    }
)


def _redact_extra_value(key: str, value: object) -> object:
    if key.lower() in _SENSITIVE_EXTRA_KEYS:
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return redact_text(str(value))


def redact_text(text: str) -> str:
    redacted = text
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class QueryStringRedactionFilter(logging.Filter):
    """Strip query strings from access-log paths.

    OAuth callbacks carry authorization codes and state in the query string; those
    values must never be written to logs.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) > _ACCESS_PATH_INDEX:
            path = str(args[_ACCESS_PATH_INDEX])
            if "?" in path:
                updated = list(args)
                updated[_ACCESS_PATH_INDEX] = path.split("?", 1)[0]
                record.args = tuple(updated)
        return True


class SensitiveDataFilter(logging.Filter):
    """Redact bearer tokens, OAuth codes/secrets, GitHub tokens, and JWTs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        record.msg = redact_text(message)
        record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log record for Render log search."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }
        for key, value in record.__dict__.items():
            if key in _STANDARD_RECORD_ATTRS or key.startswith("_"):
                continue
            payload[key] = _redact_extra_value(key, value)
        if "request_id" not in payload:
            active_request_id = get_request_id()
            if active_request_id:
                payload["request_id"] = active_request_id
        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SensitiveDataFilter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    access_logger = logging.getLogger("uvicorn.access")
    if not any(
        isinstance(existing, QueryStringRedactionFilter)
        for existing in access_logger.filters
    ):
        # Only the query-string filter is safe here: uvicorn's AccessFormatter
        # unpacks record.args and requires the original five-tuple shape.
        access_logger.addFilter(QueryStringRedactionFilter())
