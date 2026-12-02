# AUDIT.md: Live Technicals web app (before the redesign)

Audited 2 Dec 2026 against `main` at the PR #16 merge. Scope: the hosted app at technical-analyst.vercel.app. The local React workspace (`frontend/`) is a separate product and is not changed here.

## Structure
- **Serving:** `api/index.py` is a FastAPI app that Vercel runs as one Python function. `vercel.json` rewrites every path to it and only the query string survives, so the API is called as `/?api=NAME`.
- **Page:** a single file, `web/index.html` (223 lines: inline CSS and vanilla JS). It loads Lightweight Charts v5 from unpkg. There is no build step and no router.
- **Routing:** `?s=SYMBOL` picks the stock. With no `s`, the page falls back to the last symbol in localStorage, or RELIANCE. There is no home page and no navigation.
- **Refresh:** the page polls `/?api=snapshot&symbol=…&interval=5m&bars=180` every 30 s while the tab is visible.

## Components (old page)
| Area | What it showed | Data |
|---|---|---|
| Ticker strip (cobalt band) | Free-text input, "Analyse" button, recent-ticker chips | localStorage |
| Headline | Name, price, change, live/delayed dot, status line | `quote`, `market` |
| Chart | Candles and volume with R1–R2, S1–S2 and plan lines; 1m–1wk buttons | `candles`, `analysis.levels`, `analysis.plan` |
| Verdict | Score, verdict, confidence, scale bar, top evidence | `analysis.score` |
| Plan | Entries, stop, exits and sizing, or the no-trade reasons | `analysis.plan` |
| Score breakdown | Component, weight, sub-score, points | `analysis.score.components` |
| Scenarios | Bull/base/bear trigger → targets | `analysis.plan.scenarios` |
| Levels | R/S zones, distance, tools | `analysis.levels` |
| Patterns & signals | Chart patterns; last 3 candles | `analysis.patterns`, `candle_signals` |
| Context | Regime, RS, delivery, F&O, next results, raw source string | `regime`, `relative_strength`, `india`, `sources` |

## Data sources
- **Prices:** Yahoo Finance through yfinance (delayed about 15 min, adjusted history), with an in-memory cache on Vercel.
- **NSE archives:** bhavcopy (delivery %), F&O bhavcopy (OI, PCR), security list (price bands), and `fiidiiTradeReact` (FII/DII, accumulated daily).
- **Exchange calendar:** pandas-market-calendars `XNSE` and `NYSE` (open/closed).
- **Engine:** `engine/` produces the analysis. `backend/services/snapshot.py` compacts it to the JSON the page uses.

## Gaps found
1. No market overview. The only way in is typing an exact ticker; there is no sector browsing.
2. The ticker input and chips sit in a heavy coloured band on top of every page.
3. No company-name search; a typo returns a 404 notice.
4. Timestamps were partial. The quote showed browser-local time, not IST, and most cards had no source or as-of line.
5. No Indian number formatting for large values (volume, rupee risk). Some numbers were left-aligned, and tabular figures were not enforced everywhere.
6. Not every snapshot field was shown: weekly/daily structure, sector RS, FII/DII, VIX, USD/INR, Brent, price band, divergences, scenario trigger levels and Bulkowski stats were all dropped.
7. Dark mode followed the OS by default, so the colour language was inconsistent.
8. Mobile: chart buttons and chips wrapped awkwardly, and the tables had no scroll container.

## Calculation issues noticed (listed, not fixed: the engine is out of scope)
1. **Signal dates are one day early.** `snapshot.compact` builds candle-signal and divergence dates with `pd.Timestamp(time, unit="s").date()` in UTC. NSE daily bars are stamped 18:30 UTC on the previous day (IST midnight), so every date shifts back one day. On RELIANCE, "dark cloud cover 2026-09-06" and "bearish engulfing 2026-11-22" fall on Sundays. The fix is to convert to Asia/Kolkata (exchange time zone) before `.date()`.
2. **Bull scenario target below its trigger.** On RELIANCE (2 Dec), the bull trigger is "daily close above 1361.77", but its first target is 1355.23, below the trigger. That target is the R1 midpoint, which the trigger already clears. The base scenario also reuses 1361.77 as its `trigger_level`.
3. **Pattern status vs price.** The "rounding bottom" is reported as `forming`, with breakout 1321.90, while price (1349.10) is already above the breakout level. Either the status should read `breakout` (confirmed) or the breakout level is stale.
4. **FII/DII windows are empty.** `flows.days = 1`, because the hosted function cannot accumulate the daily NSE file across invocations (no persistent store on Vercel). The 5d and 20d nets stay null on the hosted app. This is a data gap, not a formula bug.
