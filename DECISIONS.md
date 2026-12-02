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

## Milestone 2
- **Fixtures are recorded as parquet DataFrames** (`scripts/record_fixtures.py` writes `tests/fixtures/yf/`), not vcrpy cassettes. Alternative: vcrpy / pytest-recording. Reason: yfinance ≥0.2.4x uses `curl_cffi`, which vcrpy cannot intercept. The provider takes an injectable `fetch` function, so tests replay the real recorded frames through the same normalisation code (`tests/replay.py`).
- **Data-layer package is `backend/data/`** (models, cache, calendar, resolver, resample, router, providers). The MCP server imports it from there. `engine/` stays pure computation over DataFrames.
- **Weekly and monthly bars are resampled from daily bars** in exchange-local time and labelled with the first trading day of the period. Yahoo's NSE weekly bars are Monday-anchored and miss Saturday special sessions.
- **Intraday intervals fall back to resampling** from the next finer interval when the native fetch fails (5m→15m/30m/1h), anchored to the session open (09:15 IST).
- **"As traded" prices from Yahoo are split-adjusted but not dividend-adjusted.** Yahoo does not serve fully unadjusted OHLC. Upstox candles (milestone 9) are truly as-traded. The UI note says this.
- **Symbol resolver** uses a seed list (`engine/data/instruments.json`: Nifty 50 with BSE codes, sectors and sector indices, plus key indices and US large caps) first, then live Yahoo search. This makes "500325", "reliance" and "AAPL" resolve offline and fast.
- **Sector benchmarks:** Nifty sectoral indices on Yahoo (`^CNXIT`, `^NSEBANK`, `^CNXENERGY`, …). US stocks use SPDR sector ETFs (XLK, …), with ^GSPC as the benchmark.
- **Market calendar:** `pandas_market_calendars` XNSE for NSE/BSE and NYSE for US. FX and commodities use a simple 24x5 calendar.
