"""Live candle builder: aggregates ticks into the current candle of every subscribed interval (SPEC Section 3).

Intraday buckets are anchored to the session open in exchange-local time (09:15 IST for NSE); daily bars use the
local trading date. Volume can be given per tick (`qty`) or as the cumulative day volume (`day_volume`, as sent by
Upstox `vtt`), in which case the builder differences it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

MINUTES = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60}


@dataclass
class Candle:
    interval: str
    start: int  # unix seconds (UTC) of the bucket start
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0

    def as_dict(self) -> dict:
        return {"interval": self.interval, "time": self.start, "open": self.open, "high": self.high, "low": self.low,
                "close": self.close, "volume": self.volume}


@dataclass
class CandleBuilder:
    intervals: list[str]
    tz: str
    session_open: str = "09:15"
    current: dict[str, Candle] = field(default_factory=dict)
    _last_day_volume: float | None = None
    _day: object = None

    def bucket(self, interval: str, ts: datetime) -> int:
        local = pd.Timestamp(ts).tz_convert(self.tz)
        if interval == "1d":
            start = local.normalize()
        else:
            h, m = (int(x) for x in self.session_open.split(":"))
            anchor = local.normalize() + pd.Timedelta(hours=h, minutes=m)
            step = pd.Timedelta(minutes=MINUTES[interval])
            start = anchor + ((local - anchor) // step) * step
        return int(start.tz_convert("UTC").timestamp())

    def on_tick(self, ts: datetime, price: float, qty: float | None = None, day_volume: float | None = None) -> list[tuple[Candle, bool]]:
        """Feed one tick. Returns (candle, closed) pairs: a closed candle for every bucket that just rolled over,
        followed by the updated current candle for each interval."""
        local_day = pd.Timestamp(ts).tz_convert(self.tz).date()
        if local_day != self._day:
            self._day, self._last_day_volume = local_day, None
        if day_volume is not None:
            vol = 0.0 if self._last_day_volume is None else max(0.0, day_volume - self._last_day_volume)
            self._last_day_volume = day_volume
        else:
            vol = qty or 0.0
        out: list[tuple[Candle, bool]] = []
        for iv in self.intervals:
            b = self.bucket(iv, ts)
            cur = self.current.get(iv)
            if cur is not None and b < cur.start:
                continue  # late tick for an already-closed bucket: ignore
            if cur is not None and b > cur.start:
                out.append((cur, True))
                cur = None
            if cur is None:
                cur = Candle(iv, b, price, price, price, price, vol)
            else:
                cur.high, cur.low, cur.close = max(cur.high, price), min(cur.low, price), price
                cur.volume += vol
            self.current[iv] = cur
            out.append((cur, False))
        return out

    def seed(self, interval: str, candle: Candle) -> None:
        """Start from the provider's latest (partial) bar so the live candle continues it."""
        self.current[interval] = candle
