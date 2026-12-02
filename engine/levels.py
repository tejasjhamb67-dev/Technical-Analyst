"""Support/resistance: candidate levels from many tools, clustered within 0.5×ATR and scored (SPEC 4.2)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from pydantic import BaseModel

from . import indicators as ind
from .overlay import Overlay, ts
from .structure import StructureResult

# base weight per tool (before the timeframe multiplier and touch bonus)
TOOL_WEIGHTS = {
    "swing": 2.0, "hvn": 1.5, "lvn": 0.5, "sma": 1.0, "sma200": 1.5, "ema": 0.75, "avwap": 1.0, "pivot": 0.75,
    "gap": 1.0, "round": 0.5, "52w": 1.5, "ath": 2.0, "fib": 1.0, "fib_minor": 0.5, "pattern_target": 1.0,
}
TF_MULT = {"1wk": 1.5, "1d": 1.0}


class Candidate(BaseModel):
    price: float
    tool: str  # key in TOOL_WEIGHTS
    label: str
    timeframe: str = "1d"
    touches: int = 0
    weight: float = 0.0


class Zone(BaseModel):
    low: float
    high: float
    mid: float
    score: float
    kind: str  # support | resistance
    tools: list[str]
    members: list[Candidate]
    distance_pct: float
    distance_atr: float
    touches: int


class LevelsResult(BaseModel):
    price: float
    atr: float
    support: list[Zone]
    resistance: list[Zone]
    all_zones: list[Zone]
    overlays: list[Overlay] = []


def count_touches(df: pd.DataFrame, price: float, tol: float, lookback: int = 500) -> int:
    """Bars whose high or low came within `tol` of `price` (each separate approach counts once)."""
    d = df.iloc[-lookback:]
    near = ((d["low"] - tol <= price) & (d["high"] + tol >= price)).to_numpy()
    # count starts of runs so a multi-bar consolidation counts once
    return int(np.sum(near & ~np.concatenate([[False], near[:-1]])))


def volume_profile(df: pd.DataFrame, bins: int = 50) -> pd.DataFrame:
    """Volume by price (typical price bucketed). Returns price centres and volumes."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    lo, hi = float(df["low"].min()), float(df["high"].max())
    if hi <= lo:
        return pd.DataFrame({"price": [lo], "volume": [float(df["volume"].sum())]})
    edges = np.linspace(lo, hi, bins + 1)
    vol, _ = np.histogram(tp, bins=edges, weights=df["volume"])
    return pd.DataFrame({"price": (edges[:-1] + edges[1:]) / 2, "volume": vol})


def profile_nodes(vp: pd.DataFrame) -> tuple[list[float], list[float]]:
    """High-volume nodes = local maxima above the 70th percentile; low-volume nodes = local minima below the 30th."""
    v = vp["volume"].to_numpy()
    if len(v) < 3:
        return [], []
    hi_t, lo_t = np.percentile(v, 70), np.percentile(v, 30)
    hvn, lvn = [], []
    for i in range(1, len(v) - 1):
        if v[i] >= v[i - 1] and v[i] >= v[i + 1] and v[i] >= hi_t:
            hvn.append(float(vp["price"].iloc[i]))
        if v[i] <= v[i - 1] and v[i] <= v[i + 1] and v[i] <= lo_t:
            lvn.append(float(vp["price"].iloc[i]))
    return hvn, lvn


def round_step(price: float) -> float:
    """Psychological step: 1-2-5 × power of ten so there are roughly 10–25 steps per price."""
    mag = 10 ** math.floor(math.log10(max(price, 1e-9)))
    for m in (0.05, 0.1, 0.25, 0.5, 1.0):
        if price / (mag * m) <= 25:
            return mag * m
    return mag


def classic_pivots(prev: pd.Series) -> dict[str, float]:
    h, lo, c = float(prev["high"]), float(prev["low"]), float(prev["close"])
    p = (h + lo + c) / 3
    return {"P": p, "R1": 2 * p - lo, "S1": 2 * p - h, "R2": p + (h - lo), "S2": p - (h - lo),
            "R3": h + 2 * (p - lo), "S3": lo - 2 * (h - p)}


