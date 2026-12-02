"""Relative strength vs benchmark and sector (SPEC 4.10): ratio performance over 3/6/12 months, Mansfield RS,
RS-line new highs/lows, RRG quadrant and the stock's quintile within a peer universe."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

HORIZONS = {"3m": 63, "6m": 126, "12m": 252}
Quadrant = Literal["leading", "weakening", "lagging", "improving"]


class RSVersus(BaseModel):
    against: str
    returns: dict[str, float | None]  # stock return % per horizon
    against_returns: dict[str, float | None]
    relative: dict[str, float | None]  # (1+r_stock)/(1+r_bench) − 1, in %
    mansfield: float | None
    rs_new_high: bool
    rs_new_low: bool
    rs_pct_of_52w_range: float | None  # 0 = at 52-week low of the RS line, 100 = at its high
    rrg_ratio: float | None
    rrg_momentum: float | None
    rrg_quadrant: Quadrant | None
    rrg_trail: list[tuple[float, float]] = []


class RSResult(BaseModel):
    benchmark: RSVersus | None
    sector: RSVersus | None
    universe_percentile: float | None = None  # 0–100 rank of 6m relative return within the peer universe
    universe_quintile: int | None = None  # 5 = top quintile
    universe_size: int = 0


def align(a: pd.Series, b: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Align two daily close series on calendar date (exchange-local midnight timestamps)."""
    ka = pd.Series(a.values, index=a.index.normalize()) if a.index.tz is None else pd.Series(a.values, index=a.index)
    kb = pd.Series(b.values, index=b.index.normalize()) if b.index.tz is None else pd.Series(b.values, index=b.index)
    ka = ka[~ka.index.duplicated(keep="last")]
    kb = kb[~kb.index.duplicated(keep="last")]
    j = pd.concat([ka, kb], axis=1, join="inner").dropna()
    return j.iloc[:, 0], j.iloc[:, 1]


def ratio_line(close: pd.Series, bench: pd.Series) -> pd.Series:
    s, b = align(close, bench)
    return (s / b).rename("rs")


def _ret(s: pd.Series, n: int) -> float | None:
    return float(s.iloc[-1] / s.iloc[-1 - n] - 1) * 100 if len(s) > n else None


def mansfield(ratio: pd.Series, n: int = 252) -> pd.Series:
    """Mansfield RS (daily form): ratio relative to its n-day (≈52-week) moving average, in %."""
    return (ratio / ratio.rolling(n, min_periods=n).mean() - 1) * 100


def rrg(ratio: pd.Series, smooth: int = 10, window: int = 14) -> pd.DataFrame:
    """RRG coordinates on weekly data, an open approximation of JdK RS-Ratio/RS-Momentum:
    RS-Ratio = 100 + z-score of the EMA-smoothed weekly ratio over `window` weeks;
    RS-Momentum = 100 + z-score of the 1-week change of RS-Ratio over `window` weeks."""
    wk = ratio.groupby(ratio.index.tz_localize(None).to_period("W-FRI") if ratio.index.tz is not None
                       else ratio.index.to_period("W-FRI")).last()
    sm = wk.ewm(span=smooth, adjust=False).mean()
    z = (sm - sm.rolling(window).mean()) / sm.rolling(window).std(ddof=0)
    rr = 100 + z
    mom = rr.diff()
    rm = 100 + (mom - mom.rolling(window).mean()) / mom.rolling(window).std(ddof=0)
    return pd.DataFrame({"rs_ratio": rr, "rs_momentum": rm}).dropna()


def quadrant(r: float, m: float) -> Quadrant:
    if r >= 100:
        return "leading" if m >= 100 else "weakening"
    return "improving" if m >= 100 else "lagging"


def versus(close: pd.Series, other: pd.Series, name: str) -> RSVersus | None:
    s, b = align(close, other)
    if len(s) < 30:
        return None
    ratio = s / b
    rets = {k: _ret(s, n) for k, n in HORIZONS.items()}
    brets = {k: _ret(b, n) for k, n in HORIZONS.items()}
    rel = {k: (None if rets[k] is None or brets[k] is None else ((1 + rets[k] / 100) / (1 + brets[k] / 100) - 1) * 100)
           for k in HORIZONS}
    ms = mansfield(ratio)
    yr = ratio.iloc[-252:]
    hi, lo = float(yr.max()), float(yr.min())
    last = float(ratio.iloc[-1])
    rg = rrg(ratio)
    rr = rm = q = None
    trail: list[tuple[float, float]] = []
    if len(rg):
        rr, rm = float(rg["rs_ratio"].iloc[-1]), float(rg["rs_momentum"].iloc[-1])
        q = quadrant(rr, rm)
        trail = [(float(a), float(b)) for a, b in rg.iloc[-8:].itertuples(index=False)]
    return RSVersus(against=name, returns=rets, against_returns=brets, relative=rel,
                    mansfield=None if np.isnan(ms.iloc[-1]) else float(ms.iloc[-1]),
                    rs_new_high=len(yr) >= 60 and last >= hi * (1 - 1e-9), rs_new_low=len(yr) >= 60 and last <= lo * (1 + 1e-9),
                    rs_pct_of_52w_range=(last - lo) / (hi - lo) * 100 if hi > lo else None,
                    rrg_ratio=rr, rrg_momentum=rm, rrg_quadrant=q, rrg_trail=trail)


def universe_rank(symbol: str, close: pd.Series, bench: pd.Series, universe: dict[str, pd.Series], n: int = 126) -> tuple[float | None, int | None, int]:
    """Percentile (0–100) and quintile (1–5, 5 = strongest) of the stock's n-day return relative to the benchmark
    within the universe (the stock is included)."""
    vals: dict[str, float] = {}
    for sym, c in {**universe, symbol: close}.items():
        s, b = align(c, bench)
        if len(s) > n:
            vals[sym] = (s.iloc[-1] / s.iloc[-1 - n]) / (b.iloc[-1] / b.iloc[-1 - n]) - 1
    if symbol not in vals or len(vals) < 5:
        return None, None, len(vals)
    arr = np.array(list(vals.values()))
    pct = float((arr < vals[symbol]).sum() + 0.5 * ((arr == vals[symbol]).sum() - 1)) / (len(arr) - 1) * 100
    return pct, min(5, int(pct // 20) + 1), len(vals)


def analyze_relative_strength(symbol: str, close: pd.Series, bench: pd.Series | None, bench_name: str = "benchmark",
                              sector: pd.Series | None = None, sector_name: str | None = None,
                              universe: dict[str, pd.Series] | None = None) -> RSResult:
    b = versus(close, bench, bench_name) if bench is not None else None
    s = versus(close, sector, sector_name or "sector") if sector is not None else None
    pct = q = None
    size = 0
    if universe and bench is not None:
        pct, q, size = universe_rank(symbol, close, bench, universe)
    return RSResult(benchmark=b, sector=s, universe_percentile=pct, universe_quintile=q, universe_size=size)
