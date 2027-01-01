# Security, Privacy, and Operations

- **Status:** Phase 3 hardening implemented (2026-12-25); website, dashboard, and income tracking added in Phase 6 (2026-12-28); reliability/observability layer added in Phase 7 (2027-01-01)
- **Scope:** deployed service `https://expense-tracker-mcp-r84n.onrender.com` (MCP at `/mcp`, website at `/`, dashboard at `/dashboard`)

## 1. Tenant isolation

Every tool derives the caller from the verified OAuth access token (`sub` + `login`) and never accepts a `user_id` argument.

Defense in depth:

1. **Application scoping** — repository queries require `user_id` and filter by it.
2. **Database-enforced RLS** — services provision/find the user as the connection owner, then call `enforce_user_scope(session, user.id)` before any user-data query. That runs, inside the same transaction:

   ```sql
   SET LOCAL ROLE expense_app;
   SELECT set_config('app.user_id', '<user uuid>', true);
   ```

   `expense_app` is a non-login, non-owner, `NOBYPASSRLS` role. `users`, `user_preferences`, `expenses`, `incomes`, `budgets`, and `recurring_expenses` have RLS enabled and forced, with policies `column = app_current_user_id()`. Without `app.user_id`, the app role sees zero rows; cross-tenant writes fail the `WITH CHECK` policy. Both settings are transaction-local and reset automatically.
3. **Non-owner DML only** — `expense_app` has only `SELECT, UPDATE` on `users` (no insert/delete) and `SELECT, INSERT, UPDATE, DELETE` on `user_preferences`/`expenses`/`incomes`/`budgets`/`recurring_expenses`; it has no privileges on `oauth_kv_store`.

Proven by `tests/integration/test_rls.py`: unscoped `SELECT`, `UPDATE`, `DELETE`, and forged `INSERT`/owner-change attempts as `expense_app` cannot read or modify another user's rows.

## 2. Rate limits and quotas

Defaults (configurable through environment variables; validated positive):

| Control | Default | Scope |
| --- | --- | --- |
| `RATE_LIMIT_IP_PER_MINUTE` | 120/min | HTTP/OAuth requests per client IP; `/healthz` exempt; uses `X-Forwarded-For` only when `TRUST_PROXY_HEADERS=true` (set on Render) |
| `RATE_LIMIT_USER_PER_MINUTE` | 60/min | MCP tool calls per authenticated user |
| `MAX_EXPENSES_PER_USER` | 10,000 | Expense rows per user; adds rejected at limit |
| `MAX_INCOMES_PER_USER` | 10,000 | Income rows per user; adds rejected at limit |
| `MAX_EXPORT_ROWS` | 5,000 | Rows per export call; suggest narrowing dates if exceeded |

Other bounds: list page size 1–50, category ≤ 64 chars, note ≤ 500 chars, amount ≤ 1,000,000,000 major units and exact currency precision, summary range ≤ 3,660 days, dates 1900-01-01 to 2100-12-31, OAuth DCR client registration TTL 30 days (`OAUTH_CLIENT_REGISTRATION_TTL_SECONDS`), request body limit 4 MiB (FastMCP default), dashboard quick-add body ≤ 64 KiB, dashboard export ≤ 5,000 rows per month.

**Limitation:** rate-limit counters are in-memory per process. They reset on restart/redeploy and are not shared across instances. This matches the single-instance Render Free deployment; move to Postgres/Key Value-backed counters if scaling out.

## 3. Authentication and transport

- Production uses FastMCP `GitHubProvider` with OAuth 2.1, PKCE S256, CIMD + DCR, mandatory consent, audience/resource binding, and a 30-day DCR TTL.
- GitHub scope is `read:user` (profile only; no email or repository scope requested).
- `JWT_SIGNING_KEY` (≥ 32 chars) and `OAUTH_STORE_ENCRYPTION_KEY` (valid Fernet key) are separate secrets kept only in Render env vars.
- OAuth client records, consent state, and upstream tokens live in Neon `oauth_kv_store`, encrypted with Fernet. `AUTH_MODE=dev` is refused in production and on non-loopback URLs/hosts.
- Production Host/Origin protection is strict for the public hostname; `/healthz` and OAuth discovery are the only unauthenticated surfaces.
- Production runs with `mask_error_details=True`; expected domain failures are converted to `ToolError` with safe messages, unexpected errors are masked.

