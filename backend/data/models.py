"""Typed data-layer models shared by providers, the API and the MCP server."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

Interval = Literal["1m", "5m", "15m", "30m", "1h", "1d", "1wk", "1mo"]
INTERVALS: tuple[str, ...] = ("1m", "5m", "15m", "30m", "1h", "1d", "1wk", "1mo")
INTRADAY: frozenset[str] = frozenset({"1m", "5m", "15m", "30m", "1h"})
OHLCV = ["open", "high", "low", "close", "volume"]


class PriceBand(BaseModel):
    band_pct: float | None = None  # e.g. 5, 10, 20; None = no band (F&O stocks)
    upper: float | None = None
    lower: float | None = None
    source: str | None = None


class Instrument(BaseModel):
    symbol: str  # canonical provider symbol, e.g. RELIANCE.NS, ^NSEI, AAPL
    name: str
    exchange: str  # NSE, BSE, NASDAQ, NYSE, INDEX, FX, COMMODITY
    kind: Literal["equity", "index", "fx", "commodity", "etf"] = "equity"
    currency: str
    timezone: str
    calendar: str  # pandas_market_calendars name: XNSE (NSE/BSE) or NYSE
    sector: str | None = None
    industry: str | None = None
    benchmark: str | None = None
    sector_index: str | None = None
    nse_symbol: str | None = None
    bse_code: str | None = None
    isin: str | None = None
    fno: bool = False
    price_band: PriceBand | None = None


class Quote(BaseModel):
    symbol: str
    price: float
    prev_close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    open: float | None = None
    high: float | None = None
    low: float | None = None
    volume: float | None = None
    time: datetime  # UTC time of the last trade/bar
    source: str
    delayed: bool = True
    as_of: datetime  # UTC time we fetched it


class History(BaseModel):
    """OHLCV candles with provenance. `df` has a UTC DatetimeIndex and lower-case OHLCV columns
    (plus `adj_close` when the provider supplies it)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    symbol: str
    interval: str
    df: pd.DataFrame
    source: str
    as_of: datetime
    adjusted: bool
    delayed: bool = True
    resampled_from: str | None = None
    notes: list[str] = Field(default_factory=list)

    def records(self, tz: str | None = None) -> list[dict]:
        out = []
        idx = self.df.index if tz is None else self.df.index.tz_convert(tz)
        for ts, row in zip(idx, self.df.itertuples(index=False), strict=True):
            out.append(
                {
                    "time": int(ts.timestamp()),
                    "open": float(row.open),
                    "high": float(row.high),
                    "low": float(row.low),
                    "close": float(row.close),
                    "volume": float(row.volume),
                }
            )
        return out
