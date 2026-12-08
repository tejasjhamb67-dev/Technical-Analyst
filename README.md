# Technical-Analysis

A live technical-analysis workspace and MCP server for **NSE, BSE and US stocks**.

For any symbol you type (`reliance`, `500325`, `AAPL`, `^NSEI`) it:

- **Charts it:** TradingView-style charts (Lightweight Charts v5) that you can pan, zoom, switch timeframe on and draw on.
- **Analyses it:** trend, support/resistance, chart and candle patterns, indicators, Fibonacci, volume, relative strength, market regime, India data and seasonality.
- **Scores it:** a composite score from −100 to +100 with a verdict and a confidence level, and a click-through explanation for every number.
- **Plans the trade:**
  - entries in three stages, with a stop and position size;
  - profit-booking targets and a trailing exit;
  - time and thesis stops;
  - bull/base/bear scenarios with trigger levels.
- **Tests it:** backtests the setup net of Indian costs, with walk-forward validation.
- **Updates it live:** as ticks and candles arrive (Upstox real-time, or 15-second delayed polling).
- **Exports it:** reports in Word or HTML, and every function is exposed to Claude through an MCP server.

> **Analysis only.** The app never places, modifies or cancels orders. Nothing here is investment advice.

![Markets home](docs/screenshots/web_markets_home.png)

![Stock page](docs/screenshots/web_stock_overview.png)

## Quick start (local, under 10 steps)

You need Python 3.11+, Node 22 and `make`; `uv` is optional but faster.

1. `git clone https://github.com/tejasjhamb67-dev/Technical-Analyst && cd Technical-Analyst`
2. `cp .env.example .env`. Every key is optional; without keys the app uses yfinance (delayed).
3. `make setup` installs the backend (`.venv`) and frontend (`frontend/node_modules`).
4. `make dev` starts the API on http://localhost:8000 and the UI on http://localhost:5173.
5. Open http://localhost:5173 and type a symbol.
6. Optional, for live NSE/BSE: fill in the Upstox keys (see the API key guide below), restart, and open http://localhost:8000/auth/upstox once a day to log in.

## GitHub Codespaces (fully online)

1. On GitHub: **Code → Codespaces → Create codespace on main**. The devcontainer installs Python 3.12 and Node 22, then runs `make setup`.
2. In the terminal: `cp .env.example .env`, then add your keys, or set them as Codespaces secrets with the same names.
3. For Upstox, set `UPSTOX_REDIRECT_URI` to your Codespace's **port 8000** URL plus `/auth/upstox/callback` (for example `https://<name>-8000.app.github.dev/auth/upstox/callback`). Register exactly that URL in your Upstox developer app.
4. Set `UI_BASE_URL` to the forwarded **5173** URL so the MCP `open_chart` tool returns a working link.
5. Run `make dev` and open the forwarded port **5173**. The Vite dev server proxies `/api`, `/auth` and `/ws` to port 8000, so only the UI port needs to be public.

## API key guide

| Variable | What it enables | How to get it |
|---|---|---|
| `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI` | **Free real-time NSE/BSE:** tick-by-tick Market Data Feed V3, intraday and historical candles. The token lasts one day; log in at `/auth/upstox`. | https://account.upstox.com/developer/apps → New app. The redirect URL must match `UPSTOX_REDIRECT_URI` exactly. |
| `KITE_API_KEY`, `KITE_API_SECRET` | Zerodha Kite Connect history and quotes. Needs the **paid** Connect plan; the free Personal plan has no market data. Log in at `/auth/kite/login`. | https://developers.kite.trade. Set the redirect URL to `http://127.0.0.1:8000/auth/kite/callback`. |
| `ALPHAVANTAGE_API_KEY` | Fallback daily history when Yahoo fails, plus news sentiment (Context tab). The free tier allows **25 requests/day**; the app enforces this budget. | https://www.alphavantage.co/support/#api-key |
| `TWELVEDATA_API_KEY` | US/FX real-time fallback. Free: 800 credits/day and 8/minute. Does not cover NSE. | https://twelvedata.com |
| `DEFAULT_CAPITAL_INR`, `DEFAULT_RISK_PCT` | Plan defaults (₹10,00,000 and 1%). These can also be edited in the Plan tab. | — |
| `UI_BASE_URL`, `REPORTS_DIR` | The chart link base used by MCP `open_chart`, and the folder reports are saved to. | — |

Keys live only in `.env` (git-ignored) or Codespaces secrets, and are never logged. Without a live feed the UI shows **Delayed** and an amber banner.

## Using it

- **Top bar:** search with autocomplete, interval (1m … 1mo), chart type (candles, bars, line, Heikin-Ashi), log/linear, adjusted/as-traded, 1/2/4 chart layout, report download, dark mode.
- **Left panel:** overlay toggles, indicator panes (add/remove/reorder), editable indicator parameters, and the watchlist with sparklines and score badges.
- **Chart:** drawing tools (trendline, horizontal ray, Fibonacci, zone, measured move); click to place, select, drag to move, Delete to remove. Click any zone, line or pattern to see why it was detected.
- **Right panel:** Verdict · Levels · Patterns & Signals · Plan (edit capital/risk/horizon, mark tranches taken) · Scenarios · Backtest · Context.

## Use it on the web (no install)

