# Expense Tracker MCP

Track personal expenses in natural language from Claude (web, desktop, and mobile) over a remote MCP server, with GitHub OAuth and isolated per-user data.

**Status:** Phase 0 — research, plan, repository setup, and production folder structure complete. No application code is written yet; implementation starts in Phase 1 after plan review.

## Planned stack (100% free tiers)

| Layer | Choice |
| --- | --- |
| MCP server | Python 3.11+, FastMCP 4 (Streamable HTTP at `/mcp`) |
| Auth | FastMCP `GitHubProvider` OAuth proxy (CIMD + DCR), GitHub OAuth App |
| Data + OAuth state | Neon Free Postgres |
| Hosting | Render Free Web Service (HTTPS on port 443) |
| CI | GitHub Actions (public repository) |

## Read the plan first

- [Research and phased delivery plan](docs/PLAN.md) — architecture, OAuth flow, free-tier limits, data isolation, phases, test plan, and review gates.
- [Project structure](docs/PROJECT_STRUCTURE.md) — production folder layout, layer boundaries, and conventions.
- [ADR 0001: Free stack](docs/adr/0001-free-stack.md) — why FastMCP + Render + Neon + GitHub OAuth.
- [Deployment checklist](deploy/README.md) — personal-account setup steps for Phase 1.

## Repository workflow

- `main` — releasable state only; updated from `dev` after validation.
- `dev` — integration branch.
- `feature/<phase-name>` — one branch per phase, cut from `dev`.

Every change flows `feature/*` → `dev` → `main`. No direct commits to `main`. See the plan for the test and review gates.

## Personal account

This repository is owned and maintained under the personal GitHub account `shivampandey777`. Git commits use the personal noreply identity; the remote uses the `github-personal` SSH alias.

## License

No license has been selected yet.
