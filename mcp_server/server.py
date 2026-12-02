"""MCP server (SPEC Section 9): exposes the analysis engine to Claude over stdio.

Run: python -m mcp_server.server   (registered in .mcp.json). Analysis only: there are no order tools.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache

import pandas as pd
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from backend.services import snapshot
from backend.services.snapshot import compact
from backend.services.workspace import Workspace

log = logging.getLogger(__name__)
mcp = FastMCP("technical-analysis", instructions=(
    "Technical analysis of NSE, BSE and US stocks: canonical symbol resolution, quotes, OHLCV history, a full rule-based analysis "
    "(trend, levels, patterns, indicators, relative strength, regime, India data) with a −100…+100 composite score, a staggered "
    "investment plan, backtests net of Indian costs, chart links and Word/HTML reports. Every result carries its data source and "
    "timestamp. Analysis only: this server cannot place orders."))

# Read-only tools: lets Claude apps and live pages poll them without a confirm per call.
RO = ToolAnnotations(readOnlyHint=True, openWorldHint=True)

PERIODS = {"1mo": 21, "3mo": 63, "6mo": 126, "1y": 252, "2y": 504, "5y": 1260, "10y": 2520, "max": None}


@lru_cache
def workspace() -> Workspace:
    return Workspace()


def _json(obj) -> dict:
    return json.loads(obj.model_dump_json()) if hasattr(obj, "model_dump_json") else obj


@mcp.tool(annotations=RO)
def resolve_symbol(query: str) -> dict:
    """Resolve free text (e.g. "reliance", "RELIANCE", "500325", "AAPL", "^NSEI") to a canonical instrument with
    exchange, currency, sector, benchmark and sector index."""
    return _json(workspace().resolve(query))


@mcp.tool(annotations=RO)
def get_quote(symbol: str) -> dict:
    """Live or latest quote with its source, timestamp and whether it is delayed."""
    return _json(workspace().quote(symbol))


@mcp.tool(annotations=RO)
def get_history(symbol: str, interval: str = "1d", period: str = "1y") -> dict:
    """OHLCV candles. interval: 1m,5m,15m,30m,1h,1d,1wk,1mo. period: 1mo,3mo,6mo,1y,2y,5y,10y,max (counted in bars of
    the interval)."""
    h = workspace().history(symbol, interval)
    n = PERIODS.get(period, 252)
    df = h.df if n is None else h.df.iloc[-n:]
    rows = [{"time": pd.Timestamp(t).isoformat(), "open": round(r.open, 4), "high": round(r.high, 4), "low": round(r.low, 4),
             "close": round(r.close, 4), "volume": float(r.volume)} for t, r in zip(df.index, df.itertuples(index=False), strict=True)]
    return {"symbol": h.symbol, "interval": interval, "source": h.source, "as_of": h.as_of.isoformat(), "adjusted": h.adjusted,
            "delayed": h.delayed, "bars": len(rows), "candles": rows}


@mcp.tool(annotations=RO)
def analyze_stock(symbol: str, horizon: str | None = None, capital: float | None = None, risk_pct: float | None = None,
                  detail: bool = False) -> dict:
    """Full analysis + composite score + investment plan. horizon: Swing | Positional | Long-term (inferred when omitted);
    capital in account currency (default ₹10,00,000); risk_pct per trade 0.25–2 (default 1). Returns a compact summary;
    detail=true returns everything (large: swing lists, all level clusters, seasonality heatmap)."""
    if risk_pct is not None and not 0.25 <= risk_pct <= 2:
        raise ValueError("risk_pct must be between 0.25 and 2")
    p, a = workspace().plan(symbol, capital, risk_pct, horizon)
    if not detail:
        return compact(a, p)
    d = _json(a)
    d.pop("overlays", None)  # chart geometry is not useful in a conversation
    d["indicators"] = {k: v for k, v in d["indicators"].items() if v is not None}
    d["plan"] = _json(p)
    return d


@mcp.tool(annotations=RO)
def get_levels(symbol: str) -> dict:
    """Top 3 support and resistance zones with their contributing tools, score and distance in % and ATRs."""
    a, _ = workspace().analyze(symbol)
    strip = lambda z: {k: v for k, v in _json(z).items() if k != "members"}  # noqa: E731
    fib = _json(a.fibonacci)
    fib.pop("overlays", None)
    return {"symbol": a.symbol, "price": a.price, "atr": a.atr, "as_of": a.as_of, "source": a.source,
            "support": [strip(z) for z in a.levels.support], "resistance": [strip(z) for z in a.levels.resistance], "fibonacci": fib}


@mcp.tool(annotations=RO)
def get_patterns(symbol: str) -> dict:
    """Active chart patterns (with Bulkowski reliability), candlestick signals at levels and divergences."""
    a, _ = workspace().analyze(symbol)
    return {"symbol": a.symbol, "as_of": a.as_of, "source": a.source, "patterns": [_json(p) for p in a.patterns],
            "candles": [_json(c) for c in a.candles], "divergences": [_json(v) for v in a.divergences]}


@mcp.tool(annotations=RO)
def backtest_setup(symbol: str, years: int = 10) -> dict:
    """Backtest the plan's setup on the stock's history net of Indian costs, with walk-forward validation. Returns the
    metrics and setup statistics (trade list and curves omitted)."""
    out = workspace().backtest(symbol, years=years, walk=True)
    bt = out["backtest"]
    wf = out.get("walk_forward", {})
    return {"symbol": out["symbol"], "source": out["source"], "params": bt["params"], "metrics": bt["metrics"],
            "r_distribution": bt["r_distribution"], "setup_stats": bt["setup_stats"], "elapsed_s": bt["elapsed_s"],
            "walk_forward": {"combos_tested": wf.get("combos_tested"), "is_summary": wf.get("is_summary"), "oos_summary": wf.get("oos_summary"),
                             "oos_trades": wf.get("oos_trades"), "overfit_warning": wf.get("overfit_warning"),
                             "windows": [{"in_sample": w["in_sample"], "out_of_sample": w["out_of_sample"], "best_params": w["best_params"],
                                          "is_expectancy_r": w["is_metrics"]["expectancy_r"], "oos_expectancy_r": w["oos_metrics"]["expectancy_r"]}
                                         for w in wf.get("windows", [])]}}


@mcp.tool(annotations=RO)
def open_chart(symbol: str, interval: str = "1d") -> dict:
    """Local URL of the chart workspace for the symbol (the app must be running: `make dev`)."""
    ws = workspace()
    inst = ws.resolve(symbol)
    base = ws.settings.ui_base_url.rstrip("/")
    return {"symbol": inst.symbol, "url": f"{base}/?symbol={inst.symbol.replace('^', '%5E')}&interval={interval}",
            "note": "requires the app to be running (make dev)"}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
def export_report(symbol: str, format: str = "docx") -> dict:
    """Generate the analysis report (format: docx or html) and return its file path."""
    path = workspace().report(symbol, format)
    return {"symbol": symbol, "format": format, "path": str(path.resolve())}


@mcp.tool(annotations=RO)
def live_snapshot(symbol: str, interval: str = "5m", bars: int = 180, horizon: str | None = None, capital: float | None = None,
                  risk_pct: float | None = None) -> dict:
    """Everything a live dashboard needs in one call, sized for polling every ~30 s: the latest quote, the last `bars`
    candles of `interval` (1m,5m,15m,30m,1h,1d,1wk,1mo), market status, and the compact analysis + plan (the analysis is
    cached for 60 s, so polling is cheap)."""
    return snapshot.live_snapshot(workspace(), symbol, interval, bars, horizon, capital, risk_pct)


def main() -> None:
    mcp.run()  # stdio transport


if __name__ == "__main__":
    main()
