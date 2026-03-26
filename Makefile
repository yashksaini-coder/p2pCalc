.DEFAULT_GOAL := help

.PHONY: help lint fmt fmt-check typecheck test run clean ci up up-demo down

help:
	@echo "Available commands:"
	@echo ""
	@echo "  Development"
	@echo "  make lint        Run ruff linter."
	@echo "  make fmt         Auto-format with ruff."
	@echo "  make fmt-check   Check formatting (CI)."
	@echo "  make typecheck   Type-check with mypy."
	@echo "  make test        Run pytest."
	@echo "  make run         Start a peer (requires EtherCalc running)."
	@echo "  make ci          Run all checks (lint + fmt-check + typecheck + test)."
	@echo "  make clean       Remove caches and data dirs."
	@echo ""
	@echo "  Docker"
	@echo "  make up          Start single peer (EtherCalc + adapter)."
	@echo "  make up-demo     Start 3-peer demo."
	@echo "  make down        Stop all containers."

# ---------- Development ----------

lint:
	uv run ruff check src/ tests/

fmt:
	uv run ruff format src/ tests/

fmt-check:
	uv run ruff format --check src/ tests/

typecheck:
	uv run mypy src/p2pcalc/ --ignore-missing-imports

test:
	uv run pytest tests/ -x -q

run:
	uv run p2pcalc

ci: lint fmt-check typecheck test

clean:
	rm -rf .pytest_cache .ruff_cache .mypy_cache __pycache__ tests/__pycache__ src/p2pcalc/__pycache__ p2pcalc_data/ data_peer*

# ---------- Docker ----------

up:
	docker compose up --build -d
	@echo ""
	@echo "  Single peer running:"
	@echo "    Spreadsheet: http://localhost:8001/demo-sheet"
	@echo "    Dashboard  : http://localhost:8001/_p2pcalc/dashboard"
	@echo ""

up-demo:
	docker compose --profile demo up --build -d
	@echo ""
	@echo "  3-peer demo running:"
	@echo "    Peer 1: http://localhost:8001/demo-sheet"
	@echo "    Peer 2: http://localhost:8011/demo-sheet"
	@echo "    Peer 3: http://localhost:8021/demo-sheet"
	@echo "    Dashboard: http://localhost:8001/_p2pcalc/dashboard"
	@echo ""

down:
	docker compose --profile demo down -v
