# Reliability, Observability, and Error Handling

This document explains how the deployed service reports failures, how to diagnose
a user's MCP connection problem, and which failures are server-side versus
client-side.

## Endpoints

| Endpoint | Purpose | Touches database? |
| --- | --- | --- |
| `GET /livez` | Static liveness probe with version and timestamp | No |
| `GET /healthz` | Readiness probe (`SELECT 1` with a 5-second timeout) | Yes |
| `GET /api/status` | Public service metadata, connector/troubleshooting URLs, and an aggregate metrics snapshot | No |
| `GET /metrics` | Prometheus text exposition of the same aggregate counters | No |
| `GET /troubleshoot` | Human-readable recovery guide with a live status panel | Via browser only when opened |

`/livez`, `/healthz`, and `/logo.svg` are exempt from the per-IP rate limit. The
Cloudflare keep-alive Worker targets the static `/logo.svg` route so keeping the
Render Free instance warm never wakes Neon.

## Request correlation

- Every HTTP response includes an `X-Request-ID` header. A valid incoming
  `X-Request-ID` (`A-Z a-z 0-9 . _ : -`, up to 64 characters) is preserved;
  otherwise the server generates a 32-character hex ID.
- Error responses (JSON and HTML, including unhandled 500s and MCP tool errors)
  include the same reference ID in the body so a user can paste it into a bug
  report.
- Structured logs include `request_id`, so searching Render logs for that value
  finds every line for the request.

## Structured logs

Logging is JSON lines (`observability/logging.py`). Important events:

| Event | Fields | Meaning |
| --- | --- | --- |
| `http_request` | `request_id`, `method`, `path` (no query string), `route_group`, `status_code`, `duration_ms` | One line per completed HTTP request (static/health success lines are DEBUG) |
| `mcp_auth_failure` | same + `hint` | `/mcp` returned 401/403; usually a stale/revoked connector token or re-auth needed |
| `tool_database_error` | `request_id`, `error_type` | SQLAlchemy/connection/timeout failure inside an MCP tool; details withheld to avoid user data in logs |
| `tool_unexpected_error` | `request_id`, `error_type` | Unexpected exception inside an MCP tool |
| `unhandled_request_error` | `request_id`, `method`, `path`, `route_group` | Unhandled ASGI exception converted into a safe 500 response |
| `healthz_database_unavailable` | `request_id`, `error_type` | Readiness check could not reach Postgres |
| `server_startup` / `server_shutdown` | `version`, `environment`, `auth_mode`, `base_url` | Process lifecycle |

Redaction happens at two layers:

- `QueryStringRedactionFilter` strips query strings from access-log paths so
  OAuth `code`/`state` values never reach logs.
- `SensitiveDataFilter` and `JsonFormatter` redact bearer tokens, OAuth
  codes/secrets/passwords, GitHub tokens, JWTs, and credentials embedded in
  database URLs. Sensitive extra keys (authorization, cookies, token, headers,
  body, query) are replaced with `[REDACTED]`.
- Request logs never include headers, cookies, request bodies, notes, amounts,
  or email addresses. Metrics are aggregate counts only.

## Metrics

In-process counters (single Render instance, reset on redeploy):

- `expense_tracker_requests_total` and `expense_tracker_responses_total`
- `expense_tracker_responses_by_class_total{status_class}` (`2xx`, `4xx`, …)
- `expense_tracker_requests_by_group_total{group}` (`mcp`, `oauth`,
  `dashboard_api`, `api`, `dashboard`, `static`, `health`, `pages`)
- `expense_tracker_auth_failures_total` (401/403 on `/mcp`)
- `expense_tracker_rate_limited_total` (429 responses)
- `expense_tracker_unhandled_errors_total`
- `expense_tracker_tool_errors_total` and
  `expense_tracker_tool_errors_by_kind_total{kind}` (`domain`, `rate_limit`,
  `database`, `unexpected`)
- `expense_tracker_uptime_seconds`

## Error handling behavior

