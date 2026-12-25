# Render environment variables (template — no real secrets)

Service URL: `https://expense-tracker-mcp-r84n.onrender.com`

Fill the `REPLACE_ME_*` values, then copy the whole block into Render → your service → **Environment → Add from .env** (or paste each line). Do not set `PORT`; Render injects it.

```dotenv
ENVIRONMENT=production
AUTH_MODE=github
HOST=0.0.0.0
BASE_URL=https://expense-tracker-mcp-r84n.onrender.com
STATELESS_HTTP=true
TRUST_PROXY_HEADERS=true
DEFAULT_CURRENCY=INR
DATABASE_URL=REPLACE_ME_NEON_POOLED_DATABASE_URL
GITHUB_CLIENT_ID=REPLACE_ME_GITHUB_CLIENT_ID
GITHUB_CLIENT_SECRET=REPLACE_ME_GITHUB_CLIENT_SECRET
GITHUB_SCOPES=read:user
JWT_SIGNING_KEY=REPLACE_ME_OUTPUT_OF_OPENSSL_RAND_BASE64_48
OAUTH_STORE_ENCRYPTION_KEY=REPLACE_ME_FERNET_KEY
OAUTH_STORE_TABLE=oauth_kv_store
OAUTH_CLIENT_REGISTRATION_TTL_SECONDS=2592000
```

Value sources:

- `DATABASE_URL`: pooled Neon URL — the `DATABASE_URL` value in your local `.env` (pooled, hostname contains `-pooler`).
- `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET`: create a personal GitHub OAuth App with Homepage URL `https://expense-tracker-mcp-r84n.onrender.com` and Authorization callback URL `https://expense-tracker-mcp-r84n.onrender.com/auth/callback`.
- `JWT_SIGNING_KEY`: output of `openssl rand -base64 48`.
- `OAUTH_STORE_ENCRYPTION_KEY`: output of `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

If GitHub login later reports a scope error, change `GITHUB_SCOPES=read:user` to `GITHUB_SCOPES=user`.