### Website and dashboard session security (Phase 6)

- `/dashboard/login` registers our own public OAuth client (`expense-tracker-dashboard-*`, redirect URI `${BASE_URL}/dashboard/callback`) with the same server authorization flow, then completes PKCE S256 and authorization-code exchange server-side. The resulting dashboard session is a signed HttpOnly cookie (`et_session`, SameSite=Lax, Secure on HTTPS, 7-day TTL) whose HMAC key is derived from `JWT_SIGNING_KEY` with a separate domain label; rotating `JWT_SIGNING_KEY` invalidates dashboard sessions.
- Dashboard pages and APIs are never public: `/dashboard` redirects to `/?signin=required` without a valid session, and `/api/dashboard/*` returns 401 JSON. All service calls use `enforce_user_scope`, so Postgres RLS applies to dashboard reads, quick add, and CSV export.
- `POST /api/dashboard/transactions` requires a per-session CSRF token in `X-CSRF-Token` (double-checked with constant-time compare) plus a JSON content-type and a 64 KiB body cap for cookie sessions.
- Separate frontend (Vercel): `/dashboard/login?next=<url>` only accepts `next` origins listed in `FRONTEND_URL` (or the server origin / dev loopback Vite origins); after OAuth the callback redirects to `<next>#token=<signed-session-token>` so the token stays out of query logs/referrers. Dashboard API and CSV routes accept `Authorization: Bearer <session token>` (no cross-site cookies); CSRF is skipped only for bearer-authenticated requests. CORS allows only configured frontend origins with `Authorization`, `Content-Type`, and `X-CSRF-Token`, and exposes `Content-Disposition`.
- Website HTML sets `Content-Security-Policy` (`default-src 'self'; script-src 'self'; frame-ancestors 'none'; form-action 'self'`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Cache-Control: no-store`. No third-party scripts, fonts, or CDNs are loaded.
- Public website assets are limited to static `/static/site.css`, `/static/landing.js`, `/static/dashboard.js`, `/logo.svg`, and `/favicon.ico`; no user data is embedded in the landing page.

## 4. Privacy and data handling

What is stored: GitHub numeric subject + login, currency/timezone preferences, expense rows, income rows, budgets, recurring templates, and encrypted OAuth records. The app does not request or store email addresses, and never logs amounts, notes, tokens, or authorization codes.

- **Structured logs:** JSON records with a redaction filter for `Bearer …`, `access_token`/`refresh_token`/`client_secret`/`code` query values, GitHub tokens (`ghp_…`, `github_pat_…`), and JWTs. Uvicorn access logs strip query strings so OAuth codes never appear.
- **Export:** `export_expenses` and `export_incomes` return the caller's own rows as JSON or CSV; the dashboard also offers a monthly CSV for the selected currency.
- **Deletion:** `delete_expense`/`delete_income` remove one row; `delete_all_my_data(confirm="DELETE ALL")` removes all expenses, income rows, and preferences for the caller. The minimal `users` row remains so the user can start fresh.
- **Backups:** Neon Free provides only a 6-hour restore window and no managed backups. Users should use `export_expenses` for their own backup. Do not treat the database as an archive.

## 5. Key rotation

Never commit secrets. Change them in Render → `expense_tracker_mcp` → Environment → Save Changes (triggers a deploy). Rotate one secret at a time and verify `/healthz` and one `whoami` call after each.

### `JWT_SIGNING_KEY`

1. Generate: `openssl rand -base64 48`.
2. Update Render `JWT_SIGNING_KEY` and redeploy.
3. Effect: all FastMCP-issued access/refresh tokens become invalid immediately; clients reconnect through OAuth. Expenses and encrypted upstream tokens are unaffected.

### `OAUTH_STORE_ENCRYPTION_KEY`

1. Generate: `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
2. Using the Neon owner connection, clear stale encrypted OAuth state before the new key takes effect: `DELETE FROM oauth_kv_store;` (owner SQL in the Neon console). Do **not** use the unencrypted `DATABASE_URL` in chat; run it in Neon SQL editor.
3. Update Render `OAUTH_STORE_ENCRYPTION_KEY` and redeploy.
4. Effect: existing OAuth client registrations/upstream tokens are gone, so clients re-register and re-authenticate. User expenses and preferences are untouched.

### `GITHUB_CLIENT_SECRET`

1. GitHub → personal OAuth App → **Generate a new client secret** (shown once).
2. Update Render `GITHUB_CLIENT_SECRET`; keep `GITHUB_CLIENT_ID` unchanged; redeploy.
3. Effect: existing sessions continue until expiry; new OAuth flows and token refreshes use the new secret. Never reuse a secret from a different OAuth App.

### `DATABASE_URL` / Neon credentials

1. Rotate the role password in Neon console, update `DATABASE_URL` (pooled) and any local copies, redeploy.
2. Confirm `/healthz` shows the database is reachable and logs show no connection errors.

## 6. Security checklist (Phase 3)

- [x] Every tool derives identity only from the validated token `sub`; no `user_id` argument exists.
- [x] `/mcp` rejects requests without a valid token; only `/healthz` and OAuth discovery are public.
- [x] Host/origin protection is enabled for the production hostname.
- [x] OAuth JWT signing key and Fernet key are separate, high-entropy, and stored only in Render env vars.
- [x] OAuth client records and upstream tokens are encrypted in Postgres; logs redact tokens/codes/query strings.
- [x] GitHub OAuth scope is least privilege (`read:user`; no repo or email scope).
- [x] DCR has a 30-day registration TTL and is verified by test.
- [x] Input validation, per-user expense quota, export cap, per-IP limit, and per-user tool rate limit are enforced server-side.
- [x] Cross-user tests pass for list, summary, update, delete, export, delete-all, and raw-SQL RLS bypass attempts.
- [x] RLS enabled and forced on `users`, `user_preferences`, and `expenses`; app uses non-owner `expense_app` role inside transactions.
- [x] Dependency audit (`pip-audit`) and secret scan (`gitleaks`) gates are in CI; `pip-audit` is clean locally.
- [x] Production error masking and user-facing tool errors are in place.
- [x] Dashboard APIs require a signed HttpOnly session; quick add requires the per-session CSRF token; website responses send CSP/nosniff/frame-deny headers; no third-party scripts.
- [x] Income rows are RLS-protected, covered by cross-user tests, included in delete-all, and exportable.
- [x] Free-tier limits and the 6-hour Neon restore window are documented.
- [~] Branch protection on `dev` and `main` — active ruleset `main` blocks deletion and force-pushes on both, **but its required-status-checks list is empty**; add `quality` and `secret-scan` in the ruleset UI (manual owner step below).

## 7. Free-tier usage (measured 2026-12-25)

- **Neon Free:** after release `v1.0.0` / migration `0004_budgets_recurring` on the `production` branch, database size `8,536 kB` (~8.5 MB) of the 1 GB per-project limit (<1%); 1 user, 1 preference row, 0 expenses, 0 budgets, 0 recurring templates at measurement. Compute scales to zero after 5 minutes. 6-hour restore window. `expense_app` confirmed `NOBYPASSRLS`, `NOLOGIN`; policies present on `users`, `user_preferences`, `expenses`, `budgets`, and `recurring_expenses`.
- **Render Free:** one web service on the free instance (0.1 CPU / 512 MB), 750 instance-hours per workspace per month; sleeps after 15 minutes idle. No paid add-ons, no persistent disk, no credit card.
- **Headroom:** limits are configured for thousands of rows per user while actual usage is a single user and a few MB, so quota/rate settings have wide headroom. Re-measure in the Neon console and Render dashboard after adding real users.

## 8. Remaining manual security step

Ruleset `main` (id `30501995`) is active on `refs/heads/main` and `refs/heads/dev` with deletion and non-fast-forward blocked — verified via the public rulesets API on 2026-12-25. Its `required_status_checks` rule currently lists **no checks**. In GitHub → Settings → Rules → Rulesets → `main`, edit **Require status checks to pass** and add the check names **`quality`** and **`secret-scan`** (the exact check-run names produced by `.github/workflows/ci.yml`). Optionally add a pull-request rule. This requires the repo owner in the GitHub UI; the agent's personal SSH key cannot change rulesets through git.