| Failure | Where the error comes from | Server response / behavior | User-side resolution |
| --- | --- | --- | --- |
| Claude cannot reach the server or connector isn't enabled in the chat | Claude client (request never reaches Render) | Server cannot respond — client-side errors are not visible to us | Reconnect the connector, verify URL ends in `/mcp`, enable it in the chat, open `/troubleshoot` |
| Expired/invalid connector token | Server auth layer | `401` on `/mcp` with JSON body `error`, `hint`, `connector_url`, `troubleshooting_url`, `request_id`; `WWW-Authenticate` preserved | Reconnect connector in Claude settings, complete GitHub sign-in, start a new chat |
| Missing scope / forbidden | Server auth layer | `403` on `/mcp` with `error: forbidden` and scope hint | Reconnect and approve `read:user` |
| Connector disabled / insufficient scope for dashboard API | Web API | `401`/`403` JSON with `code`, `hint`, `request_id` | Sign in again or reconnect |
| Validation error (bad amount/category/date/cursor) | MCP tool | Tool error with the specific field rule (e.g. "amount must be greater than zero") | Fix the input and retry |
| Database asleep/unreachable/timeout | Server | Tool error says database temporarily unavailable, suggests waiting ~30 seconds and retrying, then reconnecting; includes reference ID. Web/API returns safe 500 JSON with hint and reference ID | Retry; if persistent, reconnect connector and share reference ID |
| Unexpected server error | Server | Safe JSON/HTML 500 with `service_unavailable`, retry/reconnect hint, troubleshooting URL, and reference ID; traceback logged with redaction | Retry, then open `/troubleshoot` and share reference ID |
| Rate limit | Server | `429` with `Retry-After`, `error: rate_limited`, wait hint, and `request_id` | Wait the indicated seconds; avoid rapid automatic retries |
| GitHub user lookup transient failure | Server during dashboard login | Automatic single retry (0.25s backoff) for transport errors and 502/503/504 | If it still fails, return to `/dashboard/login` and retry |

### Why the server cannot show an error when Claude cannot reach it

If Claude reports "connector unavailable", "could not connect", or never calls a
tool, the request did not reach the MCP server. No server-side handler can send a
message back into that failure. That is why the project provides:

1. A public `/troubleshoot` page with the exact connector URL and recovery steps.
2. Actionable JSON error bodies for every request that does arrive and fails
   auth, rate limiting, validation, database access, or unexpectedly.
3. `X-Request-ID` on every response for log correlation.

## Reliability hardening

- Database engine: `pool_pre_ping=True`, `pool_recycle=1800`, `pool_timeout=10`,
  asyncpg connect timeout 10s, command timeout 20s, and
  `application_name=expense_tracker_mcp` for Neon query visibility.
- `/healthz` database check is bounded by a 5-second timeout so it reports
  quickly even when Postgres is unreachable.
- GitHub profile lookup during dashboard login retries once on transient
  network/5xx failures.
- Cloudflare Worker Cron Trigger (every 5 minutes) keeps Render warm using the
  static `/logo.svg` route; GitHub Actions workflow is a secondary keep-alive
  backup.
- `/metrics` and `/api/status` never touch Postgres, so monitoring them does not
  consume Neon Free CU-hours.

## Incident checklist

1. `curl https://expense-tracker-mcp-r84n.onrender.com/livez` — is the process up?
2. `curl https://expense-tracker-mcp-r84n.onrender.com/healthz` — is Postgres reachable?
3. `curl https://expense-tracker-mcp-r84n.onrender.com/api/status` — version, uptime, counters.
4. Check the Cloudflare Worker analytics for successful cron invocations.
5. Search Render logs for the user's reference ID or event names above.
6. If auth failures are rising, ask the user to reconnect the connector; invalid
   tokens are expected when clients hold stale OAuth state.
7. If `unhandled_errors_total` or `tool_errors_by_kind{database}` rises, inspect
   Render logs and Neon status; share the request IDs when filing an issue.
