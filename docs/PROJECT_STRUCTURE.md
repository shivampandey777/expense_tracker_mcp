# Project Structure

This is the target production layout. Phase 0 creates the directories, package boundaries, and repo-level configuration; application modules marked **(Phase 1/2)** are added in their phases so no empty placeholder logic ships early.

```text
expense_tracker_mcp/
├── .github/
│   ├── workflows/ci.yml            # CI: baseline now, extended with lint/tests in Phase 1+
│   └── pull_request_template.md    # Test evidence + security + review checklist
├── deploy/
│   └── README.md                   # Render/Neon/GitHub OAuth setup checklist (personal accounts)
├── docs/
│   ├── PLAN.md                     # Research, architecture, phases, test plan, risks
│   ├── PROJECT_STRUCTURE.md        # This file
│   └── adr/0001-free-stack.md      # Why Render + Neon + FastMCP + GitHub OAuth
├── scripts/                        # One-off maintenance / E2E helpers (Phase 2+)
├── src/expense_tracker_mcp/
│   ├── __init__.py                 # Package version
│   ├── py.typed                    # PEP 561 typing marker
│   ├── __main__.py                 # Local entrypoint: `python -m expense_tracker_mcp` (Phase 1)
│   ├── app.py                      # FastMCP instance, auth wiring, ASGI app, /healthz (Phase 1)
│   ├── config.py                   # Env-backed settings, validated at startup (Phase 1)
│   ├── auth/
│   │   └── __init__.py             # GitHubProvider + OAuth storage setup (Phase 1)
│   │                               # identity.py: token sub → UserIdentity (Phase 1)
│   ├── domain/                     # Pure rules, zero I/O
│   │   ├── __init__.py
│   │   ├── money.py                # Minor units, ISO 4217 precision (Phase 2)
│   │   ├── models.py               # Expense, preferences, summary dataclasses (Phase 2)
│   │   └── errors.py               # Domain errors mapped to tool errors (Phase 2)
│   ├── repositories/               # All SQL; every method takes user_id
│   │   ├── __init__.py
│   │   ├── users.py                # Find/create by (provider, subject) (Phase 1)
│   │   ├── expenses.py             # User-scoped CRUD + aggregates (Phase 2)
│   │   └── preferences.py          # User-scoped settings (Phase 2)
│   ├── services/                   # Use cases; no MCP or HTTP details
│   │   ├── __init__.py
│   │   ├── account.py              # Provision user, preferences (Phase 1/2)
│   │   └── expenses.py             # Add/list/update/delete/summarize (Phase 2)
│   ├── tools/                      # Thin MCP boundary: typed args → service
│   │   ├── __init__.py             # register_tools(mcp) (Phase 1)
│   │   ├── account.py              # whoami / get_profile / set_preferences (Phase 1/2)
│   │   └── expenses.py             # add/list/update/delete/summary (Phase 2)
│   ├── observability/
│   │   ├── __init__.py
│   │   └── logging.py              # Structured logs + token/PII redaction (Phase 1/3)
│   └── db/
│       ├── __init__.py
│       ├── engine.py               # Async engine/session factory (Phase 1)
│       └── migrations/             # Alembic env + versions (Phase 1)
├── tests/
│   ├── unit/                       # Domain rules, validation, money/date
│   ├── integration/                # Real Postgres: repositories, migrations, RLS
│   ├── auth/                       # OAuth discovery, DCR/CIMD, token validation, storage
│   ├── protocol/                   # MCP tools/list, schemas, errors, pagination
│   └── e2e/                        # Scripted staging checks; supports manual Claude E2E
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
