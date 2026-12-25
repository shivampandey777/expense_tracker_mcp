# Deployment (Phase 1)

All accounts and resources are created under the **personal** GitHub account (`shivampandey777`), never a work account or organization.

## Planned services

| Environment | Hosting | Database | OAuth App |
| --- | --- | --- | --- |
| Production | Render Free Web Service (`expense-mcp`) | Neon Free project `expense-tracker-prod` | `expense-tracker-mcp-prod` |
| Development | Render Free Web Service (`expense-mcp-dev`) | Neon Free project `expense-tracker-dev` | `expense-tracker-mcp-dev` |

Keep only one free Render web service running at a time unless the 750-instance-hour monthly allowance has been checked.

## Manual setup checklist

- [ ] Create a Neon Free project for the environment and copy its pooled Postgres connection string.
- [ ] Create a GitHub OAuth App under `shivampandey777` with callback URL `https://<service>.onrender.com/auth/callback`.
- [ ] Generate separate values for `JWT_SIGNING_KEY` and `OAUTH_STORE_ENCRYPTION_KEY`.
- [ ] Create a Render Free Web Service from this repository, set the branch (`main` for production, `dev` for development), and add environment variables from `.env.example`.
- [ ] Set `BASE_URL` to the exact public HTTPS origin (no trailing slash).
- [ ] Deploy, then verify `/healthz`, the `401` challenge on `/mcp`, and Protected Resource Metadata before connecting Claude.
- [ ] After the first launch, enable branch protection on `dev` and `main` so CI must pass.

No secrets belong in this repository. Do not create paid resources or add a credit card for this project.
