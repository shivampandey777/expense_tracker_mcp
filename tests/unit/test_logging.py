from __future__ import annotations

import logging

from expense_tracker_mcp.observability.logging import QueryStringRedactionFilter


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
