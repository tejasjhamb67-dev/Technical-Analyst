"""Candlestick patterns (SPEC 4.5). A signal is reported only within 0.5×ATR of a level zone, and flagged as
confirmed when the next bar closes in the signal's direction beyond the signal bar's close."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

from . import indicators as ind
from .overlay import Overlay, Point, ts

Direction = Literal["bullish", "bearish", "neutral"]


class CandleSignal(BaseModel):
    index: int
    time: int
    name: str
    direction: Direction
    bars: int
    near_zone: str | None = None
    confirmed: bool | None = None  # None = no next bar yet


def _ctx(df: pd.DataFrame) -> dict[str, np.ndarray]:
    o, h, lo, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    body = np.abs(c - o)
    rng = h - lo
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - lo
    avg_body = pd.Series(body).rolling(10, min_periods=5).mean().shift(1).to_numpy()
    sma10 = pd.Series(c).rolling(10, min_periods=10).mean().to_numpy()
    # trend context at the bar *before* the pattern: close below its SMA10 and below the close 5 bars earlier
    prev_c = np.concatenate([[np.nan], c[:-1]])
    prev_sma = np.concatenate([[np.nan], sma10[:-1]])
    c6 = np.concatenate([[np.nan] * 6, c[:-6]]) if len(c) > 6 else np.full(len(c), np.nan)
    down = (prev_c < prev_sma) & (prev_c < c6)
    up = (prev_c > prev_sma) & (prev_c > c6)
    return dict(o=o, h=h, l=lo, c=c, body=body, rng=rng, upper=upper, lower=lower, avg=avg_body, down=down, up=up,
                bull=c > o, bear=c < o)


def detect_all(df: pd.DataFrame) -> list[CandleSignal]:
    """Detect every candlestick pattern on every bar (no level filter)."""
    x = _ctx(df)
    o, h, lo, c, body, rng, up_s, lo_s = x["o"], x["h"], x["l"], x["c"], x["body"], x["rng"], x["upper"], x["lower"]
    avg, down, up, bull, bear = x["avg"], x["down"], x["up"], x["bull"], x["bear"]
    n = len(df)
    sigs: list[tuple[int, str, str, int]] = []
    safe_rng = np.where(rng > 0, rng, np.nan)
    long_body = body >= np.nan_to_num(avg, nan=np.inf)

    for i in range(n):
        r = safe_rng[i]
        if not r == r:
            continue
        b = body[i]
        # single-bar
        if b <= 0.1 * r:
            if up_s[i] <= 0.1 * r and lo_s[i] >= 0.6 * r:
                sigs.append((i, "dragonfly doji", "bullish" if down[i] else "neutral", 1))
            elif lo_s[i] <= 0.1 * r and up_s[i] >= 0.6 * r:
                sigs.append((i, "gravestone doji", "bearish" if up[i] else "neutral", 1))
            elif up_s[i] >= 0.3 * r and lo_s[i] >= 0.3 * r:
                sigs.append((i, "long-legged doji", "neutral", 1))
            else:
                sigs.append((i, "doji", "neutral", 1))
        elif lo_s[i] >= 2 * b and up_s[i] <= 0.15 * r:
            if down[i]:
                sigs.append((i, "hammer", "bullish", 1))
            elif up[i]:
                sigs.append((i, "hanging man", "bearish", 1))
        elif up_s[i] >= 2 * b and lo_s[i] <= 0.15 * r:
            if down[i]:
                sigs.append((i, "inverted hammer", "bullish", 1))
            elif up[i]:
                sigs.append((i, "shooting star", "bearish", 1))
        if b >= 0.95 * r and long_body[i]:
            sigs.append((i, "bullish marubozu" if bull[i] else "bearish marubozu", "bullish" if bull[i] else "bearish", 1))
        if i < 1:
            continue
        # two-bar
        j = i - 1
        if bear[j] and bull[i] and o[i] <= c[j] and c[i] >= o[j] and body[i] > body[j] and down[j + 1]:
            sigs.append((i, "bullish engulfing", "bullish", 2))
        if bull[j] and bear[i] and o[i] >= c[j] and c[i] <= o[j] and body[i] > body[j] and up[j + 1]:
            sigs.append((i, "bearish engulfing", "bearish", 2))
        mid_j = (o[j] + c[j]) / 2
        if bear[j] and long_body[j] and bull[i] and o[i] < c[j] and mid_j < c[i] < o[j] and down[j + 1]:
            sigs.append((i, "piercing line", "bullish", 2))
        if bull[j] and long_body[j] and bear[i] and o[i] > c[j] and o[j] < c[i] < mid_j and up[j + 1]:
            sigs.append((i, "dark cloud cover", "bearish", 2))
        if long_body[j] and body[i] <= 0.5 * body[j] and max(o[i], c[i]) <= max(o[j], c[j]) and min(o[i], c[i]) >= min(o[j], c[j]):
            if bear[j] and bull[i] and down[j + 1]:
                sigs.append((i, "bullish harami", "bullish", 2))
            elif bull[j] and bear[i] and up[j + 1]:
                sigs.append((i, "bearish harami", "bearish", 2))
        tol = 0.001 * c[i]
        if up[j + 1] and bull[j] and bear[i] and abs(h[i] - h[j]) <= tol:
            sigs.append((i, "tweezer top", "bearish", 2))
        if down[j + 1] and bear[j] and bull[i] and abs(lo[i] - lo[j]) <= tol:
            sigs.append((i, "tweezer bottom", "bullish", 2))
        if i < 2:
            continue
        # three-bar
        k = i - 2
        small_mid = body[j] <= 0.3 * body[k]
        if bear[k] and long_body[k] and small_mid and bull[i] and c[i] > (o[k] + c[k]) / 2 and down[k + 1]:
            sigs.append((i, "morning star", "bullish", 3))
        if bull[k] and long_body[k] and small_mid and bear[i] and c[i] < (o[k] + c[k]) / 2 and up[k + 1]:
            sigs.append((i, "evening star", "bearish", 3))
        tri = (k, j, i)
        if all(bull[t] and long_body[t] and up_s[t] <= 0.25 * body[t] for t in tri) and c[k] < c[j] < c[i] \
                and o[k] < o[j] <= c[k] and o[j] < o[i] <= c[j]:
            sigs.append((i, "three white soldiers", "bullish", 3))
        if all(bear[t] and long_body[t] and lo_s[t] <= 0.25 * body[t] for t in tri) and c[k] > c[j] > c[i] \
                and o[k] > o[j] >= c[k] and o[j] > o[i] >= c[j]:
            sigs.append((i, "three black crows", "bearish", 3))
    out = []
    for i, name, d, bars in sigs:
        conf = None
        if i + 1 < n:
            conf = bool(c[i + 1] > c[i]) if d == "bullish" else bool(c[i + 1] < c[i]) if d == "bearish" else None
        out.append(CandleSignal(index=i, time=ts(df.index[i]), name=name, direction=d, bars=bars, confirmed=conf))
    return out


def analyze_candles(df: pd.DataFrame, zones: list[tuple[float, float, str]], lookback: int = 60) -> tuple[list[CandleSignal], list[Overlay]]:
    """Candle signals in the last `lookback` bars that sit within 0.5×ATR of a zone (low, high, name)."""
    # ATR(14); before it has warmed up, fall back to the average bar range so short series still work
    a = ind.atr(df, 14).fillna((df["high"] - df["low"]).expanding().mean()).to_numpy()
    start = len(df) - lookback
    out: list[CandleSignal] = []
    lo, hi = df["low"].to_numpy(), df["high"].to_numpy()
    for s in detect_all(df.iloc[max(0, start - 15):]):
        i = s.index + max(0, start - 15)
        if i < start or s.direction == "neutral":
            continue
        tol = 0.5 * a[i]
        for zlo, zhi, name in zones:
            if lo[i] <= zhi + tol and hi[i] >= zlo - tol:
                out.append(s.model_copy(update={"index": i, "near_zone": name}))
                break
    ovs = [Overlay(id=f"candle-{s.index}-{s.name}", group="candles", kind="marker", role="bull" if s.direction == "bullish" else "bear",
                   shape="arrowUp" if s.direction == "bullish" else "arrowDown", label=s.name,
                   points=[Point(time=s.time, value=float(df["low"].iloc[s.index] if s.direction == "bullish" else df["high"].iloc[s.index]))],
                   explain=f"{s.name} at {s.near_zone}; "
                   + ("confirmed by next bar" if s.confirmed else "not confirmed" if s.confirmed is False else "awaiting confirmation"))
           for s in out]
    return out, ovs
