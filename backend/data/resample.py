"""OHLCV resampling and adjustment helpers."""

from __future__ import annotations

import pandas as pd

from .models import OHLCV

AGG = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum", "adj_close": "last"}

# pandas offset aliases for each interval
RULES = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "60min", "1d": "1D", "1wk": "W-FRI", "1mo": "MS"}

# Which finer interval each interval can be built from (finest first preference order)
SOURCES = {
    "5m": ["1m"],
    "15m": ["5m", "1m"],
    "30m": ["15m", "5m", "1m"],
    "1h": ["30m", "15m", "5m"],
    "1wk": ["1d"],
    "1mo": ["1d"],
}


def resample_ohlcv(df: pd.DataFrame, interval: str, tz: str, session_open: str | None = None) -> pd.DataFrame:
    """Resample a UTC-indexed OHLCV frame to `interval`.

    Buckets are formed in exchange-local time so day/week/month boundaries match the exchange.
    Daily and longer bars are labelled with the timestamp of their first constituent bar (the first
    trading day), which keeps them aligned with provider-native bars. Intraday buckets are anchored
    to the session open (e.g. 09:15 for NSE).
    """
    if df.empty:
        return df
    local = df.tz_convert(tz)
    agg = {k: v for k, v in AGG.items() if k in local.columns}
    if interval in {"1d", "1wk", "1mo"}:
        freq = {"1d": "D", "1wk": "W-FRI", "1mo": "M"}[interval]
        keys = local.index.tz_localize(None).to_period(freq)
        grouped = local.groupby(keys)
        out = grouped.agg(agg)
        out.index = pd.DatetimeIndex([g.index[0] for _, g in grouped])
    else:
        offset = None
        if session_open:
            h, m = (int(x) for x in session_open.split(":"))
            offset = pd.Timedelta(hours=h, minutes=m)
        out = local.resample(RULES[interval], origin="start_day", offset=offset, label="left", closed="left").agg(agg)
    out = out.dropna(subset=["open", "close"])
    out.index = pd.DatetimeIndex(out.index).tz_convert("UTC")
    out.index.name = "time"
    return out


def adjust(df: pd.DataFrame) -> pd.DataFrame:
    """Back-adjust OHLC for splits and dividends using the provider's adj_close ratio."""
    if "adj_close" not in df.columns:
        return df
    out = df.copy()
    ratio = (out["adj_close"] / out["close"]).where(out["close"] > 0, 1.0).fillna(1.0)
    for c in ("open", "high", "low", "close"):
        out[c] = out[c] * ratio
    # volume adjusted inversely for splits is already handled by Yahoo; keep as-is
    return out


def ensure_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in OHLCV if c not in df.columns]
    if missing:
        raise ValueError(f"missing OHLCV columns: {missing}")
    return df
