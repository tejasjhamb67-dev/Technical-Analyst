"""Regular and hidden divergences between price swings and RSI, MACD histogram and OBV (SPEC 4.7)."""

from __future__ import annotations

from typing import Literal

import pandas as pd
from pydantic import BaseModel

from . import indicators as ind
from .overlay import Overlay, Point, ts


class Divergence(BaseModel):
    kind: Literal["regular bullish", "regular bearish", "hidden bullish", "hidden bearish"]
    indicator: str
    i1: int
    i2: int
    t1: int
    t2: int
    price1: float
    price2: float
    ind1: float
    ind2: float


def find_divergences(df: pd.DataFrame, pivot_highs: list[int], pivot_lows: list[int], series: dict[str, pd.Series] | None = None,
                     lookback: int = 120, min_gap: int = 5, max_gap: int = 60) -> list[Divergence]:
    if series is None:
        series = {"RSI": ind.rsi(df["close"]), "MACD hist": ind.macd(df["close"])["macd_hist"], "OBV": ind.obv(df)}
    n = len(df)
    hi, lo = df["high"].to_numpy(float), df["low"].to_numpy(float)
    out: list[Divergence] = []
    for name, s in series.items():
        v = s.to_numpy(float)
        for pivots, is_low in ((pivot_lows, True), (pivot_highs, False)):
            pv = [p for p in pivots if p >= n - lookback]
            for a, b in zip(pv, pv[1:], strict=False):
                if not (min_gap <= b - a <= max_gap) or v[a] != v[a] or v[b] != v[b]:
                    continue
                p1, p2 = (lo[a], lo[b]) if is_low else (hi[a], hi[b])
                kind = None
                if is_low and p2 < p1 and v[b] > v[a]:
                    kind = "regular bullish"
                elif is_low and p2 > p1 and v[b] < v[a]:
                    kind = "hidden bullish"
                elif not is_low and p2 > p1 and v[b] < v[a]:
                    kind = "regular bearish"
                elif not is_low and p2 < p1 and v[b] > v[a]:
                    kind = "hidden bearish"
                if kind:
                    out.append(Divergence(kind=kind, indicator=name, i1=a, i2=b, t1=ts(df.index[a]), t2=ts(df.index[b]),
                                          price1=float(p1), price2=float(p2), ind1=float(v[a]), ind2=float(v[b])))
    out.sort(key=lambda d: d.i2)
    return out


def divergence_overlays(divs: list[Divergence]) -> list[Overlay]:
    return [Overlay(id=f"div-{d.indicator}-{d.i1}-{d.i2}", group="divergence", kind="line",
                    role="bull" if "bullish" in d.kind else "bear", style="dashed", label=f"{d.kind} ({d.indicator})",
                    points=[Point(time=d.t1, value=d.price1), Point(time=d.t2, value=d.price2)],
                    explain=f"Price {d.price1:.2f}→{d.price2:.2f} while {d.indicator} {d.ind1:.2f}→{d.ind2:.2f}")
            for d in divs]
