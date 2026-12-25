# Expense Tracker MCP

Track personal expenses in natural language from Claude (web, desktop, and mobile) over a remote MCP server, with GitHub OAuth and isolated per-user data.

**Status:** Phase 3 — hardening and privacy implemented: database row-level security via a non-owner role, rate limits and quotas, export and delete-all tools, redacted structured logs, and CI dependency/secret scans. The service is deployed on Render + Neon and connected to Claude via GitHub OAuth.

## Run locally (no GitHub credentials needed)

Local mode uses a **loopback-only OAuth provider** that runs the real discovery → DCR → PKCE → token flow and auto-approves sign-in as one configured dev user. `Settings` refuses to start `AUTH_MODE=dev` in production or on a non-loopback URL.

**Requirements:** Python 3.11+, [uv](https://docs.astral.sh/uv/), and PostgreSQL (Docker via `compose.yaml`, or a local server).

1. Start Postgres and create the databases:

   ```bash
   cp .env.example .env
   # In .env set: ENVIRONMENT=development, AUTH_MODE=dev,
   # BASE_URL=http://127.0.0.1:8000, PORT=8000,
   # DATABASE_URL=postgresql://expense:expense@127.0.0.1:5432/expense_tracker
   docker compose up -d db
   docker compose exec db createdb -U expense expense_tracker_test
   ```

2. Install, migrate, and start the server:

   ```bash
   uv sync
   uv run alembic upgrade head
   uv run python -m expense_tracker_mcp
   ```

3. In a second terminal, run the full OAuth + MCP smoke test:

   ```bash
   uv run python scripts/local_smoke.py --base-url http://127.0.0.1:8000
   ```

   It checks `/healthz`, receives the `401` OAuth challenge on `/mcp`, discovers metadata, registers a client, completes PKCE authorization and token exchange, lists tools, sets preferences, adds two expenses (including an idempotent replay), lists them, summarizes spending, updates one, deletes both, and verifies cleanup.

If port 8000 is taken, change both `PORT` and `BASE_URL` in `.env` and pass the same `--base-url` to the smoke script.

**Env layering:** settings load `.env` first, then optional `.env.local` (later values win; both files are gitignored). When this repo is linked with `neon init`, `.env` holds the Neon variables; keep local Postgres/dev overrides (`AUTH_MODE=dev`, loopback `BASE_URL`/`PORT`, local `DATABASE_URL`) in `.env.local` so local runs do not touch the Neon project.

### Endpoints in local mode

| Endpoint | Purpose |
| --- | --- |
| `GET /healthz` | Public liveness + database connectivity check |
| `POST /mcp` | Protected Streamable HTTP MCP endpoint (Bearer token required) |
| `/.well-known/oauth-protected-resource/mcp` | Protected Resource Metadata |
| `/.well-known/oauth-authorization-server` | OAuth authorization server metadata |
| `/register`, `/authorize`, `/token`, `/revoke` | OAuth 2.1 endpoints (PKCE S256; DCR enabled) |

### Tools

| Tool | Purpose |
| --- | --- |
| `whoami` | Signed-in account details; provisions the user row on first call |
| `get_profile`, `set_preferences` | Default currency (ISO 4217) and IANA timezone |
| `add_expense` | Add one expense in major units with optional currency, date, note, and idempotency UUID |
| `list_expenses` | Filter by inclusive dates/category, newest first, cursor pagination (max 50 per page) |
| `get_spending_summary` | Totals by category, day, or month; never sums across currencies |
| `update_expense` | Partial update; changing currency requires an explicit new amount |
| `delete_expense` | Permanently delete one expense owned by the caller |
| `export_expenses` | Export the caller's expenses as JSON or CSV, optionally date-filtered |
| `delete_all_my_data` | Erase all of the caller's expenses and preferences after explicit `DELETE ALL` confirmation |

Every tool derives the caller from the verified token; tool arguments never include a user ID. Access is isolated in application queries **and** enforced in Postgres with forced row-level security under the non-owner `expense_app` role (`SET LOCAL ROLE` + transaction-scoped `app.user_id`). New users default to **INR (Rs)** and UTC; a user can switch their own default currency at any time (for example, `set_preferences(default_currency="USD")`), and `add_expense` accepts an explicit `currency` for one-off entries. The deployment default is configurable with `DEFAULT_CURRENCY=INR`.

### Privacy, limits, and security

- Per-IP HTTP limit (120/min, `/healthz` exempt) and per-user tool-call limit (60/min), plus a 10,000-expense quota and 5,000-row export cap. Limits are configurable via `.env.example`.
- JSON structured logs with redaction of bearer tokens, OAuth codes/secrets, GitHub tokens, and JWTs; access logs strip query strings.
- Neon Free has only a 6-hour restore window — use `export_expenses` for your own backup.
- No email scope, no message/amount content in logs; `delete_all_my_data` clears expenses and preferences.
- Full controls, key-rotation procedures, checklist, and measured free-tier usage: [Security, Privacy, and Operations](docs/SECURITY.md).

Example natural-language requests once connected: "spent 180 on lunch today", "show my food expenses this week", "how much did I spend this month?", "change that lunch to 200", "delete the cab expense".

## Production auth (GitHub OAuth)

Set `ENVIRONMENT=production`, `AUTH_MODE=github`, and provide the GitHub OAuth App credentials and auth secrets listed in `.env.example`. The app then uses FastMCP's `GitHubProvider` with:

- CIMD and DCR enabled, consent screen required, dynamic-client registration TTL;
- OAuth clients, state, and upstream tokens stored in Postgres and encrypted with a Fernet key separate from the JWT signing key;
- strict Host/Origin protection for the public hostname.

See [deploy/README.md](deploy/README.md) for the personal-account setup checklist.

## Development commands

| Command | What it does |
| --- | --- |
| `make lint` | `ruff check` + format check |
| `make typecheck` | `mypy src` |
| `make test` | `pytest` against `TEST_DATABASE_URL` (defaults to the Docker Postgres test database) |
| `make check` | lint, type check, lockfile check, package build |
| `make migrate` | `alembic upgrade head` |
| `make smoke` | local OAuth + MCP smoke test against `SMOKE_URL` |

To run tests with the Docker database (the default test URL):

```bash
make db-up test-db
uv run pytest
```

With any other Postgres instance, set `TEST_DATABASE_URL` to an empty test database, for example `TEST_DATABASE_URL=postgresql://expense@127.0.0.1:55432/expense_tracker_test uv run pytest`.

## Read the plan first

- [Research and phased delivery plan](docs/PLAN.md) — architecture, OAuth flow, free-tier limits, data isolation, phases, test plan, and review gates.
- [Project structure](docs/PROJECT_STRUCTURE.md) — folder layout, layer boundaries, and conventions.
- [ADR 0001: Free stack](docs/adr/0001-free-stack.md) — why FastMCP + Render + Neon + GitHub OAuth.
- [Deployment checklist](deploy/README.md) — personal-account setup steps for Render, Neon, and GitHub OAuth.
- [Security, Privacy, and Operations](docs/SECURITY.md) — RLS design, rate limits/quotas, privacy, key rotation, checklist, and free-tier usage.

## Planned stack (100% free tiers)

| Layer | Choice |
| --- | --- |
| MCP server | Python 3.11+, FastMCP 4 (Streamable HTTP at `/mcp`) |
| Auth | FastMCP `GitHubProvider` OAuth proxy (CIMD + DCR) in production; loopback dev provider locally |
| Data + OAuth state | Neon Free Postgres |
| Hosting | Render Free Web Service (HTTPS on port 443) |
| CI | GitHub Actions (public repository) |

## Repository workflow

- `main` — releasable state only; updated from `dev` after validation.
- `dev` — integration branch.
- `feature/<phase-name>` — one branch per phase, cut from `dev`.

Every change flows `feature/*` → `dev` → `main`. No direct commits to `main`.

## Personal account

This repository is owned and maintained under the personal GitHub account `shivampandey777`. Git commits use the personal noreply identity; the remote uses the `github-personal` SSH alias.

## License

No license has been selected yet.
