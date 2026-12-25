"""Logging setup and redaction helpers."""

from __future__ import annotations

import logging

_ACCESS_PATH_INDEX = 2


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


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    access_logger = logging.getLogger("uvicorn.access")
    if not any(
        isinstance(existing, QueryStringRedactionFilter)
        for existing in access_logger.filters
    ):
        access_logger.addFilter(QueryStringRedactionFilter())
