"""Last-close quotes for a list of NSE symbols in one bulk request (the Markets home sector tables).

One yfinance download per request (daily bars, last 5 sessions, unadjusted), cached in memory for 60 s per symbol set.
Prices are as-traded closes of the latest daily bar; during market hours that bar is the live (15-min delayed) session.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime

import pandas as pd

FetchFn = Callable[[list[str]], pd.DataFrame]
MAX_SYMBOLS = 150
_CACHE: dict[tuple[str, ...], tuple[float, dict]] = {}
TTL_S = 60.0


def _download(tickers: list[str]) -> pd.DataFrame:
    import yfinance as yf

    return yf.download(tickers, period="5d", interval="1d", auto_adjust=False, group_by="ticker", threads=True, progress=False)


def _frame(raw: pd.DataFrame, ticker: str) -> pd.DataFrame | None:
    if isinstance(raw.columns, pd.MultiIndex):
        if ticker not in raw.columns.get_level_values(0):
            return None
        df = raw[ticker]
    else:  # single-ticker download comes back flat
        df = raw
    df = df.rename(columns=str.lower).dropna(subset=["close"])
    return df if len(df) else None


def sector_quotes(symbols: list[str], fetch: FetchFn | None = None) -> dict:
    """{"quotes": {SYMBOL: {price, prev_close, change_pct, volume, bar_date}}, "source", "as_of", "missing"} for bare NSE
    symbols (RELIANCE, M&M). Missing symbols are listed rather than raising."""
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols if s and s.strip()))[:MAX_SYMBOLS]
    key = tuple(sorted(syms))
    hit = _CACHE.get(key)
    if hit and time.time() - hit[0] < TTL_S and fetch is None:
        return hit[1]
    raw = (fetch or _download)([f"{s}.NS" for s in syms]) if syms else pd.DataFrame()
    quotes, missing = {}, []
    for s in syms:
        df = _frame(raw, f"{s}.NS") if len(raw) else None
        if df is None:
            missing.append(s)
            continue
        last = df.iloc[-1]
        prev = float(df["close"].iloc[-2]) if len(df) > 1 else None
        price = float(last["close"])
        quotes[s] = {"price": round(price, 2), "prev_close": None if prev is None else round(prev, 2),
                     "change_pct": None if not prev else round((price / prev - 1) * 100, 2),
                     "volume": None if pd.isna(last.get("volume")) else float(last["volume"]),
                     "bar_date": str(pd.Timestamp(df.index[-1]).date())}
    out = {"quotes": quotes, "missing": missing, "source": "yfinance", "delayed": True,
           "as_of": datetime.now(UTC).isoformat(timespec="seconds")}
    if fetch is None:
        _CACHE[key] = (time.time(), out)
    return out
