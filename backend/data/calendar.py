"""Exchange calendars and session status (NSE/BSE via XNSE, US via NYSE)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from functools import lru_cache

import pandas as pd
import pandas_market_calendars as mcal

SESSION = {
    "XNSE": {"tz": "Asia/Kolkata", "open": "09:15", "close": "15:30"},
    "NYSE": {"tz": "America/New_York", "open": "09:30", "close": "16:00"},
    "24x5": {"tz": "UTC", "open": "00:00", "close": "23:59"},
}


@lru_cache(maxsize=8)
def _cal(name: str):
    return mcal.get_calendar(name)


@lru_cache(maxsize=32)
def _schedule(name: str, year: int) -> pd.DataFrame:
    return _cal(name).schedule(start_date=f"{year}-01-01", end_date=f"{year}-12-31")


def schedule(name: str, start: datetime, end: datetime) -> pd.DataFrame:
    if name == "24x5":
        days = pd.bdate_range(start.date(), end.date(), tz="UTC")
        return pd.DataFrame({"market_open": days, "market_close": days + timedelta(hours=23, minutes=59)}, index=days.tz_localize(None))
    frames = [_schedule(name, y) for y in range(start.year, end.year + 1)]
    sch = pd.concat(frames)
    return sch.loc[str(start.date()) : str(end.date())]


def market_status(name: str, now: datetime | None = None) -> str:
    """'open' or 'closed' for the exchange calendar at `now` (UTC)."""
    now = now or datetime.now(UTC)
    if name == "24x5":
        return "closed" if now.weekday() >= 5 else "open"
    sch = schedule(name, now - timedelta(days=1), now + timedelta(days=1))
    ts = pd.Timestamp(now)
    for _, row in sch.iterrows():
        if row["market_open"] <= ts < row["market_close"]:
            return "open"
    return "closed"


def is_trading_day(name: str, day: datetime) -> bool:
    if name == "24x5":
        return day.weekday() < 5
    return not schedule(name, day, day).empty


def next_open(name: str, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(UTC)
    sch = schedule(name, now, now + timedelta(days=15))
    ts = pd.Timestamp(now)
    later = sch[sch["market_open"] > ts]
    return later["market_open"].iloc[0].to_pydatetime() if len(later) else None


def last_close(name: str, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now(UTC)
    sch = schedule(name, now - timedelta(days=15), now)
    ts = pd.Timestamp(now)
    earlier = sch[sch["market_close"] <= ts]
    return earlier["market_close"].iloc[-1].to_pydatetime() if len(earlier) else None
