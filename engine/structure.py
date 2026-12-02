"""Market structure: ATR-ZigZag swings, fractal pivots and trend classification (SPEC 4.1)."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

from .indicators import atr as atr_fn
from .overlay import Overlay, Point, ts

Trend = Literal["uptrend", "downtrend", "range"]


class Swing(BaseModel):
    index: int  # bar position of the extreme
    time: int
    price: float
    kind: Literal["H", "L"]
    confirmed_index: int  # bar where the reversal threshold was crossed (no look-ahead before this)


class Leg(BaseModel):
    start: Swing
    end: Swing | None  # None = live leg ending at the latest bar
    end_price: float
    end_time: int
    direction: Literal["up", "down"]
    size: float


class StructureResult(BaseModel):
    timeframe: str
    k: float
    trend: Trend
    trend_reason: str
    swings: list[Swing]
    last_swing_high: Swing | None
    last_swing_low: Swing | None
    dominant: Leg | None
    fractal_highs: list[int]
    fractal_lows: list[int]
    overlays: list[Overlay] = []


def zigzag(df: pd.DataFrame, k: float = 2.5, atr_n: int = 14, atr_series: pd.Series | None = None) -> list[Swing]:
    """ATR ZigZag on highs/lows. A swing high is confirmed once price falls k×ATR below the running high
    (ATR measured at the extreme bar), and vice versa. The last, unconfirmed extreme is not returned."""
    a = (atr_series if atr_series is not None else atr_fn(df, atr_n)).to_numpy()
    hi, lo = df["high"].to_numpy(float), df["low"].to_numpy(float)
    times = df.index
    n = len(df)
    valid = np.flatnonzero(~np.isnan(a))
    if len(valid) == 0 or valid[0] >= n - 1:
        return []
    start = int(valid[0])
    swings: list[Swing] = []

    def add(i: int, kind: str, confirmed: int) -> None:
        swings.append(Swing(index=i, time=ts(times[i]), price=float(hi[i] if kind == "H" else lo[i]), kind=kind,
                            confirmed_index=confirmed))

    direction = 0  # 0 = undecided, 1 = up leg (tracking a high), -1 = down leg (tracking a low)
    hi_i = lo_i = start
    for i in range(start + 1, n):
        if direction == 0:
            if hi[i] > hi[hi_i]:
                hi_i = i
            if lo[i] < lo[lo_i]:
                lo_i = i
            if hi_i < i and lo[i] <= hi[hi_i] - k * a[hi_i]:
                add(hi_i, "H", i)
                direction, lo_i = -1, i
            elif lo_i < i and hi[i] >= lo[lo_i] + k * a[lo_i]:
                add(lo_i, "L", i)
                direction, hi_i = 1, i
        elif direction == 1:
            if hi[i] > hi[hi_i]:
                hi_i = i
            elif lo[i] <= hi[hi_i] - k * a[hi_i]:
                add(hi_i, "H", i)
                direction, lo_i = -1, i
        else:
            if lo[i] < lo[lo_i]:
                lo_i = i
            elif hi[i] >= lo[lo_i] + k * a[lo_i]:
                add(lo_i, "L", i)
                direction, hi_i = 1, i
    return swings


def fractals(df: pd.DataFrame, n: int = 3) -> tuple[list[int], list[int]]:
    """Fractal pivots: bar i is a pivot high if its high is above the n bars before it and not below the n bars
    after it (so the first bar of a flat top is the pivot); pivot lows mirror this."""
    hi, lo = df["high"].to_numpy(float), df["low"].to_numpy(float)
    highs, lows = [], []
    for i in range(n, len(df) - n):
        if hi[i] > hi[i - n: i].max() and hi[i] >= hi[i + 1: i + n + 1].max():
            highs.append(i)
        if lo[i] < lo[i - n: i].min() and lo[i] <= lo[i + 1: i + n + 1].min():
            lows.append(i)
    return highs, lows


def classify(swings: list[Swing], tol: float = 0.0) -> tuple[Trend, str]:
    """HH/HL = uptrend, LH/LL = downtrend, otherwise range. Swings within `tol` (price) count as equal."""
    hs = [s for s in swings if s.kind == "H"][-2:]
    ls = [s for s in swings if s.kind == "L"][-2:]
    if len(hs) < 2 or len(ls) < 2:
        return "range", "fewer than two swing highs and lows"
    dh, dl = hs[1].price - hs[0].price, ls[1].price - ls[0].price
    if abs(dh) <= tol or abs(dl) <= tol:
        return "range", f"equal {'highs' if abs(dh) <= tol else 'lows'} within {tol:.2f} (0.25×ATR)"
    hh, hl = dh > 0, dl > 0
    if hh and hl:
        return "uptrend", f"higher high ({hs[0].price:.2f}→{hs[1].price:.2f}) and higher low ({ls[0].price:.2f}→{ls[1].price:.2f})"
    if not hh and not hl:
        return "downtrend", f"lower high ({hs[0].price:.2f}→{hs[1].price:.2f}) and lower low ({ls[0].price:.2f}→{ls[1].price:.2f})"
    return "range", f"mixed: {'HH' if hh else 'LH'} with {'HL' if hl else 'LL'}"


def dominant_leg(df: pd.DataFrame, swings: list[Swing], lookback: int = 250) -> Leg | None:
    """The largest swing leg (by absolute price move) among legs ending within `lookback` bars, including the
    live leg from the last confirmed swing to the latest extreme. Used as the anchor for Fibonacci."""
    if not swings:
        return None
    n = len(df)
    legs: list[Leg] = []
    for a, b in zip(swings, swings[1:], strict=False):
        if b.index >= n - lookback:
            legs.append(Leg(start=a, end=b, end_price=b.price, end_time=b.time, direction="up" if b.price > a.price else "down",
                            size=abs(b.price - a.price)))
    last = swings[-1]
    tail = df.iloc[last.index + 1:]
    if len(tail):
        if last.kind == "L":
            j = int(np.argmax(tail["high"].to_numpy())) + last.index + 1
            p = float(df["high"].iloc[j])
            legs.append(Leg(start=last, end=None, end_price=p, end_time=ts(df.index[j]), direction="up", size=p - last.price))
        else:
            j = int(np.argmin(tail["low"].to_numpy())) + last.index + 1
            p = float(df["low"].iloc[j])
            legs.append(Leg(start=last, end=None, end_price=p, end_time=ts(df.index[j]), direction="down", size=last.price - p))
    legs = [lg for lg in legs if lg.size > 0]
    return max(legs, key=lambda lg: lg.size) if legs else None


def analyze_structure(df: pd.DataFrame, timeframe: str = "1d", k: float | None = None, fractal_n: int = 3) -> StructureResult:
    k = k if k is not None else (2.0 if timeframe in ("1wk", "1mo") else 2.5)
    a = atr_fn(df, 14)
    swings = zigzag(df, k, atr_series=a)
    last_atr = float(a.iloc[-1]) if len(a) and a.iloc[-1] == a.iloc[-1] else 0.0
    trend, reason = classify(swings, tol=0.25 * last_atr)
    fh, fl = fractals(df, fractal_n)
    highs = [s for s in swings if s.kind == "H"]
    lows = [s for s in swings if s.kind == "L"]
    dom = dominant_leg(df, swings)
    ovs: list[Overlay] = []
    if swings:
        ovs.append(Overlay(id=f"zigzag-{timeframe}", group="structure", kind="polyline", label=f"ZigZag {k}×ATR",
                           points=[Point(time=s.time, value=s.price) for s in swings[-30:]], role="info",
                           explain=f"ATR ZigZag swings (reversal ≥ {k}×ATR(14)). Trend: {trend} — {reason}."))
        for s in swings[-12:]:
            ovs.append(Overlay(id=f"swing-{timeframe}-{s.index}", group="structure", kind="label",
                               label="SH" if s.kind == "H" else "SL", points=[Point(time=s.time, value=s.price)],
                               role="resistance" if s.kind == "H" else "support"))
    return StructureResult(timeframe=timeframe, k=k, trend=trend, trend_reason=reason, swings=swings,
                           last_swing_high=highs[-1] if highs else None, last_swing_low=lows[-1] if lows else None,
                           dominant=dom, fractal_highs=fh, fractal_lows=fl, overlays=ovs)
