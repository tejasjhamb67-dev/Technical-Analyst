"""Analysis orchestrator: runs every engine module on daily + weekly data and assembles one `Analysis` with the
composite score, the investment plan and all chart overlays. Pure: callers (API, MCP, tests) supply the data."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict

from . import candles as cnd
from . import divergence as dvg
from . import fibonacci as fibm
from . import india as indm
from . import indicators as ind
from . import levels as lvl
from . import patterns as pat
from . import regime as reg
from . import relative_strength as rsm
from . import seasonality as sea
from . import structure as st
from . import trendlines as tl
from .overlay import Overlay
from .score import ScoreInputs, ScoreResult, compute_score


@dataclass
class AnalysisInputs:
    symbol: str
    name: str
    exchange: str
    currency: str
    timezone: str
    daily: pd.DataFrame  # adjusted daily OHLCV, UTC index
    source: str = "yfinance"
    as_of: datetime | None = None
    delayed: bool = True
    weekly: pd.DataFrame | None = None  # resampled from daily when None
    benchmark_name: str | None = None
    benchmark: pd.DataFrame | None = None
    sector_name: str | None = None
    sector: pd.DataFrame | None = None
    vix: pd.DataFrame | None = None
    universe: dict[str, pd.DataFrame] | None = None
    flows: pd.DataFrame | None = None
    usdinr: pd.DataFrame | None = None
    brent: pd.DataFrame | None = None
    delivery: pd.DataFrame | None = None
    fo: pd.DataFrame | None = None
    bands: pd.DataFrame | None = None
    fno: bool = False
    earnings_dates: list[pd.Timestamp] = field(default_factory=list)
    params: ind.IndicatorParams | None = None
    sources: dict[str, str] = field(default_factory=dict)  # component -> "source @ timestamp"


class Analysis(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: str
    name: str
    exchange: str
    currency: str
    timezone: str
    price: float
    prev_close: float | None
    as_of: str
    bar_time: str
    source: str
    delayed: bool
    atr: float
    indicators: dict[str, float | None]
    structure_daily: st.StructureResult
    structure_weekly: st.StructureResult | None
    levels: lvl.LevelsResult
    trendlines: tl.TrendlineResult
    fibonacci: fibm.FibResult
    candles: list[cnd.CandleSignal]
    divergences: list[dvg.Divergence]
    patterns: list[pat.Pattern]
    relative_strength: rsm.RSResult | None
    regime: reg.RegimeResult | None
    india: indm.IndiaResult | None
    seasonality: sea.SeasonalityResult | None
    score: ScoreResult
    score_inputs: ScoreInputs
    next_results_date: str | None
    overlays: list[Overlay]
    sources: dict[str, str]
    warnings: list[str]


def weekly_from_daily(daily: pd.DataFrame, tz: str) -> pd.DataFrame:
    from backend.data.resample import (
        resample_ohlcv,  # local import keeps engine importable without backend deps
    )

    return resample_ohlcv(daily, "1wk", tz)


def _last(s: pd.Series) -> float | None:
    v = s.iloc[-1] if len(s) else np.nan
    return None if v != v else float(v)


def _slope(s: pd.Series, n: int = 20) -> float | None:
    x = s.dropna().iloc[-n:]
    if len(x) < 5:
        return None
    k = np.polyfit(np.arange(len(x)), x.to_numpy(float), 1)[0]
    scale = float(np.abs(x).mean()) or 1.0
    return float(k / scale)


def run_analysis(inp: AnalysisInputs) -> Analysis:
    d = inp.daily
    if len(d) < 60:
        raise ValueError(f"need at least 60 daily bars, got {len(d)}")
    warnings: list[str] = []
    w = inp.weekly if inp.weekly is not None else weekly_from_daily(d, inp.timezone)
    ind_df = ind.compute_all(d, inp.params)
    last = ind_df.iloc[-1]
    price = float(d["close"].iloc[-1])
    atr = float(last["atr"])

    sd = st.analyze_structure(d.iloc[-1500:], "1d")
    sw = st.analyze_structure(w.iloc[-400:], "1wk") if len(w) >= 30 else None
    # structure ran on a tail slice: shift indices back to full-frame positions
    off = len(d) - min(len(d), 1500)
    if off:
        for s in sd.swings:
            s.index += off
            s.confirmed_index += off
        sd.fractal_highs = [i + off for i in sd.fractal_highs]
        sd.fractal_lows = [i + off for i in sd.fractal_lows]
        if sd.dominant:
            sd.dominant.start.index += off
            if sd.dominant.end:
                sd.dominant.end.index += off

    fib = fibm.analyze_fibonacci(sd.dominant, sd.swings)
    patt = pat.detect_patterns(d, lookback=150)
    # "active" = still forming, or confirmed with a breakout in the last 60 bars (older breakouts are history)
    recent = [p for p in patt.patterns if p.status == "forming" or (p.breakout_index is not None and p.breakout_index >= len(d) - 60)]
    patt = pat.PatternResult(patterns=recent, overlays=pat.pattern_overlays(recent))
    extra = [lvl.Candidate(price=p.target, tool="pattern_target", label=f"{p.name} target") for p in patt.patterns]
    fib_prices = {f"Fib {x.ratio * 100:.1f}% {x.kind}": x.price for x in fib.levels}
    levels = lvl.analyze_levels(d, w if sw else None, sd, sw, fib_prices, extra, inp.earnings_dates)
    fib = fibm.analyze_fibonacci(sd.dominant, sd.swings, {z.tools[0]: z.mid for z in levels.all_zones if z.tools}, tol=0.5 * atr)
    trl = tl.analyze_trendlines(d, sd.fractal_highs, sd.fractal_lows)
    zones = [(z.low, z.high, f"{z.kind} {z.mid:.2f}") for z in levels.support + levels.resistance]
    candles, candle_ovs = cnd.analyze_candles(d, zones)
    divs = [x for x in dvg.find_divergences(d, sd.fractal_highs, sd.fractal_lows) if x.i2 >= len(d) - 60]

    rs = None
    if inp.benchmark is not None:
        uni = {k: v["close"] for k, v in (inp.universe or {}).items()} or None
        rs = rsm.analyze_relative_strength(inp.symbol, d["close"], inp.benchmark["close"], inp.benchmark_name or "benchmark",
                                           inp.sector["close"] if inp.sector is not None else None, inp.sector_name, uni)
    else:
        warnings.append("benchmark unavailable: relative strength skipped")
    rg = reg.analyze_regime(inp.benchmark_name or "benchmark", inp.benchmark, inp.vix, inp.universe, inp.flows, inp.usdinr,
                            inp.brent) if inp.benchmark is not None else None
    prev_close = float(d["close"].iloc[-2]) if len(d) > 1 else None
    india = None
    if inp.currency == "INR":
        # price bands apply to the exchange's as-traded previous close (NSE bhavcopy), not the adjusted series
        raw_prev = prev_close
        if inp.delivery is not None and "CLOSE_PRICE" in inp.delivery:
            bar_day = pd.Timestamp(d.index[-1]).tz_convert(inp.timezone).date()
            prior = inp.delivery[[pd.Timestamp(t).date() < bar_day for t in inp.delivery.index]]
            if len(prior):
                raw_prev = float(prior["CLOSE_PRICE"].iloc[-1])
        india = indm.analyze_india(inp.symbol, inp.delivery, inp.fo, inp.bands, raw_prev, price, inp.fno)
    season = sea.analyze_seasonality(d["close"], inp.timezone, inp.earnings_dates or None) if len(d) > 300 else None
    next_results = season.results.next_date if season and season.results else None

    # ---------------- score inputs ----------------
    wk_ma = ind.sma(w["close"], 40) if len(w) else pd.Series(dtype=float)
    ma40 = _last(wk_ma)
    ma40_prev = float(wk_ma.iloc[-11]) if len(wk_ma) > 50 and wk_ma.iloc[-11] == wk_ma.iloc[-11] else None
    rsi20 = ind_df["rsi"].iloc[-20:]
    obv_s, px_s = _slope(ind_df["obv"]), _slope(d["close"])
    strongest_sup = max(levels.support, key=lambda z: z.score) if levels.support else None
    strongest_res = max(levels.resistance, key=lambda z: z.score) if levels.resistance else None
    bv = rs.benchmark if rs else None
    si = ScoreInputs(
        weekly_trend=sw.trend if sw else None, weekly_close=_last(w["close"]) if len(w) else None, ma40w=ma40,
        ma40w_slope_pct=(ma40 / ma40_prev - 1) * 100 if ma40 and ma40_prev else None,
        close=price, sma20=_last(ind_df.get("sma20", pd.Series(dtype=float))), sma50=_last(ind_df.get("sma50", pd.Series(dtype=float))),
        sma200=_last(ind_df.get("sma200", pd.Series(dtype=float))), adx=_last(ind_df["adx"]), plus_di=_last(ind_df["plus_di"]),
        minus_di=_last(ind_df["minus_di"]), daily_trend=sd.trend, rsi=_last(ind_df["rsi"]),
        rsi_min_20=float(rsi20.min()) if rsi20.notna().any() else None, rsi_max_20=float(rsi20.max()) if rsi20.notna().any() else None,
        macd=_last(ind_df["macd"]), macd_hist=_last(ind_df["macd_hist"]),
        macd_hist_prev=float(ind_df["macd_hist"].iloc[-4]) if len(ind_df) > 4 else None, roc_12_1=_last(ind_df["roc_12_1"]),
        rs_new_high=bv.rs_new_high if bv else None, rs_new_low=bv.rs_new_low if bv else None,
        rs_pct_of_range=bv.rs_pct_of_52w_range if bv else None, rs_quintile=rs.universe_quintile if rs else None,
        mansfield=bv.mansfield if bv else None, obv_slope=obv_s, price_slope=px_s, cmf=_last(ind_df["cmf"]),
        delivery_trend=india.delivery.trend if india and india.delivery else None,
        bull_patterns=[f"{p.name} ({p.status})" for p in patt.patterns if p.direction == "bullish"],
        bear_patterns=[f"{p.name} ({p.status})" for p in patt.patterns if p.direction == "bearish"],
        support_dist_atr=(price - strongest_sup.high) / atr if strongest_sup else None,
        resistance_dist_atr=(strongest_res.low - price) / atr if strongest_res else None,
        support_score=strongest_sup.score if strongest_sup else None, resistance_score=strongest_res.score if strongest_res else None,
        index_above_200=rg.index_above_200 if rg else None, index_200_slope=rg.sma200_slope if rg else None,
        breadth_200=rg.breadth.pct_above_200 if rg and rg.breadth else None, data_delayed=inp.delayed,
        data_degraded=[u for u in (rg.unavailable if rg else []) if u != "FII/DII flows"],
    )
    score = compute_score(si)

    overlays = sd.overlays + levels.overlays + trl.overlays + fib.overlays + candle_ovs + dvg.divergence_overlays(divs) + patt.overlays
    indicators = {k: _last(ind_df[k]) for k in ind_df.columns}
    as_of = (inp.as_of or datetime.now(UTC)).isoformat()
    srcs = {"prices": f"{inp.source} @ {as_of}", **inp.sources}
    return Analysis(symbol=inp.symbol, name=inp.name, exchange=inp.exchange, currency=inp.currency, timezone=inp.timezone,
                    price=price, prev_close=prev_close, as_of=as_of, bar_time=pd.Timestamp(d.index[-1]).isoformat(),
                    source=inp.source, delayed=inp.delayed, atr=atr, indicators=indicators, structure_daily=sd,
                    structure_weekly=sw, levels=levels, trendlines=trl, fibonacci=fib, candles=candles, divergences=divs,
                    patterns=patt.patterns, relative_strength=rs, regime=rg, india=india, seasonality=season, score=score,
                    score_inputs=si, next_results_date=next_results, overlays=overlays, sources=srcs, warnings=warnings)
