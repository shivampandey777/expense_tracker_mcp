# Expense Tracker MCP — Research and Phased Plan

- **Status:** Draft for Phase 0 review
- **Owner:** `shivampandey777` (personal GitHub account only)
- **Last verified:** 2026-12-25
- **Budget:** $0 — free tiers only, no paid add-ons, no credit card

---

## 1. Goal

Let a person manage their own expenses in natural language from Claude on **web, desktop, and mobile**, with:

1. **Remote MCP** over HTTPS so every Claude client can reach it (Claude connects from Anthropic's cloud, not from the user's device).
2. **OAuth sign-in** (GitHub as the identity provider) with no shared passwords or API keys.
3. **Per-user data isolation** — a user can only ever read or change their own expenses.
4. **Zero running cost** on free tiers, with explicit guards against accidentally exceeding them.
5. **Natural language as the interface** — Claude translates "spent 250 on lunch today" into validated tool calls; the server exposes deterministic tools and never trusts free text.

**Scope interpretation — "their own database":** each user gets an isolated logical tenant in one Neon Postgres database. Every row is keyed by an immutable user ID, every query is scoped to that ID, and Postgres row-level security is added as defense in depth. A physically separate database per user is not free at scale and offers no meaningful security advantage once tenant isolation is enforced and tested.

**Out of scope for v1:** bank/UPI syncing, SMS or receipt parsing, shared household accounts, investment tracking, native mobile apps, paid hosting, physical database per user.

---

## 2. Research findings

### 2.1 Claude supports what we need — including on Free

Current Anthropic documentation (checked 2026-12-25):

