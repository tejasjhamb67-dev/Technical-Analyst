"""Composite score and verdict (SPEC Section 5).

Each component is a graded sub-score in −1…+1 built by linear interpolation between the SPEC thresholds,
multiplied by its weight from `config/scoring.yaml` and summed to −100…+100. Every component records its raw
inputs, sub-score, contribution and a one-line explanation, so nothing is a black box. A component whose data is
unavailable scores 0 and marks the score as degraded.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from pydantic import BaseModel

CONFIG = Path(__file__).resolve().parent.parent / "config" / "scoring.yaml"

Verdict = Literal["strong bullish", "bullish", "neutral/range", "bearish", "strong bearish"]
Confidence = Literal["High", "Medium", "Low"]
FAMILIES = ("trend", "momentum", "relative_strength", "volume", "pattern_level", "regime")


@lru_cache
def load_config(path: str | None = None) -> dict:
    return yaml.safe_load(Path(path or CONFIG).read_text())


def lerp(x: float | None, lo: float, hi: float) -> float:
    """Map x linearly from [lo, hi] onto [−1, +1], clipped. None → 0."""
    if x is None or x != x:
        return 0.0
    return float(np.clip(-1 + 2 * (x - lo) / (hi - lo), -1, 1))


class Component(BaseModel):
    key: str
    name: str
    family: str
    weight: float
    sub_score: float
    contribution: float
    inputs: dict
    explain: str
    available: bool = True


class ScoreInputs(BaseModel):
    """Everything the score needs, extracted from the module outputs (see engine/analysis.py)."""

    # primary trend (weekly)
    weekly_trend: str | None = None  # uptrend / downtrend / range
    weekly_close: float | None = None
    ma40w: float | None = None
    ma40w_slope_pct: float | None = None  # % change of the 40-week MA over 10 weeks
    # intermediate (daily)
    close: float | None = None
    sma20: float | None = None
    sma50: float | None = None
    sma200: float | None = None
    adx: float | None = None
    plus_di: float | None = None
    minus_di: float | None = None
    daily_trend: str | None = None
    # momentum
    rsi: float | None = None
    rsi_min_20: float | None = None
    rsi_max_20: float | None = None
    macd: float | None = None
    macd_hist: float | None = None
    macd_hist_prev: float | None = None
    roc_12_1: float | None = None
    # relative strength
    rs_new_high: bool | None = None
    rs_new_low: bool | None = None
    rs_pct_of_range: float | None = None
    rs_quintile: int | None = None
    mansfield: float | None = None
    # volume
    obv_slope: float | None = None  # sign-normalised 20-bar slope of OBV
    price_slope: float | None = None
    cmf: float | None = None
    delivery_trend: str | None = None
    # pattern & level
    bull_patterns: list[str] = []  # names of active bullish patterns with status
    bear_patterns: list[str] = []
    support_dist_atr: float | None = None  # distance from price down to top of strongest nearby support, in ATR
    resistance_dist_atr: float | None = None
    support_score: float | None = None
    resistance_score: float | None = None
    # regime
    index_above_200: bool | None = None
    index_200_slope: str | None = None
    breadth_200: float | None = None
    # confidence modifiers
    event_in_window: bool = False
    data_delayed: bool = True
    data_degraded: list[str] = []


class ScoreResult(BaseModel):
    total: float
    verdict: Verdict
    confidence: Confidence
    confidence_reasons: list[str]
    components: list[Component]
    top_evidence: list[str]
    degraded: bool


def verdict_for(total: float, bands: dict | None = None) -> Verdict:
    b = bands or load_config()["verdict_bands"]
    if total >= b["strong_bullish"]:
        return "strong bullish"
    if total >= b["bullish"]:
        return "bullish"
    if total >= b["neutral"]:
        return "neutral/range"
    if total >= b["bearish"]:
        return "bearish"
    return "strong bearish"


def _primary(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    if i.ma40w is None or i.weekly_close is None:
        return 0.0, {}, "weekly data unavailable", False
    ts = {"uptrend": 1.0, "downtrend": -1.0}.get(i.weekly_trend or "", 0.0)
    pos = lerp((i.weekly_close / i.ma40w - 1) * 100, -10, 10)
    slope = lerp(i.ma40w_slope_pct, -5, 5)
    sub = 0.4 * ts + 0.3 * pos + 0.3 * slope
    inputs = {"weekly_structure": i.weekly_trend, "close": i.weekly_close, "ma40w": i.ma40w, "ma40w_slope_10w_pct": i.ma40w_slope_pct}
    exp = (f"weekly {i.weekly_trend}; close {'above' if i.weekly_close > i.ma40w else 'below'} 40-week MA "
           f"({(i.weekly_close / i.ma40w - 1) * 100:+.1f}%), MA {'rising' if (i.ma40w_slope_pct or 0) > 0 else 'falling'} "
           f"({i.ma40w_slope_pct or 0:+.1f}% over 10 weeks)")
    return sub, inputs, exp, True


def _intermediate(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    if None in (i.close, i.sma20, i.sma50, i.sma200):
        return 0.0, {}, "daily moving averages unavailable", False
    stack = (np.sign(i.close - i.sma20) + np.sign(i.sma20 - i.sma50) + np.sign(i.sma50 - i.sma200)) / 3
    adx_part = 0.0
    if i.adx is not None and i.plus_di is not None and i.minus_di is not None:
        adx_part = float(np.sign(i.plus_di - i.minus_di)) * float(np.clip((i.adx - 15) / 10, 0, 1))
    sub = 0.6 * float(stack) + 0.4 * adx_part
    order = " > ".join(k for k, _ in sorted({"price": i.close, "20": i.sma20, "50": i.sma50, "200": i.sma200}.items(), key=lambda kv: -kv[1]))
    exp = f"MA order {order}; ADX {i.adx:.1f} with +DI {i.plus_di:.1f} / −DI {i.minus_di:.1f}" if i.adx is not None else f"MA order {order}"
    return sub, {"close": i.close, "sma20": i.sma20, "sma50": i.sma50, "sma200": i.sma200, "adx": i.adx,
                 "plus_di": i.plus_di, "minus_di": i.minus_di}, exp, True


def _momentum(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    if i.rsi is None:
        return 0.0, {}, "momentum data unavailable", False
    # RSI regime: holding 40–80 is bullish, 20–60 bearish; graded on the 20-bar RSI range
    lo, hi = i.rsi_min_20 or i.rsi, i.rsi_max_20 or i.rsi
    if lo >= 40:
        rsi_s = min(1.0, 0.5 + (i.rsi - 50) / 30) if i.rsi <= 80 else 0.5
    elif hi <= 60:
        rsi_s = max(-1.0, -0.5 + (i.rsi - 50) / 30) if i.rsi >= 20 else -0.5
    else:
        rsi_s = lerp(i.rsi, 30, 70) * 0.5
    macd_s = 0.0
    if i.macd is not None and i.macd_hist is not None and i.macd_hist_prev is not None:
        macd_s = 0.5 * float(np.sign(i.macd)) + 0.5 * float(np.sign(i.macd_hist - i.macd_hist_prev))
    roc_s = lerp(i.roc_12_1, -20, 20)
    parts = [rsi_s, macd_s] + ([roc_s] if i.roc_12_1 is not None else [])
    sub = float(np.mean(parts))
    exp = f"RSI {i.rsi:.1f} (20-bar range {lo:.0f}–{hi:.0f})"
    if i.macd is not None:
        exp += f"; MACD {i.macd:+.2f}, histogram {'rising' if (i.macd_hist or 0) > (i.macd_hist_prev or 0) else 'falling'}"
    if i.roc_12_1 is not None:
        exp += f"; 12-1 month ROC {i.roc_12_1:+.1f}%"
    return sub, {"rsi": i.rsi, "rsi_range_20": [lo, hi], "macd": i.macd, "macd_hist": i.macd_hist,
                 "macd_hist_prev": i.macd_hist_prev, "roc_12_1": i.roc_12_1}, exp, True


def _rs(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    parts = []
    if i.rs_new_high:
        parts.append(1.0)
    elif i.rs_new_low:
        parts.append(-1.0)
    elif i.rs_pct_of_range is not None:
        parts.append(lerp(i.rs_pct_of_range, 0, 100))
    if i.rs_quintile is not None:
        parts.append((i.rs_quintile - 3) / 2)
    if i.mansfield is not None:
        parts.append(lerp(i.mansfield, -10, 10))
    if not parts:
        return 0.0, {}, "relative-strength data unavailable", False
    exp = ("RS line at a 52-week high" if i.rs_new_high else "RS line at a 52-week low" if i.rs_new_low else
           f"RS line at {i.rs_pct_of_range:.0f}% of its 52-week range" if i.rs_pct_of_range is not None else "RS line")
    if i.rs_quintile is not None:
        exp += f"; quintile {i.rs_quintile}/5 in the universe"
    if i.mansfield is not None:
        exp += f"; Mansfield {i.mansfield:+.1f}"
    return float(np.mean(parts)), {"rs_new_high": i.rs_new_high, "rs_new_low": i.rs_new_low, "rs_pct_of_range": i.rs_pct_of_range,
                                   "quintile": i.rs_quintile, "mansfield": i.mansfield}, exp, True


def _volume(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    parts, notes = [], []
    if i.obv_slope is not None and i.price_slope is not None:
        if i.obv_slope > 0:
            parts.append(1.0 if i.price_slope >= 0 else 0.5)
            notes.append("OBV rising" + (" with price" if i.price_slope >= 0 else " against falling price"))
        else:
            parts.append(-1.0 if i.price_slope >= 0 else -0.5)
            notes.append("OBV falling" + (" (diverging lower)" if i.price_slope >= 0 else " with price"))
    if i.cmf is not None:
        parts.append(lerp(i.cmf, -0.1, 0.1))
        notes.append(f"CMF {i.cmf:+.2f}")
    if i.delivery_trend is not None:
        parts.append({"rising": 1.0, "falling": -0.5}.get(i.delivery_trend, 0.0))
        notes.append(f"delivery % {i.delivery_trend}")
    if not parts:
        return 0.0, {}, "volume data unavailable", False
    return float(np.mean(parts)), {"obv_slope": i.obv_slope, "price_slope": i.price_slope, "cmf": i.cmf,
                                   "delivery_trend": i.delivery_trend}, "; ".join(notes), True


def _pattern_level(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    s, notes = 0.0, []
    confirmed_bull = [p for p in i.bull_patterns if "confirmed" in p]
    confirmed_bear = [p for p in i.bear_patterns if "confirmed" in p]
    if confirmed_bull:
        s += 1.0
    elif i.bull_patterns:
        s += 0.3
    if confirmed_bear:
        s -= 1.0
    elif i.bear_patterns:
        s -= 0.3
    notes += [f"bullish: {', '.join(i.bull_patterns)}"] if i.bull_patterns else []
    notes += [f"bearish: {', '.join(i.bear_patterns)}"] if i.bear_patterns else []
    if i.support_dist_atr is not None and i.support_dist_atr <= 1.0:
        strength = float(np.clip((i.support_score or 0) / 15, 0.3, 1.0))
        s += 0.7 * strength
        notes.append(f"at support ({i.support_dist_atr:.1f} ATR away, zone score {i.support_score:.1f})")
    if i.resistance_dist_atr is not None and i.resistance_dist_atr <= 1.0:
        strength = float(np.clip((i.resistance_score or 0) / 15, 0.3, 1.0))
        s -= 0.7 * strength
        notes.append(f"at resistance ({i.resistance_dist_atr:.1f} ATR away, zone score {i.resistance_score:.1f})")
    return float(np.clip(s, -1, 1)), {"bullish_patterns": i.bull_patterns, "bearish_patterns": i.bear_patterns,
                                      "support_dist_atr": i.support_dist_atr, "resistance_dist_atr": i.resistance_dist_atr}, \
        "; ".join(notes) or "no active pattern and not at a strong level", True


def _regime(i: ScoreInputs) -> tuple[float, dict, str, bool]:
    if i.index_above_200 is None:
        return 0.0, {}, "benchmark data unavailable", False
    if i.index_above_200:
        idx = 1.0 if i.index_200_slope == "rising" else 0.5
    else:
        idx = -1.0 if i.index_200_slope == "falling" else -0.5
    parts = [idx]
    if i.breadth_200 is not None:
        parts.append(lerp(i.breadth_200, 30, 60))
    exp = f"index {'above' if i.index_above_200 else 'below'} its {i.index_200_slope} 200-day MA" + (
        f"; breadth {i.breadth_200:.0f}% above 200-DMA" if i.breadth_200 is not None else "; breadth unavailable")
    return float(np.mean(parts)), {"index_above_200": i.index_above_200, "slope": i.index_200_slope, "breadth_200": i.breadth_200}, exp, True


SPECS = [
    ("primary_trend", "Primary trend (weekly)", "trend", _primary),
    ("intermediate_trend", "Intermediate trend (daily)", "trend", _intermediate),
    ("momentum", "Momentum", "momentum", _momentum),
    ("relative_strength", "Relative strength", "relative_strength", _rs),
    ("volume", "Volume / accumulation", "volume", _volume),
    ("pattern_level", "Pattern & level", "pattern_level", _pattern_level),
    ("regime", "Market regime", "regime", _regime),
]


def compute_score(i: ScoreInputs, weights: dict | None = None) -> ScoreResult:
    cfg = load_config()
    w = weights or cfg["weights"]
    comps: list[Component] = []
    for key, name, fam, fn in SPECS:
        sub, inputs, exp, ok = fn(i)
        sub = float(np.clip(sub, -1, 1))
        comps.append(Component(key=key, name=name, family=fam, weight=float(w[key]), sub_score=round(sub, 4),
                               contribution=round(sub * float(w[key]), 3), inputs=inputs, explain=exp, available=ok))
    total = round(float(sum(c.contribution for c in comps)), 2)
    verdict = verdict_for(total, cfg["verdict_bands"])

    # confidence
    prim, inter = comps[0].sub_score, comps[1].sub_score
    agree = prim * inter > 0 and abs(prim) >= 0.2 and abs(inter) >= 0.2
    direction = np.sign(total) if abs(total) >= 1 else 0
    fam_scores: dict[str, float] = {}
    for c in comps:
        fam_scores[c.family] = fam_scores.get(c.family, 0.0) + c.sub_score
    aligned = sum(1 for v in fam_scores.values() if direction != 0 and np.sign(v) == direction and abs(v) >= 0.2)
    reasons = []
    level = 2 if (agree and aligned >= 3) else 1 if (agree or aligned >= 3) else 0
    reasons.append(f"weekly and daily {'agree' if agree else 'do not agree'}; {aligned} component families align")
    conflicting = prim * inter < 0 and abs(prim) >= 0.2 and abs(inter) >= 0.2
    drops = []
    if i.adx is not None and i.adx < 20:
        drops.append(f"ADX {i.adx:.1f} < 20 (weak trend)")
    if conflicting:
        drops.append("weekly and daily timeframes conflict")
    if i.event_in_window:
        drops.append("results or a major event falls inside the holding window")
    degraded = [c.name for c in comps if not c.available] + list(i.data_degraded)
    if degraded or i.data_delayed:
        drops.append("data " + ("degraded: " + ", ".join(degraded) if degraded else "delayed (no live feed)"))
    level = max(0, level - len(drops))
    reasons += drops
    conf: Confidence = ("Low", "Medium", "High")[level]

    ranked = sorted([c for c in comps if c.available], key=lambda c: -abs(c.contribution))
    sign = 1 if total >= 0 else -1
    evidence = [f"{c.name}: {c.explain}" for c in ranked if np.sign(c.contribution) == sign][:3]
    return ScoreResult(total=total, verdict=verdict, confidence=conf, confidence_reasons=reasons, components=comps,
                       top_evidence=evidence, degraded=bool(degraded))
