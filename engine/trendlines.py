"""Automatic trendlines through swing points, regression channel (±2σ) and break detection (SPEC 4.3)."""

from __future__ import annotations

from itertools import combinations
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

from . import indicators as ind
from .overlay import Overlay, Point, ts


class Trendline(BaseModel):
    kind: Literal["support", "resistance"]
    i1: int
    i2: int
    slope: float  # price per bar
    intercept: float  # price at bar 0
    touches: int
    violations: int
    touch_indices: list[int]
    status: Literal["intact", "broken"]
    broken_at: int | None = None
    value_now: float

    def at(self, i: int) -> float:
        return self.intercept + self.slope * i


class Channel(BaseModel):
    start: int
    slope: float
    intercept: float
    sigma: float
    mid_now: float
    upper_now: float
    lower_now: float
    r2: float
    position: float  # (close − lower)/(upper − lower)


class TrendlineResult(BaseModel):
    lines: list[Trendline]
    channel: Channel | None
    overlays: list[Overlay] = []


def _fit_lines(df: pd.DataFrame, pivots: list[int], kind: str, tol: float, lookback: int, max_lines: int) -> list[Trendline]:
    n = len(df)
    hi, lo, cl = df["high"].to_numpy(float), df["low"].to_numpy(float), df["close"].to_numpy(float)
    ref = lo if kind == "support" else hi
    piv = [p for p in pivots if p >= n - lookback][-15:]
    best: list[Trendline] = []
    for i1, i2 in combinations(piv, 2):
        if i2 - i1 < 5:
            continue
        slope = (ref[i2] - ref[i1]) / (i2 - i1)
        icpt = ref[i1] - slope * i1
        line = icpt + slope * np.arange(n)
        touches = [p for p in piv if p >= i1 and abs(ref[p] - line[p]) <= tol]
        if len(touches) < 3:
            continue
        seg = slice(i1, i2 + 1)
        if kind == "support":
            viol = int(np.sum(cl[seg] < line[seg] - tol))
        else:
            viol = int(np.sum(cl[seg] > line[seg] + tol))
        # break: first close beyond the line by > tol after the last touch
        after = np.arange(max(touches) + 1, n)
        beyond = (cl[after] < line[after] - tol) if kind == "support" else (cl[after] > line[after] + tol)
        broken_at = int(after[np.argmax(beyond)]) if beyond.any() else None
        best.append(Trendline(kind=kind, i1=i1, i2=i2, slope=slope, intercept=icpt, touches=len(touches), violations=viol,
                              touch_indices=touches, status="broken" if broken_at is not None else "intact",
                              broken_at=broken_at, value_now=float(line[-1])))
    best.sort(key=lambda t: (-(t.touches - 2 * t.violations), -t.i2))
    chosen: list[Trendline] = []
    for t in best:
        if t.violations > 1:
            continue
        if any(abs(t.slope - c.slope) < 1e-9 or set(t.touch_indices) & set(c.touch_indices) for c in chosen):
            continue
        chosen.append(t)
        if len(chosen) >= max_lines:
            break
    return chosen


def regression_channel(df: pd.DataFrame, n: int = 100, k: float = 2.0) -> Channel | None:
    if len(df) < max(20, n // 2):
        return None
    d = df.iloc[-n:]
    y = d["close"].to_numpy(float)
    x = np.arange(len(y))
    slope, icpt = np.polyfit(x, y, 1)
    fit = icpt + slope * x
    resid = y - fit
    sigma = float(resid.std(ddof=1))
    ss_tot = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float((resid**2).sum()) / ss_tot if ss_tot else 0.0
    mid = float(fit[-1])
    up, lo = mid + k * sigma, mid - k * sigma
    start = len(df) - len(d)
    return Channel(start=start, slope=float(slope), intercept=float(icpt - slope * start), sigma=sigma, mid_now=mid,
                   upper_now=up, lower_now=lo, r2=r2, position=(y[-1] - lo) / (up - lo) if up > lo else 0.5)


def analyze_trendlines(df: pd.DataFrame, pivot_highs: list[int], pivot_lows: list[int], lookback: int = 250,
                       max_lines: int = 2, channel_n: int = 100) -> TrendlineResult:
    a = float(ind.atr(df, 14).iloc[-1])
    tol = 0.25 * a
    lines = _fit_lines(df, pivot_lows, "support", tol, lookback, max_lines) + \
        _fit_lines(df, pivot_highs, "resistance", tol, lookback, max_lines)
    ch = regression_channel(df, channel_n)
    idx = df.index
    ovs: list[Overlay] = []
    for j, t in enumerate(lines):
        end_i = len(df) - 1
        ovs.append(Overlay(id=f"tl-{t.kind}-{j}", group="trendlines", kind="line", role=t.kind,
                           style="dashed" if t.status == "broken" else "solid",
                           label=f"{t.kind} trendline ({t.touches} touches{', broken' if t.status == 'broken' else ''})",
                           points=[Point(time=ts(idx[t.i1]), value=t.at(t.i1)), Point(time=ts(idx[end_i]), value=t.at(end_i))],
                           explain=f"Line through {t.touches} swing {'lows' if t.kind == 'support' else 'highs'} "
                           f"with {t.violations} closes through it; now at {t.value_now:.2f}"
                           + (f"; broken on {idx[t.broken_at].date()}" if t.broken_at is not None else "")))
    if ch is not None:
        s, e = ch.start, len(df) - 1
        for name, off in (("mid", 0.0), ("upper", 2.0), ("lower", -2.0)):
            ovs.append(Overlay(id=f"regch-{name}", group="trendlines", kind="line", role="info", style="solid" if off == 0 else "dotted",
                               label=f"Regression {name}",
                               points=[Point(time=ts(idx[s]), value=ch.intercept + ch.slope * s + off * ch.sigma),
                                       Point(time=ts(idx[e]), value=ch.intercept + ch.slope * e + off * ch.sigma)],
                               explain=f"{channel_n}-bar linear regression of close ±2σ (σ={ch.sigma:.2f}, R²={ch.r2:.2f})"))
    return TrendlineResult(lines=lines, channel=ch, overlays=ovs)