def unfilled_gaps(df: pd.DataFrame, lookback: int = 250, min_gap_atr: float = 0.25, atr: float = 0.0) -> list[tuple[float, float, int]]:
    """Gaps (low > previous high or high < previous low) not yet filled by later price action."""
    d = df.iloc[-lookback:]
    hi, lo = d["high"].to_numpy(), d["low"].to_numpy()
    gaps = []
    for i in range(1, len(d)):
        if lo[i] > hi[i - 1] and lo[i] - hi[i - 1] >= min_gap_atr * atr:
            bottom, top = hi[i - 1], lo[i]
            if i + 1 >= len(d) or lo[i + 1:].min() > bottom:
                gaps.append((float(bottom), float(top), i))
        elif hi[i] < lo[i - 1] and lo[i - 1] - hi[i] >= min_gap_atr * atr:
            bottom, top = hi[i], lo[i - 1]
            if i + 1 >= len(d) or hi[i + 1:].max() < top:
                gaps.append((float(bottom), float(top), i))
    return gaps


def gather_candidates(daily: pd.DataFrame, weekly: pd.DataFrame | None, sd: StructureResult, sw: StructureResult | None,
                      fib_prices: dict[str, float] | None = None, extra: list[Candidate] | None = None,
                      earnings_dates: list[pd.Timestamp] | None = None) -> list[Candidate]:
    c = daily["close"]
    price = float(c.iloc[-1])
    a = float(ind.atr(daily, 14).iloc[-1])
    out: list[Candidate] = []

    for s in sd.swings[-20:]:
        out.append(Candidate(price=s.price, tool="swing", label=f"daily swing {'high' if s.kind == 'H' else 'low'}", timeframe="1d"))
    if sw is not None and weekly is not None:
        for s in sw.swings[-12:]:
            out.append(Candidate(price=s.price, tool="swing", label=f"weekly swing {'high' if s.kind == 'H' else 'low'}", timeframe="1wk"))

    for months, bins in ((6, 40), (12, 50)):
        win = daily[daily.index >= daily.index[-1] - pd.DateOffset(months=months)]
        hvn, lvn = profile_nodes(volume_profile(win, bins))
        out += [Candidate(price=p, tool="hvn", label=f"{months}m volume node (HVN)") for p in hvn]
        out += [Candidate(price=p, tool="lvn", label=f"{months}m low-volume node") for p in lvn]

    for n in (20, 50, 100, 200):
        v = ind.sma(c, n).iloc[-1]
        if v == v:
            out.append(Candidate(price=float(v), tool="sma200" if n == 200 else "sma", label=f"SMA {n}"))
    for n in (20, 50):
        v = ind.ema(c, n).iloc[-1]
        if v == v:
            out.append(Candidate(price=float(v), tool="ema", label=f"EMA {n}"))

    yr = daily.iloc[-252:]
    hi52_t, lo52_t = yr["high"].idxmax(), yr["low"].idxmin()
    out.append(Candidate(price=float(yr["high"].max()), tool="52w", label="52-week high"))
    out.append(Candidate(price=float(yr["low"].min()), tool="52w", label="52-week low"))
    out.append(Candidate(price=float(daily["high"].max()), tool="ath", label="all-time high"))
    anchors = {"52w high": hi52_t, "52w low": lo52_t}
    for ed in earnings_dates or []:
        if ed >= daily.index[0]:
            anchors[f"earnings {pd.Timestamp(ed).date()}"] = ed
    if sd.dominant is not None:
        anchors["dominant swing start"] = pd.Timestamp(sd.dominant.start.time, unit="s", tz="UTC")
    for name, t in anchors.items():
        v = ind.anchored_vwap(daily, t).iloc[-1]
        if v == v:
            out.append(Candidate(price=float(v), tool="avwap", label=f"AVWAP from {name}"))

    # classic pivots from the previous completed month (daily analysis horizon)
    monthly = daily.groupby(daily.index.tz_localize(None).to_period("M")).agg({"high": "max", "low": "min", "close": "last"})
    if len(monthly) >= 2:
        for k, v in classic_pivots(monthly.iloc[-2]).items():
            out.append(Candidate(price=v, tool="pivot", label=f"monthly pivot {k}"))

    for bottom, top, _ in unfilled_gaps(daily, atr=a):
        out.append(Candidate(price=bottom, tool="gap", label="gap edge (lower)"))
        out.append(Candidate(price=top, tool="gap", label="gap edge (upper)"))

    step = round_step(price)
    base = math.floor(price / step) * step
    for k in range(-3, 5):
        out.append(Candidate(price=round(base + k * step, 8), tool="round", label=f"round number {base + k * step:g}"))

    for name, p in (fib_prices or {}).items():
        major = any(x in name for x in ("38.2", "50.0", "61.8", "161.8"))
        out.append(Candidate(price=p, tool="fib" if major else "fib_minor", label=name))

    out += extra or []
    tol = 0.25 * a
    for cand in out:
        cand.touches = count_touches(daily, cand.price, tol) if cand.tool in {"swing", "hvn", "round", "52w", "ath", "fib", "gap"} else 0
        touch_bonus = 1 + 0.15 * min(cand.touches, 8)
        cand.weight = TOOL_WEIGHTS.get(cand.tool, 1.0) * TF_MULT.get(cand.timeframe, 1.0) * touch_bonus
    return [x for x in out if x.price > 0 and math.isfinite(x.price)]


