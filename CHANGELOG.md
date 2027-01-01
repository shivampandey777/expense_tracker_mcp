# Changelog

All notable changes to Expense Tracker MCP are documented here.

## [1.3.0] - 2027-01-01

### Added
- Cloudflare Worker Cron Trigger (`cloudflare/keep-alive/`) that pings the static `/logo.svg` route every 5 minutes so the Render Free instance stays warm while Neon stays scale-to-zero; keeps `KEEP_ALIVE_URL` configurable in `wrangler.toml` and logs ping status for Workers Logs.
- Scheduled GitHub Actions keep-alive workflow (`.github/workflows/keep-alive.yml`) that pings the static `/logo.svg` route every 10 minutes as a secondary backup; includes manual `workflow_dispatch`.
- Reliability and observability layer: request correlation IDs (`X-Request-ID`) on every response, structured JSON request/error logs with credential and DSN redaction, in-process Prometheus metrics at `/metrics`, status metadata at `/api/status`, static `/livez`, `LOG_LEVEL` config, and database timeout/pool hardening.
- Actionable error handling: MCP 401/403 responses return JSON with `error`, `hint`, `connector_url`, `troubleshooting_url`, and `request_id` while preserving `WWW-Authenticate`; rate-limit, dashboard API, database, and unexpected failures include retry/reconnect guidance and reference IDs.
- Public `/troubleshoot` page with live status checks and step-by-step client-side recovery guidance; linked from the landing page and error pages.
- Single retry for transient GitHub profile lookup failures during dashboard login.
- Operations guide: `docs/OBSERVABILITY.md` covering endpoints, log events, metrics, error matrix, and incident checklist; 254 tests passing (unit/protocol/integration).

## [1.2.0] - 2026-12-28

### Added
- Landing website served at `/` with the live MCP connector URL and copy buttons, setup steps for web/desktop/phone, feature tour, and tap-to-copy example prompts.
- Private visual dashboard at `/dashboard` with GitHub OAuth login through the existing server authorization flow, HttpOnly signed session cookie (HMAC key derived from `JWT_SIGNING_KEY`), 7-day session, and CSRF-protected writes.
- Dashboard visuals: income, expenses, net saved, savings rate, 6-month income-vs-expenses bar chart, category donut with spending/income tabs, budget progress bars with over-budget alerts, automatic insights, recent transactions, and empty-state onboarding.
- Dashboard quick-add form for expenses (with subcategory) and income via `POST /api/dashboard/transactions`, plus monthly CSV export at `GET /api/dashboard/export.csv`.
- Income tracking: `migration 0006_incomes` adds the RLS-protected `incomes` table (forced policy under `expense_app`); tools `get_income_categories`, `add_income`, `list_incomes`, `get_income_summary`, `delete_income`, and `export_incomes`.
- Canonical income categories with aliases: `salary`, `freelance`, `business`, `investments`, `rental`, `gifts`, `refunds`, `other`.
- `MAX_INCOMES_PER_USER` quota (default 10,000) and income removal in `delete_all_my_data` (`deleted_incomes` field in the response).
- Original project logo (`assets/logo.svg`), shown in the README and served at `/logo.svg`; the MCP server advertises it as its icon so OAuth consent pages show the Expense Tracker MCP logo.
- Support for a separate React frontend (Vercel): optional `FRONTEND_URL`, allowed-origin validation for `?next=` login callbacks, signed bearer session tokens delivered in the URL fragment to `/auth/callback`, bearer-authenticated dashboard API/export for cross-origin SPA requests, and CORS/host-origin allowlisting for configured frontend origins.
- Faster GitHub dashboard login: the callback consumes the authorization code once and reads the GitHub profile directly instead of exchanging unused MCP tokens and re-verifying twice, reducing login latency on Render Free/Neon.

### Changed
- README top section now covers the website/dashboard and links to the deployed home page; local smoke test also exercises income tools.
- Security headers on website routes (Content-Security-Policy, nosniff, frame deny); dashboard and API responses are `no-store`.
- Version bumped to `1.2.0`; 234 tests passing (unit, integration, RLS, auth, protocol, web dashboard flows, frontend bearer/CORS auth, fast GitHub login).

## [1.1.0] - 2026-12-25