- Custom connectors using **remote MCP** work on **Free, Pro, Max, Ultra, Team, and Enterprise** plans, across **claude.ai, Claude Desktop, Cowork, and mobile apps**.
- **Free accounts can add one custom connector.**
- Claude brokers the connection through Anthropic's cloud. The server must be **publicly reachable over HTTPS on port 443**. `localhost` and custom ports do not work for the remote connector.
- Sign-in options are **OAuth** (Claude's CIMD client, automatic DCR registration, or your own OAuth client), API key, or no auth. Refresh tokens are used to keep users signed in.

**Implication:** build a remote MCP server, not a local stdio server. A local server (`claude_desktop_config.json`) still works for development, but it cannot serve the phone or claude.ai. Because Free has only one connector slot, use it for production/staging and test the dev server with an MCP client or Inspector.

### 2.2 MCP authorization requirements (spec revision 2026-07-28)

- HTTP MCP servers are **OAuth 2.1 resource servers**. The authorization server may be separate or co-hosted.
- **Protected Resource Metadata (RFC 9728)** is mandatory; clients discover the authorization server from it.
- **Authorization server metadata** must be available via RFC 8414 or OpenID Connect Discovery.
- **PKCE with S256** is mandatory; **RFC 8707 resource indicators** bind tokens to this MCP server's canonical URL; servers must validate audience.
- **Client ID Metadata Documents (CIMD)** are the preferred client registration method; **Dynamic Client Registration (RFC 7591)** is deprecated but must remain supported for compatibility.
- Clients validate the authorization server issuer (`RFC 9207`) and should support step-up scopes and refresh tokens.

**Implication:** do not hand-roll OAuth endpoints. Use FastMCP 4's `GitHubProvider`, an OAuth proxy that implements the MCP-facing authorization server, DCR, and CIMD, while keeping the GitHub OAuth client secret on the server. GitHub itself does not support DCR, which is exactly why the proxy exists.

### 2.3 FastMCP 4 specifics (verified locally: `fastmcp 4.2.11`)

- `GitHubProvider(client_id, client_secret, base_url, ...)` exposes MCP-compliant OAuth and handles the GitHub redirect at `/auth/callback`.
- Tools read the authenticated identity from `get_access_token()`; for GitHub, claims include **`sub` = GitHub's numeric user ID** (stable across username changes) plus `login` and `name`.
- Production requirements from the FastMCP docs:
  - an explicit **`jwt_signing_key`** (at least 32 bytes of high-entropy material), not the development default derived from the client secret;
  - **shared, persistent, encrypted `client_storage`** for DCR/CIMD client records, OAuth state, and upstream tokens.
- The built-in default is a local encrypted disk store. **That is unusable on Render Free**, whose filesystem is wiped on restart, spin-down, and redeploy.
- `py-key-value-aio` ships a **`PostgreSQLStore`**; wrap it in **`FernetEncryptionWrapper`** so upstream OAuth tokens are encrypted in the database. That lets one Neon Postgres hold both the expense data and the OAuth state — no Redis service needed.
- Set `client_registration_ttl_seconds` so unauthenticated DCR registrations cannot grow forever. Keep CIMD enabled (`enable_cimd=True`) and keep the consent screen enabled.
- For a single instance with restarts/cold starts, evaluate `stateless_http=True` so MCP sessions survive process restarts. Test this against Claude in Phase 1.

### 2.4 Free-tier options compared

| Need | Chosen | Free limits (verified 2026-12-25) | Why this choice |
| --- | --- | --- | --- |
| Python MCP hosting | **Render Free Web Service** | **No 30-day expiry** — free web services stay available indefinitely and only spin down after 15 min idle; 750 instance-hours/workspace/month; 0.1 CPU / 512 MB RAM; ~1 min cold start; **no persistent disk**; filesystem changes lost | Runs the Python FastMCP app as-is; HTTPS on 443 with an `onrender.com` hostname; no custom domain needed |
| Database + OAuth state | **Neon Free Postgres** | 1 GB/project, 20 GB/account; 100 CU-hours/project/month; scales to zero after 5 min and wakes on demand; 6-hour restore window; no credit card required; 100 projects | No manual pause; one database for app tables and FastMCP `PostgreSQLStore`; separate Neon branch/project for dev/test |
| Identity provider | **GitHub OAuth App** (personal account) | Free | FastMCP has a first-class provider; numeric GitHub `sub` is stable; no email access needed |
| CI | **GitHub Actions** | Free for public repositories | Lint, type-check, tests, dependency audit on every merge request |
| Local dev | **uv + Docker Postgres** | Free | Matches production engine; no cloud dependency for tests |

**Alternatives considered and why not primary:**

- **Render free Postgres** — expires 30 days after creation **even if active**, then is deleted after a 14-day grace period. Reject; use Neon. This 30-day rule applies **only to Render's free Postgres**, not to Render's free web services.
- **Supabase free** — free projects pause after one week of inactivity and need a manual resume; no advantage here since FastMCP issues its own tokens and GitHub is the identity provider.
- **Cloudflare Workers + D1** — strong free tier (Workers Free: 100,000 requests/day), but the Python FastMCP server does not run there as-is; it would mean a TypeScript rewrite. Keep as a future option only if Render's cold starts or availability become unacceptable.
- **FastMCP Gateway / FastMCP Cloud** — managed hosting with a free personal tier and built-in OAuth. Quotas and per-user data behavior are not documented enough to make it the primary plan; evaluate it as a fallback if Render Free fails the Phase 1 cold-start test.
- **One physical database per user** — not free and not needed for isolation.

### 2.5 Chosen architecture

```text
Claude (web / desktop / mobile)
        │  HTTPS 443, Streamable HTTP
        ▼
https://<service>.onrender.com/mcp
  FastMCP 4 on Render Free
    ├─ GitHubProvider OAuth proxy (CIMD + DCR, consent, PKCE, audience checks)
    ├─ Tools: add / list / update / delete / summary / preferences
    ├─ Identity: token.claims["sub"] → users row
    └─ Repository layer: every query requires user_id
        │  TLS, encrypted OAuth store
        ▼
Neon Free Postgres
    ├─ users, user_preferences, expenses, budgets (later)
    └─ oauth_kv_store (FastMCP clients + encrypted upstream tokens)
```

**Request path for a tool call:**

1. Claude calls `/mcp` without a token → FastMCP returns `401` with `WWW-Authenticate` pointing at Protected Resource Metadata.
2. Claude reads PRM, discovers FastMCP's authorization server, registers using CIMD (preferred) or DCR.
3. User sees FastMCP's consent screen, signs in with GitHub, approves.
4. FastMCP issues its own access and refresh tokens. The upstream GitHub token is stored encrypted in Neon.
5. On every tool call, the server reads the validated token's `sub` claim, maps it to a `users` row, and executes the tool in that user's scope.
6. Tool arguments never include a `user_id`. The model cannot choose whose data to touch.

**Public endpoints:** `/mcp` (protected), `/healthz` (unauthenticated liveness check), and the FastMCP OAuth discovery/authorization endpoints.

### 2.6 Identity and data model

**A user is `(provider="github", provider_subject=<GitHub numeric id>)`.** Usernames and emails can change; neither is used as a key. `login` is stored for display only. We request the least-privilege GitHub scope (`read:user`; no repo, no email).

```text
users
  id                uuid primary key
  provider          text        -- 'github'
  provider_subject  text        -- GitHub numeric id from token 'sub'
  login             text        -- display only
  created_at, updated_at
  unique (provider, provider_subject)

user_preferences
  user_id           uuid primary key → users.id
  default_currency  char(3)     -- ISO 4217, e.g. INR, USD
  timezone          text        -- IANA, e.g. Asia/Kolkata

expenses
  id                uuid primary key
  user_id           uuid not null → users.id
  amount_minor      bigint not null check (amount_minor > 0)  -- integer minor units
  currency          char(3) not null
  category          text not null
  note              text
  occurred_on       date not null
  client_request_id uuid                    -- optional idempotency key
  created_at, updated_at
  unique (user_id, client_request_id)
  index (user_id, occurred_on desc)
  index (user_id, category, occurred_on)
```

**Invariants:**

- Money is stored as integer minor units plus ISO 4217 currency; no floating point. Currencies are never summed together. Aggregations group by currency.
- Dates are plain calendar dates; "today" is resolved in the user's configured timezone when Claude omits a date.
- All repository methods require `user_id`; there is no unscoped read/write helper.
- The application connects with a non-owner database role, and Phase 3 adds row-level security keyed on a per-transaction `app.current_user_id` setting as defense in depth.
- Not-found and not-owned both return the same "not found" result, so IDs cannot be probed across users.
- Per-user caps (for example, 10,000 expenses and bounded string lengths) protect the shared free database.

### 2.7 Tool surface

Natural language stays in Claude. Tools are small, typed, validated operations with descriptions that tell Claude when to use them.

| Tool | Phase | Notes |
| --- | --- | --- |
| `get_profile` / `set_preferences` | 2 | Default currency, timezone |
| `add_expense(amount, currency?, category, occurred_on?, note?, client_request_id?)` | 2 | Currency defaults to the user's profile, falling back to deployment `DEFAULT_CURRENCY` (INR); validates decimals for the currency |
| `list_expenses(from?, to?, category?, limit?, cursor?)` | 2 | Paginated, newest first, max 50 per page |
| `get_spending_summary(from, to, group_by?)` | 2 | Totals by category/period, per currency |
| `update_expense(id, ...)` | 2 | Partial update, ownership enforced |
| `delete_expense(id)` | 2 | Hard delete; tool description tells Claude to confirm first |
| `export_expenses(format)` | 3 | JSON/CSV for the user's own data |
| `delete_all_my_data(confirm="DELETE ALL")` | 3 | Privacy control; removes expenses/preferences |
| `set_budget` / `get_budget_status` | 4 | Only after core CRUD is stable |

---

## 3. Phased delivery

Each phase is one feature branch cut from `dev`, merged `feature/*` → `dev` → `main` only after its exit criteria pass. Phases are intentionally vertical: each ends with something deployed and verifiable.

### Phase 0 — Research, plan, and repository setup (this branch)

**Branch:** `feature/phase-0-plan`

**Deliverables**
- This research and plan document, README, ADR 0001, and production folder structure (`docs/PROJECT_STRUCTURE.md`).
- Repo hygiene: `.gitignore`, `.env.example` (names only), `compose.yaml` for local Postgres, `Makefile`, baseline CI workflow, PR template, deployment checklist.
- Personal identity and SSH remote configured locally; `main`, `dev`, and feature branch created.
- Starter demo (`random_number`) removed; package metadata sanitized to the personal identity; empty package skeleton with declared layer boundaries (`auth`, `domain`, `repositories`, `services`, `tools`, `observability`, `db`).

**Exit criteria**
- Written sources are linked and dated.
- Plan reviewed against the requirements (Claude Free/mobile, OAuth, per-user isolation, free-only, branch flow, test plan).
- Repository is clean; all commits are authored by the personal identity.
- `pyproject.toml` parses, `uv.lock` matches `pyproject.toml`, package builds, CI workflow YAML parses.
- No secrets, work email, or work account identifiers in tracked files.
- Plan reviewed and approved before Phase 1 implementation begins.

### Phase 1 — Deployable OAuth skeleton

**Branch:** `feature/phase-1-oauth-skeleton`

**Implementation status (2026-12-25):** local skeleton implemented and verified against local Postgres: `whoami` tool, Alembic `users` migration, FastMCP `GitHubProvider` wiring with encrypted Postgres OAuth storage, loopback-only `AUTH_MODE=dev` OAuth provider for local testing, host/origin guard, tests, and `scripts/local_smoke.py`. Remaining exit criteria require personal Render/Neon/GitHub OAuth App logins.

**Deliverables**
- FastMCP app with `/mcp` (Streamable HTTP) and `/healthz`.
- `GitHubProvider` configured with `PostgreSQLStore` + `FernetEncryptionWrapper`, explicit JWT signing key, registration TTL, CIMD + DCR enabled.
- FastMCP host/origin protection configured with the deployed Render hostname (after confirming Claude's requests pass it).
- Alembic migrations for `users` and OAuth storage; a `whoami`-style tool that returns only the caller's own user row.
- Personal GitHub OAuth Apps: one dev, one production (separate callback URLs).
- Neon projects/branches for dev and production; Render dev + production services.
- Claude env config documented (`.env.example` with names only).

**Exit criteria**
- Local tests prove `/mcp` returns `401` + PRM, metadata is valid, and a full OAuth login works against a test GitHub OAuth App.
- Restarting the Render service does not break OAuth state or existing tokens (proves Postgres storage, not disk).
- A test Claude custom connector completes OAuth and can call `whoami`; cold start after 15+ minutes idle is measured and documented.
- No secret appears in git, logs, or error responses.

### Phase 2 — Expense MVP usable from Claude

**Branch:** `feature/phase-2-expense-mvp`

**Implementation status (2026-12-25):** expense MVP implemented and verified locally through MCP OAuth E2E tests: preferences, add/list/summary/update/delete, cursor pagination, idempotency, validation, mixed-currency summaries, and cross-user isolation. New users default to INR (Rs) via `DEFAULT_CURRENCY=INR` and can switch their own currency (e.g. USD) through `set_preferences`. The manual Claude desktop/mobile pass remains pending because the connector is not deployed yet.

**Deliverables**
- Schema and migrations for `user_preferences` and `expenses`; repository with mandatory `user_id` scope.
- Tools: preferences, add/list/update/delete, spending summary, pagination, idempotency, validation limits.
- Tool descriptions tuned so Claude maps everyday phrasing ("coffee 180 yesterday", "how much did I spend on food this month?") correctly.
- Automated test suite and CI workflow; E2E script documented.

**Exit criteria**
- Unit, repository, MCP protocol, and OAuth tests pass in CI against Postgres.
- Cross-user isolation tests pass: user B cannot list, read, update, or delete user A's rows, including with a known expense ID.
- Manual Claude test passes on desktop and phone using the Free plan's single connector: add → list → summarize → update → delete, and data appears on both surfaces.
- Summary never mixes currencies; validation rejects zero/negative/over-precise amounts.

### Phase 3 — Hardening and privacy

**Branch:** `feature/phase-3-hardening`

**Implementation status (2026-12-25):** Phase 3 implemented: migration `0003_rls_hardening` adds the non-owner `expense_app` role, forced RLS policies on `users`/`user_preferences`/`expenses`, and transaction-scoped `app.user_id`; services switch to the role after provisioning. Added per-IP and per-user rate limits, expense/export quotas, `export_expenses` and `delete_all_my_data` tools, JSON logs with sensitive-data redaction, CI `pip-audit` + `gitleaks`, and `docs/SECURITY.md` with key-rotation procedures and checklist. Only branch protection remains a manual GitHub-UI step.

**Deliverables**
- Row-level security with a non-owner app role and transaction-scoped user ID.
- Rate limits and resource quotas per user and per IP; DCR TTL verified; abuse limits for the public endpoint.
- Export and delete-all-data tools; privacy/limitations section in README.
- Structured logs with token/PII redaction; `/healthz`; error handling that never leaks internals.
- CI gates: lint, format check, type check, tests, dependency audit, secret scan; branch protection on `dev` and `main`.
- Security review and documented key-rotation procedure.

**Exit criteria**
- Security checklist (section 4.3) is fully checked and recorded.
- RLS tests prove the database rejects cross-user access even if application code forgets a filter.
- Free-tier usage is measured against Neon and Render limits with headroom; guardrails documented.

### Phase 4 — Launch and iterate

**Branch:** `feature/phase-4-launch` (split additional feature branches as needed)

**Implementation status (2026-12-25):** Phase 4 implemented: monthly category budgets (`set_budget`, `get_budget_status`), recurring expenses (`add_recurring_expense`, `list_recurring_expenses`, `delete_recurring_expense`, `run_due_recurring_expenses` with idempotent posting), export category filter + CSV formula-injection sanitization, live Claude onboarding README, CHANGELOG, issue templates, release `v1.0.0`. Migration `0004_budgets_recurring` adds RLS-protected budget/recurring tables. GitHub ruleset `main` verified active for deletion/non-fast-forward on `dev`/`main`; its required-checks list is empty and needs `quality` + `secret-scan` added in the UI.

**Deliverables**
- README onboarding for adding the connector in Claude (web/desktop/mobile) with screenshots or a short demo.
- Budgets and recurring expenses, CSV/JSON export polish.
- Release `v1.0.0` on `main`; issue template; changelog.
- Re-verify all free-tier limits and Anthropic connector behavior on the release date.

**Exit criteria**
- A new user can go from clone/README to a working personal connector without private help.
- Release is tagged, `main == dev` at the merge commit, and the production connector is live.
- Known free-tier limits (cold start, storage caps, 6-hour restore window) are stated in the README.

### Phase 5 — Search, trends, and consistent categories

**Branch:** `feature/phase-5-search-trends-categories`

**Implementation status (2026-12-25):** Phase 5 implemented on the feature branch: canonical category/subcategory taxonomy with aliases and strict validation (`domain/categories.py`), `get_categories`, `search_expenses` (escaped literal ILIKE over notes/categories/subcategories with filters and cursor pagination), `get_monthly_trends` (1–24 month zero-filled per-currency buckets in the user's timezone), `group_by="subcategory"` and filters in `get_spending_summary`, `subcategory` on expenses/recurring templates/exports/imports of tool args, and migration `0005_expense_subcategory` (nullable columns + index, RLS unchanged). 195 tests pass. Merged through PR #1/#2, deployed, live verified, and tagged `v1.1.0`.

**Deliverables**
- Search expenses by text across notes, categories, and subcategories with date/category/subcategory filters and pagination.
- Month-by-month spending trends over a recent window with zero-filled months, per-currency totals, and category/subcategory filters.
- Canonical, well-known categories and subcategories with alias normalization so stored data and reports stay consistent; taxonomy discovery tool.

**Exit criteria**
- Aliases normalize to canonical values; invalid category/subcategory combinations return clear errors with valid choices.
- Search escaping treats `%`, `_`, and `\` literally; cross-user isolation holds for search and trends.
- Monthly trends are zero-filled and never sum across currencies; existing budgets and recurring templates continue to work with canonical categories.
- Local migration `0005_expense_subcategory`, full test suite, lint, and type checks pass; live deploy verified after merge.

### Phase 6 — Website, visual dashboard, and income tracking

**Branch:** `feature/phase-6-dashboard-incomes`

**Implementation status (2026-12-28):** Phase 6 implemented on the feature branch: public landing page at `/` and private visual dashboard at `/dashboard` served by the existing Render web service; dashboard login reuses the server OAuth authorization flow with PKCE and a signed HttpOnly session cookie; CSRF-protected quick add and monthly CSV export; RLS-protected `incomes` table (`migration 0006_incomes`) with income categories, six new MCP tools, quota setting, and `delete_all_my_data` coverage. 225 tests pass. Pending: PR merge to `dev` and `main`, Render deploy of migration `0006_incomes`, live website verification, and tag `v1.2.0`.

**Deliverables**
- Public home page with connector URL, setup steps, features, and copyable prompts.
- Separate React + Vite + TypeScript frontend repository (`expense_tracker_mcp_frontend`) deployed on Vercel, using the backend OAuth login flow with a bearer session token and allowed-origin CORS (`FRONTEND_URL`).
- GitHub sign-in/sign-up, visual spend/earnings dashboard (stat cards, trends, category donut, budgets, insights, recent transactions), quick add, and CSV export.
- Income tracking end to end alongside expenses with canonical income categories and privacy controls.

**Exit criteria**
- Website and dashboard work without paid services or third-party scripts; no data leakage between GitHub accounts.
- Dashboard session, CSRF, CSP, and API input validation are covered by tests.
- Income rows are RLS-protected, included in delete-all, and exportable via MCP and dashboard CSV.
- Local migration `0006_incomes`, full test suite, lint, type checks, package build, smoke test, and visual responsive checks pass; live deploy verified after merge.

### 3.1 Branch, merge, and review workflow

```text
main ──●────────────────────────●──────────────●──►   (releases only)
        \                      /              /
dev      ●────●────────●──────●────●─────────●        (integration)
               \       /          \         /
feature         ●──●──●            ●───●───●          (one per phase)
```

- `main` is protected and only receives merges from `dev` after staging E2E passes.
- `dev` only receives merges from `feature/*` after CI and review pass.
- Feature branches are deleted after merging. Never force-push shared branches.
- Feature → `dev`: squash merge, with test evidence in the PR description.
- `dev` → `main`: merge commit, release tag, rollback note.
- Every phase PR records: what changed, test commands and results, manual Claude E2E result, risk/rollback, and the review checklist from section 5.

---

## 4. Test plan

### 4.1 Test layers

| Layer | What it proves | How | Gate |
| --- | --- | --- | --- |
| Static | Clean, typed, parseable code and metadata | `ruff check`, `ruff format --check`, `mypy`, TOML validation, `uv lock --check`, `uv build` | Every commit |
| Unit | Business rules are correct | pytest for money (minor units, currency precision), dates/timezones, input schemas, limits | Every commit |
| Repository integration | SQL, migrations, and isolation are correct | pytest against real Postgres (Docker locally, service container in CI); migration up/down; IDOR tests; concurrent idempotent creates | Every commit |
| OAuth / auth | Protocol behavior is correct | `401` challenge + PRM contents, AS metadata, DCR and CIMD flows, PKCE enforcement, invalid/expired/tampered token rejection, audience binding, encrypted storage round-trip across app restart | Every commit from Phase 1 |
| MCP protocol | Tools are discoverable and well-typed | FastMCP client calls `tools/list` and every tool; schema assertions; error responses; pagination | Every commit from Phase 2 |
| Security | No cross-user access or secret leaks | Cross-tenant CRUD attempts, ID-based probing, log redaction checks, dependency audit, secret scan, RLS tests | Every commit; full pass in Phase 3 |
| E2E (staging + real Claude) | Real Claude clients work end to end | Manual script in section 4.2 against deployed dev; repeat on production at release | Every phase merge to `main` |
| Free-tier / resilience | It survives the free environment | Cold start timing, service restart, idle > 15 min, token refresh, DB scale-to-zero wake, quota checks | Phase 1 and each release |

### 4.2 Manual Claude E2E script (run on desktop and mobile)

1. In Claude, open **Customize → Connectors → Add custom connector** and enter the deployed `/mcp` URL. On Free, this uses the single connector slot; remove the old one before switching dev/prod.
2. Complete the OAuth redirect, sign in to GitHub, review the consent screen, approve.
3. "Add an expense: 250 for lunch today." → confirm the returned expense uses the profile's currency and date.
4. "Show my expenses this week." → confirm only this user's rows appear, newest first.
5. "How much did I spend on food this month?" → confirm the summary matches the rows and does not combine currencies.
6. "Change that lunch expense to 300 and category dinner." → confirm update by ID.
7. "Delete the dinner expense." → confirm Claude asks before deleting, and the row disappears.
8. Open Claude on the other surface (phone ↔ desktop) and read expenses → same data.
9. Sign in as a second GitHub account → empty data; attempting the first user's expense ID returns "not found".
10. Wait for Render's 15-minute spin-down, then reconnect and call a tool → measure wake time; if a request times out, retry and record the behavior.
11. Remove the connector in Claude and add it again → OAuth runs again, existing data remains.

### 4.3 Security checklist

- [ ] Every tool derives identity only from the validated token `sub`; no `user_id` argument exists.
- [ ] `/mcp` rejects requests without a valid token; health and OAuth discovery are the only public surfaces.
- [ ] Host/origin protection is enabled for the public hostname; requests with unexpected `Host`/`Origin` headers are rejected.
- [ ] OAuth JWT signing key and Fernet key are separate, high-entropy, stored only in Render env vars.
- [ ] OAuth client records and upstream tokens are encrypted in Postgres; logs never include tokens, codes, or secrets.
- [ ] GitHub OAuth scope is least privilege; no repo or email scope.
- [ ] DCR has a registration TTL; unauthenticated registration does not grow unbounded.
- [ ] Input validation and per-user quotas are enforced server-side.
- [ ] Cross-user tests pass for list, summary, update, delete, export, and delete-all.
- [ ] RLS enabled (Phase 3) with a non-owner app role; app does not connect as table owner.
- [ ] Dependency audit and secret scan pass; `.env` and secrets are gitignored.
- [ ] Error messages are generic; no stack traces, SQL, or tokens returned to clients.
- [ ] Free-tier limits and the 6-hour Neon restore window are documented to users.

---

## 5. Review process

Because this is a solo project, "review" means a recorded, evidence-based checklist — not an approval from a second human by default.

For each phase:

1. Open a PR from `feature/*` to `dev` (or use GitHub's compare view when PR creation is unavailable) and wait for CI.
2. Re-read the diff against this plan; confirm scope, security invariants, and test evidence.
3. Optionally request an independent reviewer (human or a fresh agent with no prior context) and resolve every blocking finding.
4. Merge to `dev`, deploy dev, and run the manual Claude E2E script.
5. Open `dev` → `main` release PR with the E2E result, then merge and tag.

**Phase 0 self-review (2026-12-25):** plan checked against all stated requirements; every cited source URL returned HTTP 200; lockfile, build, YAML, and local links checked; merge waits for owner approval of this document.

---

## 6. Free-tier guardrails and risks

| Risk | Impact | Mitigation / decision point |
| --- | --- | --- |
| Render cold start (~1 min) causes Claude connect or tool-call timeouts | Connector feels broken after idle | Measure in Phase 1; use stateless HTTP; if unacceptable, evaluate a low-frequency `/healthz` warm-up within the 750-hour cap or migrate hosting (FastMCP Gateway free tier) |
| Render filesystem is ephemeral | OAuth state lost on restart | Never use the default disk store; Postgres store only; test restart in Phase 1 |
| Render 750 hours/month per workspace | Service suspended at month end | One service; free spin-down keeps usage below the cap; do not run prod + dev 24/7; monitor usage |
| Neon 100 CU-hours/project/month and 1 GB storage | Project suspended or writes blocked | Scale-to-zero; indexes; row caps; rare full scans; test on separate Neon project/branch; watch usage |
| Neon free has 6-hour restore history only | Data loss beyond 6 hours is unrecoverable | Phase 3 export tool; state limitation in README; users keep their own exports |
| Public endpoint + DCR + any GitHub user can sign up | Abuse, storage exhaustion | Registration TTL, per-user caps, rate limits (Phase 3), least-privilege auth; restrict deployment visibility later if needed |
| Free-tier terms change | Cost or outage | Re-verify limits at every phase start and before release; all choices are portable (standard Postgres + FastMCP over HTTP) |
| Work/personal account mix-up | Wrong identity on commits or cloud resources | Personal `github-personal` SSH alias, local repo-only git identity, personal Noreply email, personal accounts for OAuth/Render/Neon; verify author before every push |
| GitHub OAuth App callback is fixed per app | Dev and prod collide | Create separate personal OAuth Apps for dev and prod in Phase 1 |

---

## 7. Account and secret hygiene

- **Git remote:** `git@github-personal:shivampandey777/expense_tracker_mcp.git` (SSH alias verified to authenticate as `shivampandey777`).
- **Git identity:** configured locally in this repo only: `shivampandey777 <126339561+shivampandey777@users.noreply.github.com>`. Global config is untouched and still points at a different account; never push with it.
- **Cloud accounts:** GitHub OAuth Apps, Render, and Neon are all created under the personal GitHub account, never an organization or work SSO.
- **Secrets:** only in Render environment variables (and GitHub Actions secrets if needed); `.env` is gitignored; no real credentials in `.env.example` or docs.
- **Separation:** `DATABASE_URL`, `JWT_SIGNING_KEY`, `OAUTH_STORE_ENCRYPTION_KEY`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `BASE_URL` are distinct values; dev and prod use separate OAuth Apps and databases.

---

## 8. Open questions for Phase 1

1. Does Claude Free's connector connect cleanly after a Render cold start, and what timeout/retry behavior occurs? If poor, pick warm-up vs. FastMCP Gateway free tier.
2. Does CIMD or DCR get negotiated with Claude in practice? Both are enabled; record the actual flow in the Phase 1 notes.
3. Does `required_scopes=["read:user"]` pass FastMCP's GitHub scope verification, or is the default `user` scope needed?
4. Is `stateless_http=True` fully compatible with FastMCP's OAuth provider and Claude's Streamable HTTP client?
5. Which default categories should ship in Phase 2? (Default currency is decided: deployment default `INR` via `DEFAULT_CURRENCY`, always overridable per user via `set_preferences`, e.g. USD.)
6. **Resolved (2026-12-25):** Neon's pooled and direct URLs include `channel_binding=require`, which asyncpg rejects; SQLAlchemy also needs `sslmode` translated to `ssl`. `Settings` now strips `channel_binding` and translates `sslmode`→`ssl` for SQLAlchemy, verified with migrations and `/healthz` against the linked Neon project. FastMCP's `PostgreSQLStore` DSN uses `sslmode` directly.

---

## Sources (accessed 2026-12-25)

- Anthropic Help Center — [Get started with custom connectors using remote MCP](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp): plans, Free connector limit, surfaces, HTTPS/443, OAuth options, refresh tokens.
- Model Context Protocol — [Authorization specification, revision 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization): resource-server model, PRM, PKCE, resource indicators, CIMD vs. DCR, issuer validation.
- FastMCP — [OAuth Proxy](https://gofastmcp.com/servers/auth/oauth-proxy): `GitHubProvider`, CIMD/DCR, `client_storage`, JWT signing key, production requirements, storage and restart behavior.
- FastMCP — [HTTP Deployment](https://gofastmcp.com/deployment/http): Streamable HTTP with uvicorn, `/mcp` path, custom health route, stateless HTTP, production notes.
- FastMCP — [FastMCP Gateway](https://gofastmcp.com/docs/deployment/fastmcp-gateway): managed hosting and free personal tier.
- Render — [Free tier documentation](https://render.com/docs/free): instance hours, CPU/RAM, spin-down, cold start, ephemeral disk, free Postgres expiry.
- Neon — [Pricing](https://neon.com/pricing): free plan storage, compute hours, scale to zero, restore window, credit card requirement.
- GitHub Docs — [Creating an OAuth app](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/creating-an-oauth-app) and [scopes for OAuth apps](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps): callback URL setup; `read:user` reads profile data without granting email access.
- Supabase — [Pricing](https://supabase.com/pricing): free projects pause after one week of inactivity.
- Cloudflare — [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/): Workers Free includes 100,000 requests/day.
- Local package inspection — `fastmcp 4.2.11`, `py-key-value-aio 0.5.0` (`GitHubProvider`, `PostgreSQLStore`, `FernetEncryptionWrapper`) in the project virtual environment.
