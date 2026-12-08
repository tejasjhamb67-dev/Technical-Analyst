# CLAUDE.md — Technical-Analysis

A technical-analysis workspace for NSE, BSE and US stocks. It has live interactive charts, a rule-based TA engine, a composite score, a staggered investment plan, backtests with Indian costs, a report export and an MCP server.

## Read first, every session
1. `docs/SPEC.md`: the full specification. It is the source of truth.
2. `PLAN.md`: progress so far. Resume at the first unchecked milestone. Create it from SPEC Section 10 if it doesn't exist.
3. `DECISIONS.md`: decisions already taken. Don't reopen them without a logged reason.

## Standing rules
- Work autonomously. Don't ask questions. Choose the recommended option and log it in `DECISIONS.md`.
- Commit often. Push to the session branch after each milestone. Before stopping, update `PLAN.md` (done / next / environment issues), push, and open or update the PR to `main`.
- Tests must not need the live network. Use the recorded fixtures in `tests/fixtures/`. Live tests are marked `@pytest.mark.live`.
- Never call Alpha Vantage from tests or scripts (free tier is 25 requests/day).
- Analysis only: no order placement, ever.
- Never commit secrets. Keep `.env.example` complete.
- Keep `scripts/session_start.sh` idempotent and fast whenever dependencies change.
- Prove the UI with Playwright screenshots (Chrome at `$CHROME_PATH`) committed to `docs/screenshots/`.
- Every number in the UI carries its data source and timestamp.

## Commands (keep this section current as the Makefile grows)
- `make setup`: install backend and frontend dependencies
- `make dev`: API on :8000, UI on :5173
- `make test`: offline test suite
- `make test-live`: tests that hit real data providers
- `make lint`: ruff and eslint
- `make e2e`: Playwright smoke test and screenshots on recorded data (`docs/screenshots/`)
- `make web`: hosted web app on :8766
- `make e2e-web`: web app smoke test and screenshots on recorded data
- `make universe`: rebuild `web/universe.json` (network)
- `make mcp`: run the MCP server on stdio
- `make fixtures`: re-record offline fixtures (network)
- `make claude-desktop`: register the MCP server in the Claude desktop app
- `make skill-zip`: package the `/technicalanalysis` (and `/technicals`) skills for upload to Claude