def cluster(cands: list[Candidate], atr: float, width_atr: float = 0.5) -> list[list[Candidate]]:
    """Greedy 1-D clustering: sorted by price, a candidate joins the current cluster while it is within
    width_atr × ATR of the cluster's lowest member."""
    cands = sorted(cands, key=lambda c: c.price)
    groups: list[list[Candidate]] = []
    for c in cands:
        if groups and c.price - groups[-1][0].price <= width_atr * atr:
            groups[-1].append(c)
        else:
            groups.append([c])
    return groups


def analyze_levels(daily: pd.DataFrame, weekly: pd.DataFrame | None, sd: StructureResult, sw: StructureResult | None,
                   fib_prices: dict[str, float] | None = None, extra: list[Candidate] | None = None,
                   earnings_dates: list[pd.Timestamp] | None = None, top_n: int = 3) -> LevelsResult:
    price = float(daily["close"].iloc[-1])
    a = float(ind.atr(daily, 14).iloc[-1])
    cands = gather_candidates(daily, weekly, sd, sw, fib_prices, extra, earnings_dates)
    zones: list[Zone] = []
    for g in cluster(cands, a):
        lo, hi = min(c.price for c in g), max(c.price for c in g)
        if hi - lo < 0.1 * a:  # give single-price clusters a visible thickness
            mid = (lo + hi) / 2
            lo, hi = mid - 0.05 * a, mid + 0.05 * a
        mid = (lo + hi) / 2
        score = sum(c.weight for c in g)
        kind = "support" if mid < price else "resistance"
        zones.append(Zone(low=lo, high=hi, mid=mid, score=round(score, 3), kind=kind,
                          tools=sorted({c.label for c in g}), members=g, distance_pct=(mid - price) / price * 100,
                          distance_atr=(mid - price) / a if a else 0.0, touches=max((c.touches for c in g), default=0)))
    # a zone straddling price is assigned by its midpoint; ignore zones more than 25 ATR away
    near = [z for z in zones if abs(z.distance_atr) <= 25]
    sup = sorted([z for z in near if z.kind == "support"], key=lambda z: (-z.score, -z.mid))[:top_n]
    res = sorted([z for z in near if z.kind == "resistance"], key=lambda z: (-z.score, z.mid))[:top_n]
    sup.sort(key=lambda z: -z.mid)
    res.sort(key=lambda z: z.mid)
    t0 = ts(daily.index[max(0, len(daily) - 120)])
    ovs = []
    for i, z in enumerate(sup + res):
        n_tools = len(z.tools)
        ovs.append(Overlay(id=f"zone-{z.kind}-{i}", group="levels", kind="zone", price=z.low, price2=z.high, time_from=t0,
                           role=z.kind, label=f"{'S' if z.kind == 'support' else 'R'} {z.mid:.2f} ({n_tools} tools)",
                           explain=f"{z.kind.title()} zone {z.low:.2f}–{z.high:.2f}, score {z.score:.1f}: " + "; ".join(z.tools),
                           meta={"score": z.score, "tools": z.tools}))
    return LevelsResult(price=price, atr=a, support=sup, resistance=res, all_zones=zones, overlays=ovs)
