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


KEY_INDICATORS = ("sma20", "sma50", "sma200", "ema20", "rsi", "macd", "macd_signal", "macd_hist", "adx", "plus_di", "minus_di",
                  "stoch_k", "stoch_d", "cci", "willr", "roc", "roc_12_1", "atr", "bb_pctb", "bb_width", "hv20", "cmf", "mfi",
                  "vol_ratio", "supertrend", "supertrend_dir", "psar_trend", "aroon_osc")


def _r(v, d: int = 2):
    return None if v is None or v != v else round(float(v), d)


def compact(a, p) -> dict:
    """The analysis reduced to what a conversation needs (~10 KB): no chart geometry, swing lists or cluster members."""
    sc = a.score
    rs, rg, ind, se = a.relative_strength, a.regime, a.india, a.seasonality

    def zone(z):
        return {"low": _r(z.low), "high": _r(z.high), "score": _r(z.score, 1), "distance_pct": _r(z.distance_pct),
                "distance_atr": _r(z.distance_atr), "tools": z.tools[:5]}

    def vs(v):
        return None if v is None else {"against": v.against, "relative_pct": {k: _r(x, 1) for k, x in v.relative.items()},
                                       "mansfield": _r(v.mansfield), "rs_new_high": v.rs_new_high, "rs_new_low": v.rs_new_low,
                                       "rs_52w_position_pct": _r(v.rs_pct_of_52w_range, 0), "rrg_quadrant": v.rrg_quadrant}

    out = {
        "symbol": a.symbol, "name": a.name, "exchange": a.exchange, "currency": a.currency, "price": _r(a.price),
        "prev_close": _r(a.prev_close), "change_pct": _r((a.price / a.prev_close - 1) * 100) if a.prev_close else None,
        "bar_time": a.bar_time, "as_of": a.as_of, "source": a.source, "delayed": a.delayed, "atr": _r(a.atr),
        "score": {"total": sc.total, "verdict": sc.verdict, "confidence": sc.confidence, "confidence_reasons": sc.confidence_reasons,
                  "top_evidence": sc.top_evidence,
                  "components": [{"name": c.name, "weight": c.weight, "sub_score": c.sub_score, "contribution": c.contribution,
                                  "explain": c.explain, "available": c.available} for c in sc.components]},
        "structure": {"daily": f"{a.structure_daily.trend}: {a.structure_daily.trend_reason}",
                      "weekly": f"{a.structure_weekly.trend}: {a.structure_weekly.trend_reason}" if a.structure_weekly else None},
        "levels": {"resistance": [zone(z) for z in a.levels.resistance], "support": [zone(z) for z in a.levels.support]},
        "fibonacci": {"leg": f"{a.fibonacci.direction} {_r(a.fibonacci.anchor_from)} -> {_r(a.fibonacci.anchor_to)}",
                      "levels": {f"{x.kind[:3]} {x.ratio * 100:.1f}%": _r(x.price) for x in a.fibonacci.levels}},
        "trendlines": [{"kind": t.kind, "touches": t.touches, "status": t.status, "value_now": _r(t.value_now)} for t in a.trendlines.lines],
        "patterns": [{"name": x.name, "direction": x.direction, "status": x.status, "breakout": _r(x.breakout_level), "target": _r(x.target),
                      "invalidation": _r(x.invalidation), "volume_confirmed": x.volume_confirmed,
                      "bulkowski_avg_move_pct": x.reliability.get("avg_move_pct"), "bulkowski_failure_pct": x.reliability.get("failure_rate_pct")}
                     for x in a.patterns],
        "candle_signals": [{"date": str(pd.Timestamp(c.time, unit="s").date()), "name": c.name, "direction": c.direction,
                            "at": c.near_zone, "confirmed": c.confirmed} for c in a.candles[-5:]],
        "divergences": [{"date": str(pd.Timestamp(v.t2, unit="s").date()), "kind": v.kind, "indicator": v.indicator} for v in a.divergences[-5:]],
        "indicators": {k: _r(a.indicators.get(k), 3) for k in KEY_INDICATORS if a.indicators.get(k) is not None},
        "relative_strength": None if rs is None else {"benchmark": vs(rs.benchmark), "sector": vs(rs.sector),
                                                      "universe_quintile": rs.universe_quintile, "universe_size": rs.universe_size},
        "regime": None if rg is None else {"label": rg.label, "reasons": rg.reasons, "vix": _r(rg.vix), "vix_pct_1y": _r(rg.vix_percentile_1y, 0),
                                          "flows": rg.flows.model_dump() if rg.flows else None,
                                          "usdinr": f"{rg.usdinr.direction} ({_r(rg.usdinr.change_20d_pct)}% 20d)" if rg.usdinr else None,
                                          "brent": f"{rg.brent.direction} ({_r(rg.brent.change_20d_pct)}% 20d)" if rg.brent else None,
                                          "unavailable": rg.unavailable},
        "india": None if ind is None else {
            "delivery": ind.delivery.model_dump() if ind.delivery else None,
            "price_band": ind.band.model_dump() if ind.band else None,
            "fno": None if not ind.fno else {k: getattr(ind.fno, k) for k in ("as_of", "quadrant", "oi_change_pct", "future_expiry", "pcr_oi",
                                                                               "pcr_oi_all", "max_call_oi_strike", "max_put_oi_strike", "options_expiry")},
            "unavailable": ind.unavailable},
        "seasonality": None if se is None else {"years": se.years, "current_month": se.current_month.model_dump() if se.current_month else None,
                                                "results_reaction": se.results.model_dump() if se.results else None},
        "next_results_date": a.next_results_date,
        "plan": _json(p),
        "sources": a.sources, "warnings": a.warnings,
    }
    return out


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
    from datetime import UTC, datetime

    ws = workspace()
    inst = ws.resolve(symbol)
    bars = max(20, min(int(bars), 500))
    out: dict = {"symbol": inst.symbol, "name": inst.name, "exchange": inst.exchange, "currency": inst.currency,
                 "timezone": inst.timezone, "market": ws.market_status(inst), "interval": interval,
                 "generated_at": datetime.now(UTC).isoformat(), "errors": {}}
    try:
        out["quote"] = _json(ws.quote(inst.symbol))
    except Exception as e:  # each section degrades on its own
        out["quote"], out["errors"]["quote"] = None, str(e)
    try:
        h = ws.history(inst.symbol, interval)
        df = h.df.iloc[-bars:]
        out["candles"] = [[int(pd.Timestamp(t).timestamp()), round(r.open, 4), round(r.high, 4), round(r.low, 4), round(r.close, 4),
                           float(r.volume)] for t, r in zip(df.index, df.itertuples(index=False), strict=True)]
        out["candles_source"] = {"source": h.source, "as_of": h.as_of.isoformat(), "delayed": h.delayed, "adjusted": h.adjusted}
    except Exception as e:
        out["candles"], out["errors"]["candles"] = [], str(e)
    try:
        p, a = ws.plan(inst.symbol, capital, risk_pct, horizon)
        c = compact(a, p)
        out["analysis"] = {k: c[k] for k in ("price", "prev_close", "change_pct", "bar_time", "as_of", "source", "delayed", "atr", "score",
                                             "structure", "levels", "patterns", "candle_signals", "divergences", "relative_strength",
                                             "regime", "india", "next_results_date", "sources", "warnings")}
        pl = c["plan"]
        out["analysis"]["plan"] = {k: pl.get(k) for k in ("status", "horizon", "bias", "no_trade_reasons", "stop", "reward_risk_t1",
                                                          "time_stop", "thesis_stop", "notes")}
        out["analysis"]["plan"]["entries"] = [{k: e[k] for k in ("name", "weight", "zone_low", "zone_high", "quantity", "condition", "order_type")}
                                              for e in pl.get("entries", [])]
        out["analysis"]["plan"]["exits"] = [{k: x[k] for k in ("name", "weight", "price", "rule")} for x in pl.get("exits", [])]
        out["analysis"]["plan"]["sizing"] = {k: (pl.get("sizing") or {}).get(k) for k in ("shares", "risk_amount", "deployed", "deployed_pct")} \
            if pl.get("sizing") else None
        out["analysis"]["plan"]["scenarios"] = [{k: s[k] for k in ("name", "probability", "sample_size", "trigger", "trigger_level", "targets")}
                                                for s in pl.get("scenarios", [])]
    except Exception as e:
        out["analysis"], out["errors"]["analysis"] = None, str(e)
    return out


def main() -> None:
    mcp.run()  # stdio transport


if __name__ == "__main__":
    main()
