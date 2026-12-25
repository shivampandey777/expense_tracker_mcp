.PHONY: install db-up db-down db-logs migrate run smoke test lint format typecheck check build lock test-db

SMOKE_URL ?= http://127.0.0.1:8000

## Setup
install:
	uv sync

## Local Postgres (Docker) — matches production engine
db-up:
	docker compose up -d db

db-down:
	docker compose down

db-logs:
	docker compose logs -f db

test-db:
	docker compose exec -T db createdb -U expense expense_tracker_test || true

## Database and app
migrate:
	uv run alembic upgrade head

run:
	uv run python -m expense_tracker_mcp

smoke:
	uv run python scripts/local_smoke.py --base-url $(SMOKE_URL)

## Quality gates
lint:
	uv run ruff check .
	uv run ruff format --check .

format:
	uv run ruff format .
	uv run ruff check --fix .

typecheck:
	uv run mypy src

test:
	uv run pytest

check: lint typecheck
	uv lock --check
	uv build

build:
	uv build

lock:
	uv lock
