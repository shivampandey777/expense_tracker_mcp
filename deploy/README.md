# Deployment — Phase 1 (personal accounts only)

All accounts and resources are created under the **personal** GitHub account (`shivampandey777`), never a work account or organization. No paid resources or credit cards are used.

## Services

| Environment | Hosting | Database | OAuth App |
| --- | --- | --- | --- |
| Production | Render Free Web Service (`expense-mcp`) | Neon Free project `expense-tracker-prod` | `expense-tracker-mcp-prod` |
| Development | Render Free Web Service (`expense-mcp-dev`) | Neon Free project `expense-tracker-dev` | `expense-tracker-mcp-dev` |

Keep only one free Render web service awake at a time unless you have checked the 750-instance-hour monthly allowance. Local development uses the loopback `AUTH_MODE=dev` provider instead of a deployed dev service until needed.

## Setup checklist

- [ ] Create a Neon Free project and copy its **pooled** Postgres connection string into `DATABASE_URL`.
- [ ] Create a GitHub OAuth App under `shivampandey777`:
  - Homepage URL: `https://<service>.onrender.com`
  - Authorization callback URL: `https://<service>.onrender.com/auth/callback`
- [ ] Generate independent secrets per environment:
  - `JWT_SIGNING_KEY`: `openssl rand -base64 48`
  - `OAUTH_STORE_ENCRYPTION_KEY`: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
- [ ] Create a Render Free Web Service from this repository.
  - Build command: `pip install uv && uv sync --frozen --no-dev`
  - Start command: `uv run --frozen --no-dev alembic upgrade head && uv run --frozen --no-dev python -m expense_tracker_mcp`
  - Health check path: `/healthz`
- [ ] Set environment variables from `.env.example`, including:
  - `ENVIRONMENT=production`
  - `AUTH_MODE=github`
  - `BASE_URL=https://<service>.onrender.com` (exact HTTPS origin, no trailing slash)
  - `HOST=0.0.0.0` and `PORT` from Render (do not hard-code 8000)
  - `STATELESS_HTTP=true`
  - `DATABASE_URL`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `JWT_SIGNING_KEY`, `OAUTH_STORE_ENCRYPTION_KEY`
  - `GITHUB_SCOPES=read:user` — if GitHub rejects scope verification for `read:user`, fall back to `user` and record the change.
- [ ] Deploy and verify before connecting Claude:
  1. `GET /healthz` returns `200 {"status":"ok"}`.
  2. `POST /mcp` without a token returns `401` with `WWW-Authenticate: Bearer scope="read:user", resource_metadata="https://<service>.onrender.com/.well-known/oauth-protected-resource/mcp"`.
  3. That Protected Resource Metadata URL returns the service as `authorization_servers`.
  4. `GET /.well-known/oauth-authorization-server` lists `/authorize`, `/token`, and `/register`, with `S256`.
  5. `oauth_kv_store` exists in Neon after the first client registration.
- [ ] In Claude (Customize → Connectors → Add custom connector), enter `https://<service>.onrender.com/mcp`. On Claude Free this uses the single custom-connector slot.
- [ ] Complete GitHub sign-in and consent, then ask Claude to call `whoami`. It should return your GitHub login and a UUID.
- [ ] Restart the Render service and call `whoami` again: the OAuth session and user row must survive (proves Postgres-backed OAuth state and encrypted upstream tokens).
- [ ] Wait 15+ minutes for Render to spin down, reconnect, and record cold-start behavior in the Phase 1 notes.
- [ ] After the first launch, enable branch protection on `dev` and `main` so CI must pass.

## Guardrails

- `AUTH_MODE=dev` is refused in production and on non-loopback URLs; never try to run it on Render.
- No secrets belong in this repository. Use Render environment variables only.
- Do not enable paid plans, add-ons, or auto-scaling for this project.
- Neon Free has a 6-hour restore window; do not treat it as a backup.
