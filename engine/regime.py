"""Market regime (SPEC 4.11): benchmark vs its 200-day MA, India VIX level/percentile, breadth, FII/DII flows,
USD/INR and Brent trends."""

from __future__ import annotations

from typing import Literal

import pandas as pd
from pydantic import BaseModel

from . import indicators as ind

Label = Literal["risk-on", "neutral", "risk-off"]


class Trend(BaseModel):
    last: float
    sma: float | None
    above_sma: bool | None
    change_20d_pct: float | None
    direction: Literal["rising", "falling", "flat"]


class Breadth(BaseModel):
    pct_above_50: float
    pct_above_200: float
    constituents: int
    as_of: str


class Flows(BaseModel):
    fii_net_5d: float | None
    fii_net_20d: float | None
    dii_net_5d: float | None
    dii_net_20d: float | None
    days: int
    unit: str = "INR crore"


class RegimeResult(BaseModel):
    benchmark: str
    index_close: float
    index_sma200: float | None
    index_above_200: bool | None
    sma200_slope: Literal["rising", "falling", "flat"] | None
    index_distance_200_pct: float | None
    vix: float | None = None
    vix_percentile_1y: float | None = None
    vix_percentile_all: float | None = None
    breadth: Breadth | None = None
    flows: Flows | None = None
    usdinr: Trend | None = None
    brent: Trend | None = None
    label: Label
    reasons: list[str]
    unavailable: list[str] = []


def trend(close: pd.Series, n: int = 50, flat_pct: float = 1.0) -> Trend:
    sma = ind.sma(close, n).iloc[-1]
    ch = float(close.iloc[-1] / close.iloc[-21] - 1) * 100 if len(close) > 21 else None
    direction = "flat" if ch is None or abs(ch) < flat_pct else ("rising" if ch > 0 else "falling")
    return Trend(last=float(close.iloc[-1]), sma=None if sma != sma else float(sma),
                 above_sma=None if sma != sma else bool(close.iloc[-1] > sma), change_20d_pct=ch, direction=direction)


def percentile(series: pd.Series, value: float) -> float:
    s = series.dropna()
    return float((s < value).mean() * 100) if len(s) else float("nan")


def compute_breadth(universe: dict[str, pd.DataFrame | pd.Series]) -> Breadth | None:
    """% of constituents above their 50- and 200-day SMAs at the latest date they all share."""
    closes = {k: (v["close"] if isinstance(v, pd.DataFrame) else v) for k, v in universe.items()}
    closes = {k: v for k, v in closes.items() if len(v) >= 200}
    if len(closes) < 5:
        return None
    last = min(v.index[-1] for v in closes.values())
    a50 = a200 = 0
    for c in closes.values():
        c = c[c.index <= last]
        a50 += bool(c.iloc[-1] > c.iloc[-50:].mean())
        a200 += bool(c.iloc[-1] > c.iloc[-200:].mean())
    n = len(closes)
    return Breadth(pct_above_50=a50 / n * 100, pct_above_200=a200 / n * 100, constituents=n, as_of=str(pd.Timestamp(last).date()))


def flow_sums(flows: pd.DataFrame | None) -> Flows | None:
    """`flows`: index = date, columns fii_net, dii_net (INR crore)."""
    if flows is None or flows.empty:
        return None
    f = flows.sort_index()

    def s(col, n):
        return float(f[col].iloc[-n:].sum()) if col in f and len(f) >= n else None

    return Flows(fii_net_5d=s("fii_net", 5), fii_net_20d=s("fii_net", 20), dii_net_5d=s("dii_net", 5),
                 dii_net_20d=s("dii_net", 20), days=len(f))


def analyze_regime(benchmark: str, bench: pd.DataFrame, vix: pd.DataFrame | None = None,
                   universe: dict[str, pd.DataFrame] | None = None, flows: pd.DataFrame | None = None,
                   usdinr: pd.DataFrame | None = None, brent: pd.DataFrame | None = None) -> RegimeResult:
    c = bench["close"]
    sma = ind.sma(c, 200)
    s_now, s_prev = sma.iloc[-1], sma.iloc[-21] if len(sma) > 21 else float("nan")
    above = None if s_now != s_now else bool(c.iloc[-1] > s_now)
    slope = None
    if s_now == s_now and s_prev == s_prev:
        ch = (s_now / s_prev - 1) * 100
        slope = "flat" if abs(ch) < 0.25 else ("rising" if ch > 0 else "falling")
    unavailable: list[str] = []
    res = RegimeResult(benchmark=benchmark, index_close=float(c.iloc[-1]), index_sma200=None if s_now != s_now else float(s_now),
                       index_above_200=above, sma200_slope=slope,
                       index_distance_200_pct=None if s_now != s_now else float(c.iloc[-1] / s_now - 1) * 100,
                       label="neutral", reasons=[])
    if vix is not None and len(vix):
        v = vix["close"]
        res.vix = float(v.iloc[-1])
        res.vix_percentile_1y = percentile(v.iloc[-252:], res.vix)
        res.vix_percentile_all = percentile(v, res.vix)
    else:
        unavailable.append("volatility index")
    res.breadth = compute_breadth(universe) if universe else None
    if res.breadth is None:
        unavailable.append("breadth")
    res.flows = flow_sums(flows)
    if res.flows is None:
        unavailable.append("FII/DII flows")
    res.usdinr = trend(usdinr["close"]) if usdinr is not None and len(usdinr) > 50 else None
    res.brent = trend(brent["close"]) if brent is not None and len(brent) > 50 else None

    reasons = []
    if above is not None:
        reasons.append(f"{benchmark} {'above' if above else 'below'} its 200-day MA ({res.index_distance_200_pct:+.1f}%), MA {slope}")
    if res.breadth:
        reasons.append(f"breadth: {res.breadth.pct_above_200:.0f}% of {res.breadth.constituents} constituents above 200-DMA, "
                       f"{res.breadth.pct_above_50:.0f}% above 50-DMA")
    if res.vix is not None:
        reasons.append(f"volatility index {res.vix:.2f} ({res.vix_percentile_1y:.0f}th percentile of 1y)")
    b200 = res.breadth.pct_above_200 if res.breadth else None
    if above and slope == "rising" and (b200 is None or b200 > 60):
        res.label = "risk-on"
    elif above is False and slope == "falling" and (b200 is None or b200 < 30):
        res.label = "risk-off"
    res.reasons, res.unavailable = reasons, unavailable
    return res
