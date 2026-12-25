## Summary

<!-- What changed and why? Link the phase in docs/PLAN.md. -->

## Phase / branch

- Phase:
- Source branch:
- Target branch: `dev` / `main`

## Test evidence

<!-- Paste commands and results. Do not write "tested locally" without evidence. -->

- [ ] Static checks (lockfile, build, lint, types)
- [ ] Unit tests
- [ ] Integration tests (Postgres)
- [ ] Auth / MCP protocol tests
- [ ] Manual Claude E2E (desktop and mobile) — attach result
- [ ] Cross-user isolation tests

## Security and free-tier review

- [ ] Identity comes only from the validated token `sub`; no `user_id` tool argument.
- [ ] No secrets, tokens, or work-account identifiers in the diff.
- [ ] No paid service, add-on, or credit card added.
- [ ] Free-tier limits re-checked if usage changed.

## Review checklist

- [ ] Scope matches the plan; no unrelated changes.
- [ ] Tests cover the new behavior and failure paths.
- [ ] Docs and `.env.example` updated if configuration changed.
- [ ] Rollback path is clear.

## Risks / rollback

<!-- What could break, and how do we revert? -->
