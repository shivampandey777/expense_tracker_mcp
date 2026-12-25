.PHONY: db-up db-down db-logs lock check build

## Local Postgres (Docker) — matches production engine
db-up:
	docker compose up -d db

db-down:
	docker compose down

db-logs:
	docker compose logs -f db

## Packaging checks (Phase 0 baseline; lint/test targets are added in Phase 1)
lock:
	uv lock

check:
	uv lock --check
	uv build

build:
	uv build