- **Markets home: https://technical-analyst.vercel.app** lists all 752 Nifty Total Market stocks in 25 sectors. Open a sector to see last price, change and volume (Yahoo, delayed), then click a stock.
- **Search:** press **Ctrl K** (⌘K on Mac) or `/` and type a symbol or company name. Any Yahoo ticker works too (e.g. `AAPL`, `500325`).
- **Stock page: `/?s=RELIANCE`** shows the chart with levels, verdict and score scale, plan, score breakdown, level ladder, scenarios, patterns and signals, and context. Every number shows its source and IST timestamp, and the page refreshes every 30 s.
- The text summary is at `/?api=brief&symbol=TCS`. Run it locally with `make web`; `make e2e-web` takes screenshots on recorded data.
- In claude.ai: upload `dist/technicalanalysis-skill.zip` (`make skill-zip`) under **Settings → Capabilities → Skills**, then write `/technicalanalysis reliance` in any chat. In Claude Code the same skill ships in `.claude/skills/technicalanalysis/`.

## Use it in the Claude app: `/technicals` and the live dashboard

1. Run `make setup && make claude-desktop`. This registers the `technical-analysis` server in the Claude desktop app; your existing config is backed up first.
2. Restart the Claude desktop app.
3. Run `make skill-zip`, then upload `dist/technicals-skill.zip` in Claude under **Settings → Capabilities → Skills**.
4. In any chat, type `/technicals reliance` (or `/technicals tcs positional 10L 1%`, or add `backtest` or `report`). You get the verdict, score breakdown, levels, patterns, plan, scenarios and context.
5. Open **[Live Technicals](https://claude.ai/artifact/T92h6GU9mHaPcnLTYR8Gac)** in the desktop app and type a stock. The chart, score, levels and plan refresh every 30 s from the server on your computer.

The live page and the skill need the Claude **desktop** app, because the analysis server runs on your machine. In a plain browser tab the page shows setup steps instead. Using it from claude.ai on the web or phone would need the server hosted publicly as a connector.

In Claude Code, the same `/technicals` command ships in `.claude/commands/` and works in this repo without the steps above.

## Use it from Claude (MCP)

The repo's `.mcp.json` registers the server, so Claude Code opened in this folder picks it up automatically. You can also register it by hand:

```bash
claude mcp add technical-analysis -- .venv/bin/python -m mcp_server.server
```

Optional external MCP servers:

```bash
claude mcp add --transport http zerodha-kite https://mcp.kite.trade/mcp
```

```bash
claude mcp add --transport http alphavantage "https://mcp.alphavantage.co/mcp?apikey=YOUR_KEY"
```

```bash
claude mcp add yfinance -- uvx yfinance-mcp
```

Then ask, for example: *"analyze RELIANCE.NS for a positional trade with ₹10L capital"*.

The server has nine tools: `resolve_symbol`, `get_quote`, `get_history`, `analyze_stock`, `get_levels`, `get_patterns`, `backtest_setup`, `open_chart` and `export_report`.

## Commands

| Command | What it does |
|---|---|
| `make setup` | Install backend and frontend dependencies |
| `make dev` | API on :8000 and UI on :5173 |
| `make test` | Offline test suite: pytest on recorded fixtures, plus Vitest |
| `make test-live` | Tests that hit real data providers (never Alpha Vantage) |
| `make lint` | ruff and eslint |
| `make e2e` | Playwright smoke test and screenshots on recorded data |
| `make web` | Hosted web app locally on :8766 |
| `make e2e-web` | Web app smoke test and screenshots (offline) |
| `make universe` | Rebuild the sector universe from NSE's constituent CSV |
| `make mcp` | Run the MCP server on stdio |
| `make fixtures` | Re-record the offline fixtures (needs network) |

## Project layout

```
backend/      FastAPI app (main.py), data layer (data/: providers, router, resolver, calendar, NSE archives),
              live streaming (live/), workspace service, SQLite store, report export
engine/       pure analysis: indicators, structure, levels, trendlines, fibonacci, candles, divergence, patterns,
              relative strength, regime, india, seasonality, score, plan, backtest, analysis orchestrator
mcp_server/   MCP server (FastMCP, stdio)
frontend/     React 18 + Vite + TypeScript + Tailwind + Lightweight Charts v5
config/       scoring.yaml (score weights), costs.yaml (Indian cost model), app.yaml
tests/        pytest suite, recorded fixtures (tests/fixtures), e2e harness (tests/e2e)
docs/         SPEC.md, METHODOLOGY.md, screenshots/
```

## Data sources

| Source | Used for |
|---|---|
| Upstox V3 | Live NSE/BSE |
| Kite | Optional |
| yfinance | Default history, US stocks, indices |
| NSE archives | Delivery %, F&O OI and PCR, price bands (`nsearchives.nseindia.com`) |
| NSE `fiidiiTradeReact` | FII/DII flows (accumulated daily) |
| Alpha Vantage | Fallback history and news |
| Twelve Data | US/FX fallback |

The router picks the best available source per request and records it. Every number in the UI shows its source and as-of time.

The methodology, with formulas, is in [`docs/METHODOLOGY.md`](docs/METHODOLOGY.md). Every design choice is logged in [`DECISIONS.md`](DECISIONS.md).

## Licences

Charts are rendered with TradingView Lightweight Charts™ (Apache-2.0); the TradingView attribution logo stays enabled as its licence requires.