### Added
- Canonical category and subcategory taxonomy (`domain/categories.py`): `food`, `transport`, `bills`, `shopping`, `health`, `entertainment`, `education`, `travel`, `subscriptions`, `personal`, `other`, each with a fixed subcategory list. Common aliases (`Food & Dining`, `Transportation`, `utilities`, `Petrol`, `Wifi`, `OTT`, …) are normalized automatically; unknown categories/subcategories are rejected with the valid choices.
- `get_categories` tool returning the taxonomy so assistants can pick valid values before writing.
- `search_expenses` tool: case-insensitive literal substring search over notes, categories, and subcategories, with date/category/subcategory filters and cursor pagination.
- `get_monthly_trends` tool: 1–24 month window ending in the current month (user timezone), zero-filled per month and currency, optionally filtered by category/subcategory.
- `subcategory` on expenses (`migration 0005_expense_subcategory`, nullable + composite index), on recurring templates, and in add/list/summary/update/export tools.
- `get_spending_summary` accepts `group_by="subcategory"` (keys like `food / groceries`, unset subcategories grouped as `unspecified`) and optional `category`/`subcategory` filters.
- JSON/CSV exports include a `subcategory` column and accept a `subcategory` filter.

### Changed
- Category validation is now closed over the canonical taxonomy; free-form category strings are no longer accepted for new writes or updates. Existing expenses created before 1.1.0 keep their stored category text unchanged.
- `update_expense` validates a subcategory against the expense's category; changing category clears the old subcategory unless a new one is supplied, and an empty string clears the subcategory.
- Recurring templates accept and return `subcategory`, and posted expenses inherit it.
- Version bumped to `1.1.0`; 195 tests passing (unit, integration, RLS, auth, protocol).

## [1.0.0] - 2026-12-25

First public release.

### Added
- Monthly category budgets: `set_budget` (upsert per category/month) and `get_budget_status` (limit, spent, remaining, `over_budget`; compared only in the budget's currency).
- Monthly recurring expenses: `add_recurring_expense` (day 1–28), `list_recurring_expenses`, `delete_recurring_expense`, and idempotent `run_due_recurring_expenses` (current or past months; future months rejected; later days in the current month deferred).
- README onboarding for connecting the live remote MCP server in Claude web, desktop, and mobile, including example prompts and known free-tier limits.
- Issue templates for bug reports and feature requests; this changelog.

### Changed
- `export_expenses` accepts a `category` filter and sanitizes CSV cells that begin with spreadsheet formula characters (`=`, `+`, `-`, `@`, tab, CR).
- Version bumped to `1.0.0`.

### Security and operations (Phase 3, included in 1.0.0)
- Forced Postgres row-level security under non-owner `expense_app` role via transaction-local `SET LOCAL ROLE` + `app.user_id` (`migration 0003_rls_hardening`).
- Per-IP HTTP rate limit, per-user tool rate limit, per-user expense quota, and export row cap.
- `export_expenses` and `delete_all_my_data` (explicit `DELETE ALL` confirmation).
- JSON structured logs with token/OAuth/GitHub/JWT redaction; production error masking.
- CI gates for `pip-audit` and `gitleaks` v3 secret scanning; `docs/SECURITY.md` with key-rotation procedures and security checklist.

## [0.4.0] - 2026-12-25

- Hardening and privacy phase; see Phase 3 notes above.

## [0.3.2] - 2026-12-25

- Neon pooled/direct URL compatibility (`channel_binding` stripped for asyncpg, `sslmode` translated for SQLAlchemy) and `.env` + optional `.env.local` precedence.

## [0.3.1] - 2026-12-25

- New users default to INR (Rs) via `DEFAULT_CURRENCY=INR`; per-user currency switching (for example USD) via `set_preferences`.

## [0.3.0] - 2026-12-25

- Expense MVP: preferences, add/list/update/delete, spending summary, cursor pagination, idempotency, exact ISO 4217 minor-unit money rules, and cross-user isolation.

## [0.2.0] - 2026-12-25

- Deployable OAuth skeleton: FastMCP `GitHubProvider`, encrypted Postgres OAuth store, loopback dev OAuth provider, `whoami`, `/healthz`, Alembic users migration.

## [0.1.0] - 2026-12-25

- Phase 0 research plan, ADR, production folder structure, and repository setup.
