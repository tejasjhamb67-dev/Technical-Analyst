"""Compact analysis summary and the one-call live snapshot shared by the MCP server and the hosted web app."""

from __future__ import annotations

import json

import pandas as pd


def _json(obj) -> dict:
    return json.loads(obj.model_dump_json()) if hasattr(obj, "model_dump_json") else obj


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


def live_snapshot(ws, symbol: str, interval: str = "5m", bars: int = 180, horizon: str | None = None, capital: float | None = None,
                  risk_pct: float | None = None) -> dict:
    """Everything a live dashboard needs in one call, sized for polling every ~30 s: the latest quote, the last `bars`
    candles of `interval` (1m,5m,15m,30m,1h,1d,1wk,1mo), market status, and the compact analysis + plan (the analysis is
    cached for 60 s, so polling is cheap)."""
    from datetime import UTC, datetime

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
