SHELL := /bin/bash
VENV ?= .venv
PY := $(VENV)/bin/python
UV := $(shell command -v uv 2>/dev/null)
PKG := -e ".[dev,full]"  # in a variable: a literal comma would split $(if ...) arguments

.PHONY: setup setup-py setup-ui dev api ui test test-live lint fmt clean e2e e2e-web web universe mcp fixtures claude-desktop skill-zip

setup: setup-py setup-ui

setup-py:
	@if [ ! -d $(VENV) ]; then $(if $(UV),uv venv $(VENV),python3 -m venv $(VENV)); fi
	$(if $(UV),uv pip install --python $(PY) $(PKG),$(PY) -m pip install $(PKG))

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

e2e:  ## Playwright smoke test + screenshots on recorded data (no network)
	cd frontend && npm run build
	@$(PY) -m tests.e2e.fixture_server 8765 & echo $$! > .cache/e2e.pid; sleep 6; \
	node tests/e2e/smoke.mjs http://127.0.0.1:8765 docs/screenshots RELIANCE.NS INFY.NS A2ZINFRA.NS ^NSEI AAPL; rc=$$?; \
	kill `cat .cache/e2e.pid`; exit $$rc

web:  ## Hosted web app locally on :8766 (Markets home + stock pages, live data)
	$(PY) -m uvicorn api.index:app --port 8766 --reload

e2e-web:  ## Playwright smoke test + screenshots of the hosted web app on recorded data (no network)
	@mkdir -p .cache; $(PY) -m uvicorn api.index:app --port 8766 > .cache/web.log 2>&1 & echo $$! > .cache/web.pid; sleep 4; \
	node tests/e2e/web_smoke.mjs http://127.0.0.1:8766 docs/screenshots; rc=$$?; kill `cat .cache/web.pid`; exit $$rc

universe:  ## Rebuild web/universe.json from NSE's Nifty Total Market constituent CSV (network)
	$(PY) scripts/build_universe.py

mcp:  ## run the MCP server on stdio (normally started by Claude via .mcp.json)
	$(PY) -m mcp_server.server

claude-desktop:  ## register the MCP server in the Claude desktop app (then restart the app)
	$(PY) scripts/install_claude_desktop.py

skill-zip:  ## package the /technicalanalysis and /technicals skills for upload in Claude (Settings → Capabilities → Skills)
	mkdir -p dist && cd claude-skill && for s in technicalanalysis technicals; do rm -f ../dist/$$s-skill.zip && zip -qr ../dist/$$s-skill.zip $$s && echo "dist/$$s-skill.zip"; done

fixtures:  ## re-record offline test fixtures (network; never calls Alpha Vantage)
	$(PY) scripts/record_fixtures.py
	$(PY) scripts/record_nse_fixtures.py

clean:
	rm -rf .cache data/cache reports .pytest_cache .ruff_cache
