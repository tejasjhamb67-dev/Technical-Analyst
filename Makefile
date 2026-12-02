SHELL := /bin/bash
VENV ?= .venv
PY := $(VENV)/bin/python
UV := $(shell command -v uv 2>/dev/null)

.PHONY: setup setup-py setup-ui dev api ui test test-live lint fmt clean

setup: setup-py setup-ui

setup-py:
	@if [ ! -d $(VENV) ]; then $(if $(UV),uv venv $(VENV),python3 -m venv $(VENV)); fi
	$(if $(UV),uv pip install --python $(PY) -e ".[dev]",$(PY) -m pip install -e ".[dev]")

setup-ui:
	cd frontend && npm install --no-audit --no-fund

dev:
	@echo "API on http://localhost:8000  UI on http://localhost:5173"
	@trap 'kill 0' EXIT; \
	$(PY) -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload & \
	(cd frontend && npm run dev -- --host 0.0.0.0 --port 5173) & \
	wait

api:
	$(PY) -m uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload

ui:
	cd frontend && npm run dev -- --host 0.0.0.0 --port 5173

test:
	$(PY) -m pytest -m "not live"
	cd frontend && npm test --silent

test-live:
	$(PY) -m pytest -m live --live

lint:
	$(PY) -m ruff check .
	cd frontend && npm run lint

fmt:
	$(PY) -m ruff check --fix .
	$(PY) -m ruff format .

clean:
	rm -rf .cache data/cache reports .pytest_cache .ruff_cache
