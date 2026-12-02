# DECISIONS.md

Format: decision — alternatives — reason.

## Milestone 1
- **One root `pyproject.toml` that ships the packages `engine`, `backend` and `mcp_server`.** Alternative: a separate `backend/pyproject.toml`. Reason: the MCP server and backend share the engine, a single editable install keeps imports simple, and `session_start.sh` already handles a root pyproject.
- **The repository is named `Technical-Analyst`, not `Technical-Analysis`.** The repo already existed under that name. Nothing in the code depends on it.
- **The starter kit was committed to `main` as the base commit.** The repo was empty, and the build PRs need a `main` to target. All build work happens on session branches.
- **Frontend toolchain:** Vite 6, React 18, TypeScript 5, Tailwind 3, Vitest 3, ESLint 9 flat config. Alternative: Tailwind 4. Reason: Tailwind 3 has stable PostCSS integration. ESLint is pinned to 9 because `@eslint/js@10` requires ESLint 10, which conflicts with the react-hooks plugin peer range.
- **Lightweight Charts 5.x** with the attribution logo left on, as the licence requires.
- **Dev servers:** `make dev` runs uvicorn on :8000 and Vite on :5173. Vite proxies `/api`, `/auth` and `/ws`, so the UI calls the API same-origin. This also works in Codespaces with one forwarded UI port.
- **Indian cost rates** in `config/costs.yaml`: STT 0.1% each side (delivery), NSE transaction charge 0.00297%, BSE 0.00375%, SEBI fee ₹10/crore, stamp duty 0.015% on buy, GST 18%. These are the schedule effective 1 Oct 2024, taken from published NSE circulars and broker calculators as known at build time. The NSE/broker calculator pages could not be fetched from the sandbox to re-verify, so check them again before relying on absolute cost figures.
