# Expense Tracker MCP

Track personal expenses in natural language from Claude (web, desktop, and mobile) over a remote MCP server, with GitHub OAuth and isolated per-user data.

**Status:** v1.1.0 — launched. Search, monthly trends, canonical categories with subcategories, budgets, recurring expenses, security hardening, and Claude onboarding are complete. The service is live on Render + Neon and connected to Claude via GitHub OAuth.

## Use the live connector in Claude (web, desktop, mobile)

**Connector URL:** `https://expense-tracker-mcp-r84n.onrender.com/mcp`

1. Open Claude on any surface (claude.ai, Claude Desktop, or the mobile app) → **Customize → Connectors → Add custom connector**.
2. Paste the Connector URL above and add it. **Claude Free includes one custom connector**, so use this one slot for the expense tracker.
3. Click **Connect** → approve the consent page → sign in with GitHub (`shivampandey777` or any GitHub user) and authorize.
4. When the connector shows **Connected**, try these in chat:
   - "spent 250 on lunch today" → adds an INR expense for today (canonical category `food`)
   - "spent 300 on petrol yesterday" → `transport` / `fuel`
   - "show my expenses this week"
   - "find my coffee expenses" → searches notes, categories, and subcategories
   - "how much did I spend this month?"
   - "show my monthly spending trend for the last 6 months"
   - "what categories can I use?" → lists canonical categories/subcategories
   - "set a 5000 rupee food budget for this month" → then "am I over budget on food?"
   - "my rent is 15000 on the 5th" → then "apply my recurring expenses"
   - "export my food expenses as CSV"
   - "use USD from now on" (and "use INR" to switch back)
5. If the first message after 15+ minutes has no response, Render Free is waking from sleep (about one minute); retry once.

Each GitHub user gets their own isolated data (row-level security in Postgres). For your own deployment, replace the URL with `https://<your-service>.onrender.com/mcp`; setup is in [deploy/README.md](deploy/README.md).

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

   It checks `/healthz`, receives the `401` OAuth challenge on `/mcp`, discovers metadata, registers a client, completes PKCE authorization and token exchange, lists tools, lists the category catalog, sets preferences, adds two expenses with aliases/subcategories (including an idempotent replay), lists and searches them, summarizes spending by category and subcategory, checks monthly trends, updates one, deletes both, and verifies cleanup.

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
| `get_categories` | Canonical categories and their subcategories |
| `add_expense` | Add one expense in major units with optional category alias, subcategory, currency, date, note, and idempotency UUID |
| `list_expenses` | Filter by inclusive dates, category, and subcategory; newest first, cursor pagination (max 50 per page) |
| `search_expenses` | Case-insensitive text search over notes, categories, and subcategories, with date/category/subcategory filters and cursor pagination |
| `get_spending_summary` | Totals by category, subcategory, day, or month, optionally filtered by category/subcategory; never sums across currencies |
| `get_monthly_trends` | Month-by-month totals for the last 1–24 months (zero-filled, per currency), optionally filtered by category/subcategory |
| `update_expense` | Partial update; changing currency requires an explicit new amount; changing category clears the old subcategory unless a new one is given |
| `delete_expense` | Permanently delete one expense owned by the caller |
| `export_expenses` | Export the caller's expenses as JSON or CSV, optionally filtered by date, category, and subcategory; CSV cells are formula-injection sanitized |
| `delete_all_my_data` | Erase all of the caller's expenses and preferences after explicit `DELETE ALL` confirmation |
| `set_budget`, `get_budget_status` | Monthly per-category limits and limit-vs-spent status (same-currency comparison, over-budget flag) |
| `add_recurring_expense`, `list_recurring_expenses`, `delete_recurring_expense` | Manage monthly recurring templates (day 1–28) with optional subcategory |
| `run_due_recurring_expenses` | Idempotently post the month's due templates as real expenses |

**Categories and subcategories:** expenses, budgets, and recurring templates use a fixed canonical taxonomy (`food`, `transport`, `bills`, `shopping`, `health`, `entertainment`, `education`, `travel`, `subscriptions`, `personal`, `other`), each with a known subcategory list (`get_categories` returns it). Common variants such as `Food & Dining` → `food`, `Transportation` → `transport`, `utilities` → `bills`, and `Petrol` → `fuel` are mapped automatically so reports stay consistent; unknown categories or subcategories are rejected with the valid choices. Existing rows created before v1.1.0 keep their stored category text unchanged.

Every tool derives the caller from the verified token; tool arguments never include a user ID. Access is isolated in application queries **and** enforced in Postgres with forced row-level security under the non-owner `expense_app` role (`SET LOCAL ROLE` + transaction-scoped `app.user_id`). New users default to **INR (Rs)** and UTC; a user can switch their own default currency at any time (for example, `set_preferences(default_currency="USD")`), and `add_expense` accepts an explicit `currency` for one-off entries. The deployment default is configurable with `DEFAULT_CURRENCY=INR`.

### Privacy, limits, and security

- Per-IP HTTP limit (120/min, `/healthz` exempt) and per-user tool-call limit (60/min), plus a 10,000-expense quota and 5,000-row export cap. Limits are configurable via `.env.example`.
- JSON structured logs with redaction of bearer tokens, OAuth codes/secrets, GitHub tokens, and JWTs; access logs strip query strings.
- Neon Free has only a 6-hour restore window — use `export_expenses` for your own backup.
- No email scope, no message/amount content in logs; `delete_all_my_data` clears expenses and preferences.
- Full controls, key-rotation procedures, checklist, and measured free-tier usage: [Security, Privacy, and Operations](docs/SECURITY.md).

### Known free-tier limits and design boundaries

- **Render Free:** sleeps after 15 minutes idle, wakes in about a minute; 750 instance-hours/month; 0.1 CPU / 512 MB; no persistent disk (all state is in Neon).
- **Neon Free:** 1 GB storage, 100 CU-hours/month per project, scales to zero after 5 minutes, **6-hour restore window** (no long-term backups).
- **Recurring expenses are posted on demand**, not by a background scheduler (Render Free has no always-on worker). Ask Claude to "apply my recurring expenses"; templates due later in the current month are deferred, and repeated runs are idempotent.
- Budgets compare only spending in the budget's currency for that category and month.
- In-memory rate limits reset on redeploy and apply per process (single Render instance).
- Claude Free allows one custom connector.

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
