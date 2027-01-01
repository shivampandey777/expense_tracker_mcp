"""Small in-process metrics registry for the single-instance free deployment.

Counters are aggregate and never include user IDs, tokens, paths with query
strings, or message content. They are exposed at ``/metrics`` (Prometheus text)
and summarised at ``/api/status``.
"""

from __future__ import annotations

import threading
import time
from typing import Any


class Metrics:
    """Thread-safe process metrics for request, auth, and tool outcomes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_monotonic = time.monotonic()
        self.requests_total = 0
        self.responses_total = 0
        self.status_classes: dict[str, int] = {}
        self.route_groups: dict[str, int] = {}
        self.auth_failures_total = 0
        self.rate_limited_total = 0
        self.unhandled_errors_total = 0
        self.tool_errors_total = 0
        self.tool_error_kinds: dict[str, int] = {}

    def record_request(self, route_group: str) -> None:
        with self._lock:
            self.requests_total += 1
            self.route_groups[route_group] = (
                self.route_groups.get(route_group, 0) + 1
            )

    def record_response(self, status_code: int) -> None:
        status_class = f"{status_code // 100}xx"
        with self._lock:
            self.responses_total += 1
            self.status_classes[status_class] = (
                self.status_classes.get(status_class, 0) + 1
            )

    def increment_auth_failure(self) -> None:
        with self._lock:
            self.auth_failures_total += 1

    def increment_rate_limited(self) -> None:
        with self._lock:
            self.rate_limited_total += 1

    def increment_unhandled_error(self) -> None:
        with self._lock:
            self.unhandled_errors_total += 1

    def increment_tool_error(self, kind: str) -> None:
        with self._lock:
            self.tool_errors_total += 1
            self.tool_error_kinds[kind] = self.tool_error_kinds.get(kind, 0) + 1

    @property
    def uptime_seconds(self) -> float:
        return max(0.0, time.monotonic() - self._started_monotonic)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "requests_total": self.requests_total,
                "responses_total": self.responses_total,
                "status_classes": dict(sorted(self.status_classes.items())),
                "route_groups": dict(sorted(self.route_groups.items())),
                "auth_failures_total": self.auth_failures_total,
                "rate_limited_total": self.rate_limited_total,
                "unhandled_errors_total": self.unhandled_errors_total,
                "tool_errors_total": self.tool_errors_total,
                "tool_error_kinds": dict(sorted(self.tool_error_kinds.items())),
                "uptime_seconds": round(self.uptime_seconds, 3),
            }

    def prometheus(self) -> str:
        snapshot = self.snapshot()
        lines = [
            "# HELP expense_tracker_requests_total HTTP requests received.",
            "# TYPE expense_tracker_requests_total counter",
            f"expense_tracker_requests_total {snapshot['requests_total']}",
            "# HELP expense_tracker_responses_total HTTP responses completed.",
            "# TYPE expense_tracker_responses_total counter",
            f"expense_tracker_responses_total {snapshot['responses_total']}",
            "# HELP expense_tracker_uptime_seconds Process uptime in seconds.",
            "# TYPE expense_tracker_uptime_seconds gauge",
            f"expense_tracker_uptime_seconds {snapshot['uptime_seconds']}",
            "# HELP expense_tracker_auth_failures_total Unauthorized MCP requests.",
            "# TYPE expense_tracker_auth_failures_total counter",
            f"expense_tracker_auth_failures_total "
            f"{snapshot['auth_failures_total']}",
            "# HELP expense_tracker_rate_limited_total Rate-limited requests.",
            "# TYPE expense_tracker_rate_limited_total counter",
            f"expense_tracker_rate_limited_total "
            f"{snapshot['rate_limited_total']}",
            "# HELP expense_tracker_unhandled_errors_total Unhandled requests.",
            "# TYPE expense_tracker_unhandled_errors_total counter",
            f"expense_tracker_unhandled_errors_total "
            f"{snapshot['unhandled_errors_total']}",
            "# HELP expense_tracker_tool_errors_total MCP tool errors.",
            "# TYPE expense_tracker_tool_errors_total counter",
            f"expense_tracker_tool_errors_total {snapshot['tool_errors_total']}",
        ]
        for status_class, count in snapshot["status_classes"].items():
            lines.append(
                "expense_tracker_responses_by_class_total"
                f'{{status_class="{status_class}"}} {count}'
            )
        for route_group, count in snapshot["route_groups"].items():
            lines.append(
                f'expense_tracker_requests_by_group_total{{group="{route_group}"}} '
                f"{count}"
            )
        for kind, count in snapshot["tool_error_kinds"].items():
            lines.append(
                f'expense_tracker_tool_errors_by_kind_total{{kind="{kind}"}} '
                f"{count}"
            )
        return "\n".join(lines) + "\n"


METRICS = Metrics()
