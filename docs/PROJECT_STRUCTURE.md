# Project Structure

This is the production layout. Phase 0 created the directories and repo-level configuration; Phase 1 filled the OAuth skeleton modules below. Items marked **(Phase 2/3)** are added in their phases so no empty placeholder logic ships early.

```text
expense_tracker_mcp/
├── .github/
│   ├── workflows/ci.yml            # Quality checks, pip-audit, gitleaks secret scan
│   ├── workflows/keep-alive.yml    # 10-minute cron pinging /logo.svg so Render Free stays warm
│   ├── ISSUE_TEMPLATE/             # Bug report + feature request templates
│   └── pull_request_template.md    # Test evidence + security + review checklist
├── assets/
│   └── logo.svg                    # Project logo (README hero + live /logo.svg route)
├── cloudflare/
│   └── keep-alive/                 # Cloudflare Worker Cron Trigger pinging /logo.svg every 5 min
├── deploy/
│   └── README.md                   # Render/Neon/GitHub OAuth setup checklist (personal accounts)
├── docs/
│   ├── PLAN.md                     # Research, architecture, phases, test plan, risks
│   ├── PROJECT_STRUCTURE.md        # This file
│   ├── OBSERVABILITY.md            # Request IDs, logs, metrics, error matrix, incident checklist
│   ├── SECURITY.md                 # RLS, limits, privacy, key rotation, checklist
│   └── adr/0001-free-stack.md      # Why Render + Neon + FastMCP + GitHub OAuth
├── scripts/
│   └── local_smoke.py              # Full local OAuth + MCP smoke test
├── src/expense_tracker_mcp/
│   ├── __init__.py                 # Package version
│   ├── py.typed                    # PEP 561 typing marker
│   ├── __main__.py                 # Entrypoint: `python -m expense_tracker_mcp`
│   ├── app.py                      # FastMCP instance, auth wiring, ASGI app, /livez, /healthz, /api/status, /metrics, /logo.svg
│   ├── branding.py                 # Embedded logo SVG and media type served at /logo.svg
│   ├── config.py                   # Env-backed settings, validated at startup
│   ├── auth/
│   │   ├── __init__.py             # Public exports
│   │   ├── dev.py                  # Loopback-only LocalDevOAuthProvider (auto-approve, dev only)
│   │   ├── identity.py             # token claims → UserIdentity (sub + login)
│   │   └── provider.py             # GitHubProvider + PostgreSQLStore/Fernet wiring
│   ├── domain/                     # Pure rules, zero I/O
│   │   ├── __init__.py
│   │   ├── dates.py                # IANA timezone, date bounds, range checks, month shifting
│   │   ├── errors.py               # Domain errors mapped to safe tool errors
│   │   ├── categories.py           # Canonical expense + income categories, aliases, validators
│   │   ├── models.py               # ExpenseDraft/IncomeDraft, cursor codec, note rules, CSV sanitizing
│   │   └── money.py                # ISO 4217 minor units, exact parse/format
│   ├── repositories/               # All SQL; every method takes user_id
│   │   ├── __init__.py
│   │   ├── users.py                # Race-safe get_or_create by (provider, subject)
│   │   ├── expenses.py             # User-scoped CRUD, keyset list, search, subcategory aggregates
│   │   ├── incomes.py              # User-scoped income CRUD, keyset list, aggregates
│   │   ├── preferences.py          # User-scoped settings upsert/read
│   │   ├── budgets.py              # Monthly category budget upsert + spend sum
│   │   └── recurring.py            # Monthly template CRUD + last-run marker
│   ├── services/                   # Use cases; no MCP or HTTP details
│   │   ├── __init__.py
│   │   ├── account.py              # whoami, get/set profile
│   │   ├── expenses.py             # Add/list/search/summary/trends/update/delete/export/delete-all
│   │   ├── incomes.py              # Add/list/summary/delete/export income
│   │   ├── dashboard.py            # Read-only dashboard overview + monthly CSV export
│   │   ├── budgets.py              # Set budget + budget status
│   │   └── recurring.py            # Templates + idempotent due posting
│   ├── tools/                      # Thin MCP boundary: typed args → service
│   │   ├── __init__.py
│   │   ├── common.py               # Actionable ToolError translation (domain, database, unexpected, rate limits)
│   │   ├── account.py              # whoami, get_profile, set_preferences
│   │   ├── categories.py           # get_categories taxonomy catalog
│   │   ├── expenses.py             # add/list/search/summary/trends/update/delete/export/delete-all
│   │   ├── incomes.py              # get_income_categories, add/list/summary/delete/export income
│   │   ├── budgets.py              # set_budget, get_budget_status
│   │   └── recurring.py            # recurring templates + run-due tool
│   ├── web/                        # Website + dashboard (outer layer like tools/)
│   │   ├── __init__.py
│   │   ├── routes.py               # /, /dashboard, /troubleshoot, OAuth login/callback/logout, JSON API, CSV
│   │   ├── session.py              # Signed cookie login state + dashboard sessions, CSRF
│   │   ├── templates/              # landing.html, dashboard.html, error.html, troubleshoot.html
│   │   └── static/                 # site.css, landing.js, dashboard.js, troubleshoot.js (no CDN)
│   │
│   ├── observability/
│   │   ├── __init__.py
│   │   ├── context.py              # Request-scoped contextvar for request IDs
│   │   ├── logging.py              # JSON logs + token/query/DSN redaction, extra fields
│   │   ├── metrics.py              # In-process counters + Prometheus text rendering
│   │   ├── middleware.py           # Request IDs, structured request logs, safe errors, MCP 401/403 hints
│   │   └── rate_limit.py           # Fixed-window IP middleware + per-user limiter
│   └── db/
│       ├── __init__.py
│       ├── engine.py               # Async engine/session factory
│       ├── rls.py                  # SET LOCAL ROLE + app.user_id transaction scope
│       ├── models.py               # SQLAlchemy models (users, preferences, expenses, incomes, budgets, recurring)
│       └── migrations/             # Alembic env, script template, versions
├── tests/
│   ├── unit/                       # Settings, identity, money, dates, categories, cursors, log redaction, observability middleware/tool errors
│   ├── integration/                # Real Postgres: users, prefs, expenses, aggregates, RLS, OAuth store, migrations
│   ├── auth/                       # Live OAuth flow (dev), GitHubProvider wiring, guards
│   ├── protocol/                   # MCP lifecycle, schemas, validation, pagination, isolation, export/delete-all, limits, income/web dashboard flows
│   └── e2e/                        # Scripted staging checks; manual Claude E2E (Phase 3+)
├── CHANGELOG.md                    # Release history
├── alembic.ini                     # Alembic config (DATABASE_URL via Settings)
├── .env.example                    # Variable names and generation hints only
├── .gitignore
├── .python-version
├── compose.yaml                    # Local Postgres 17 for development/tests
├── Makefile
├── pyproject.toml
├── uv.lock
└── README.md
```

## Dependency rule

```text
tools/  →  services/  →  repositories/  →  db/
              │
              └────────→  domain/        (pure; imported by all, imports nothing internal)

auth/     →  identity only; no SQL and no tool logic
observability/ → imported by outer layers; never imports tools/
```

- **`tools/`** contains no SQL and no business rules. It extracts typed arguments, resolves the caller from the validated token, calls a service, and formats the result.
- **`services/`** owns use-case orchestration and transaction boundaries.
- **`repositories/`** owns all SQL. A repository function without a `user_id` parameter (other than user provisioning) is a review blocker.
- **`domain/`** is pure Python and unit-testable without a database or MCP runtime.
- **`auth/`** only answers "who is calling?"; authorization (ownership) is enforced in services and repositories, and later by Postgres RLS.
- **`tests/`** mirrors these boundaries; no test may talk to a paid or production resource.

## Conventions

- Python 3.11+, full type hints, `from __future__ import annotations` where useful, async database and request paths.
- Configuration only through `config.py` reading environment variables; no secrets in code or logs.
- Migrations are additive and reviewed; every schema change ships with an up/down test.
- New folders or layer changes update this document in the same PR.
