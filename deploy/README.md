# Deployment — personal accounts only

All accounts and resources are created under the **personal** GitHub account (`shivampandey777`), never a work account or organization. No paid resources or credit cards are used.

## What you need to create (one-time)

1. **Neon Free Postgres** — database plus encrypted OAuth state.
2. **Render Free Web Service** — runs the FastMCP server on HTTPS 443.
3. **GitHub OAuth App** — sign-in for users of the connector.

The order below avoids the callback-URL chicken-and-egg: create Neon, create Render to reserve its URL, create the GitHub OAuth App, then add credentials to Render and deploy.

## 1. Neon (database)

- [ ] Sign in at neon.com with the personal GitHub account. This repo is already linked to project `expense-tracker-prod` (`frosty-bread-27710643`) via `.neon` and `neon.ts`, and migrations `0001`–`0002` have been applied to its `production` branch.
- [ ] In the Neon console, copy the **pooled** connection string (`DATABASE_URL`) and the **unpooled** one (`DATABASE_URL_UNPOOLED`).
- [ ] Keep them for Render. The app automatically strips Neon's `channel_binding` parameter and translates `sslmode` for SQLAlchemy, so paste the Neon URL unchanged. Do not paste it into chat or git.
- [ ] To migrate a fresh Neon branch manually: `DATABASE_URL="<unpooled-url>" uv run alembic upgrade head` (the Render start command also runs `alembic upgrade head` using the pooled URL).

## 2. Render (hosting)

- [ ] Sign in at render.com with the personal GitHub account.
- [ ] **New → Web Service** → connect `shivampandey777/expense_tracker_mcp` (personal repo) → branch `main`.
- [ ] Choose the **Free** instance. Name it, e.g. `expense-tracker-mcp`; note the URL Render assigns: `https://<service>.onrender.com` (this is `BASE_URL`).
- [ ] Build command: `pip install uv && uv sync --frozen --no-dev`
- [ ] Start command: `uv run --frozen --no-dev alembic upgrade head && uv run --frozen --no-dev python -m expense_tracker_mcp`
- [ ] Health check path: `/healthz`

## 3. GitHub OAuth App (sign-in)

- [ ] Under `shivampandey777`: **Settings → Developer settings → OAuth Apps → New OAuth App**.
- [ ] Homepage URL: `https://<service>.onrender.com`
- [ ] Authorization callback URL: `https://<service>.onrender.com/auth/callback`
- [ ] Create the app, generate a client secret, and keep the Client ID and secret for Render.

## 4. Secrets

Generate on your machine (do not reuse these examples):

```bash
openssl rand -base64 48
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

First value → `JWT_SIGNING_KEY`; second → `OAUTH_STORE_ENCRYPTION_KEY`.

## 5. Render environment variables

Add these in Render → Environment. `PORT` is injected by Render automatically; do not hard-code it.

| Variable | Value |
| --- | --- |
| `ENVIRONMENT` | `production` |
| `AUTH_MODE` | `github` |
| `HOST` | `0.0.0.0` |
| `BASE_URL` | `https://<service>.onrender.com` (exact origin, no trailing slash) |
| `STATELESS_HTTP` | `true` |
| `TRUST_PROXY_HEADERS` | `true` on Render (per-IP limits use `X-Forwarded-For`); `false` locally |
| `DEFAULT_CURRENCY` | `INR` (new users get Rs; they can switch to USD per user) |
| `RATE_LIMIT_IP_PER_MINUTE` | `120` (optional; default shown) |
| `RATE_LIMIT_USER_PER_MINUTE` | `60` (optional; default shown) |
| `MAX_EXPENSES_PER_USER` | `10000` (optional; default shown) |
| `MAX_INCOMES_PER_USER` | `10000` (optional; default shown) |
| `MAX_EXPORT_ROWS` | `5000` (optional; default shown) |
| `DATABASE_URL` | Neon pooled connection string |
| `GITHUB_CLIENT_ID` | From step 3 |
| `GITHUB_CLIENT_SECRET` | From step 3 |
| `GITHUB_SCOPES` | `read:user` (if GitHub rejects scope verification, use `user`) |
| `JWT_SIGNING_KEY` | From step 4 |
| `OAUTH_STORE_ENCRYPTION_KEY` | From step 4 |
| `OAUTH_STORE_TABLE` | `oauth_kv_store` |
| `OAUTH_CLIENT_REGISTRATION_TTL_SECONDS` | `2592000` |

Save and deploy. The start command runs `alembic upgrade head` first, creating/migrating `users`, `user_preferences`, and `expenses`, the `expense_app` non-owner RLS role, and forced row-level security policies; FastMCP auto-creates `oauth_kv_store` on first OAuth use. Existing sessions keep working during the deploy because the connecting owner has `BYPASSRLS`; user-data queries switch to `expense_app` inside each transaction.

## 6. Verify before connecting Claude

- [ ] `GET https://<service>.onrender.com/healthz` returns `200 {"status":"ok"}`.
- [ ] `POST https://<service>.onrender.com/mcp` without a token returns `401` with `WWW-Authenticate: Bearer scope="read:user", resource_metadata="https://<service>.onrender.com/.well-known/oauth-protected-resource/mcp"`.
- [ ] That Protected Resource Metadata URL lists `https://<service>.onrender.com/` as an authorization server.
- [ ] `GET https://<service>.onrender.com/.well-known/oauth-authorization-server` lists `/authorize`, `/token`, and `/register`, with `S256`.
- [ ] If the pooled Neon URL is slow or reset during startup, retry with Neon's direct (non-pooler) `DATABASE_URL_UNPOOLED` value in `DATABASE_URL`.

## 7. Connect Claude

- [ ] Claude → **Customize → Connectors → Add custom connector** → `https://<service>.onrender.com/mcp`. On Claude Free this uses the single custom-connector slot.
- [ ] Complete GitHub sign-in and consent.
- [ ] Ask: "spent 250 on lunch today" → creates an INR expense using the INR default.
- [ ] Ask: "how much did I spend this month?" → summary in INR.
- [ ] Ask: "show my expenses" → list.
- [ ] Ask: "use USD from now on" → `set_preferences(default_currency="USD")`; a new "spent 10 on coffee" is USD. Say "use INR" to switch back.
- [ ] Restart the Render service and call `whoami` again: the session and data must survive.

## Security operations

- See [docs/SECURITY.md](../docs/SECURITY.md) for the RLS design, rate limits/quotas, privacy behavior, key-rotation procedures (`JWT_SIGNING_KEY`, `OAUTH_STORE_ENCRYPTION_KEY`, GitHub client secret, `DATABASE_URL`), security checklist, and free-tier usage.
- The active GitHub ruleset `main` blocks deletion and force-pushes on `dev` and `main`. Its required-status-checks list is currently empty; add `quality` and `secret-scan` (the job check-run names) in Settings → Rules → Rulesets → `main`. This is a manual owner-only step.
- CI runs `pip-audit` and `gitleaks` (v3) in addition to lint, format, mypy, and the Postgres-backed test suite.

## Guardrails

- `AUTH_MODE=dev` is refused in production and on non-loopback URLs; never run it on Render.
- No secrets in this repository or in chat. Use Render env vars only.
- Do not enable paid plans, add-ons, or auto-scaling.
- Neon Free has a 6-hour restore window; do not treat it as a backup.
- Render Free sleeps after 15 idle minutes and wakes in about a minute; the first Claude request after idle can be slow.
