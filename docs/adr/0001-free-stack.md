# ADR 0001 — Free remote MCP stack: FastMCP on Render + Neon + GitHub OAuth

- **Status:** Proposed (Phase 0)
- **Date:** 2026-12-25
- **Deciders:** `shivampandey777` (personal account)

## Context

We need an expense tracker reachable from Claude web, desktop, and mobile through a custom remote MCP connector, with OAuth sign-in and isolated per-user data, at zero cost. Anthropic's cloud connects to the server, so it must be public HTTPS on port 443. Claude Free allows one custom connector. The server is Python (FastMCP 4).

## Decision

1. **Application:** Python 3.11+, FastMCP 4 over Streamable HTTP at `/mcp`.
2. **Auth:** FastMCP `GitHubProvider` OAuth proxy with CIMD + DCR, explicit JWT signing key, and `PostgreSQLStore` wrapped in `FernetEncryptionWrapper` for client records and upstream tokens. GitHub OAuth Apps live under the personal account.
3. **Database:** Neon Free Postgres holds both application tables and encrypted OAuth state.
4. **Hosting:** Render Free Web Service (HTTPS 443, ephemeral filesystem, 750 instance-hours/month, spins down after 15 minutes idle and wakes on the next request). Render free **web services do not expire after 30 days**; only Render's free **Postgres** expires after 30 days, and we do not use it.
5. **CI:** GitHub Actions on the public personal repository.

## Why not the alternatives

- **Render free Postgres:** expires 30 days after creation even while active (deleted after a 14-day grace period). Not used; Neon Free is permanent and scales to zero instead.
- **Supabase free:** pauses on inactivity and duplicates auth we do not need.
- **Cloudflare Workers + D1:** strong free tier, but requires rewriting the Python FastMCP server in TypeScript.
- **FastMCP Gateway free tier:** promising managed fallback, but quotas and per-user storage behavior are not documented enough for the primary choice.
- **Disk-backed OAuth store:** Render's filesystem is wiped on restart/redeploy; tokens and client registrations would be lost.

## Consequences

- Free-tier limits are real constraints; see `docs/PLAN.md` section 6 for guardrails and risks.
- Cold starts (~1 minute after 15 idle minutes) must be measured in Phase 1 before committing to Render for production.
- Neon's 6-hour restore window means exports are required for user-controlled backups.
- The stack is portable: standard Postgres and standard MCP/OAuth over HTTP; moving hosts later does not require changing the data model.
