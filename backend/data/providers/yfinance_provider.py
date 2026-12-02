"""yfinance provider: default history, US stocks, indices and fallback quotes (delayed).

Unofficial API, so every call goes through a throttle, retries with exponential backoff and a cache.
The raw fetch function is injectable so tests replay recorded frames from tests/fixtures/.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta

import pandas as pd

from .. import calendar as mcal
from ..cache import ParquetCache
from ..models import History, Instrument, Quote
from ..resample import SOURCES, adjust, resample_ohlcv
from ..resolver import resolve
from .base import DataProvider, ProviderError

log = logging.getLogger(__name__)

# interval -> (yfinance interval, default lookback period). Weekly/monthly are resampled from daily so that
# bars follow exchange-local weeks/months (Yahoo's NSE weekly bars are Monday-anchored in UTC).
NATIVE = {"1m": ("1m", "7d"), "5m": ("5m", "60d"), "15m": ("15m", "60d"), "30m": ("30m", "60d"),
          "1h": ("60m", "730d"), "1d": ("1d", "max")}
MAX_LOOKBACK = {"1m": timedelta(days=29), "5m": timedelta(days=59), "15m": timedelta(days=59),
                "30m": timedelta(days=59), "1h": timedelta(days=729)}

FetchFn = Callable[..., pd.DataFrame]


def default_fetch(symbol: str, interval: str, period: str | None = None, start=None, end=None) -> pd.DataFrame:
    import yfinance as yf

    kw = {"interval": interval, "auto_adjust": False, "actions": True}
    if start is not None or end is not None:
        kw.update(start=start, end=end)
    else:
        kw["period"] = period or "max"
    return yf.Ticker(symbol).history(**kw)


def default_search(query: str) -> list[dict]:
    import yfinance as yf

    return list(yf.Search(query, max_results=10, news_count=0).quotes)


def normalize(raw: pd.DataFrame) -> pd.DataFrame:
    """Lower-case OHLCV(+adj_close, dividends, splits) with a UTC DatetimeIndex named `time`."""
    if raw is None or raw.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"],
                            index=pd.DatetimeIndex([], tz="UTC", name="time"))
    df = raw.copy()
    df.columns = [str(c).lower().replace(" ", "_") for c in df.columns]
    df = df.rename(columns={"stock_splits": "splits"})
    keep = [c for c in ["open", "high", "low", "close", "volume", "adj_close", "dividends", "splits"] if c in df.columns]
    df = df[keep]
    idx = pd.DatetimeIndex(df.index)
    df.index = (idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC"))
    df.index.name = "time"
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0).astype(float)
    return df


def _utc(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


class _Throttle:
    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self) -> None:
        with self._lock:
            delta = time.monotonic() - self._last
            if delta < self.min_interval:
                time.sleep(self.min_interval - delta)
            self._last = time.monotonic()


class YFinanceProvider(DataProvider):
    name = "yfinance"
    live = False

    def __init__(self, fetch: FetchFn | None = None, search_fn: Callable[[str], list[dict]] | None = None,
                 cache: ParquetCache | None = None, throttle_s: float = 0.4, retries: int = 3, backoff_s: float = 1.0):
        self._fetch = fetch or default_fetch
        self._search = search_fn or default_search
        self.cache = cache
        self.throttle = _Throttle(throttle_s if fetch is None else 0.0)
        self.retries = retries
        self.backoff_s = backoff_s if fetch is None else 0.0

    # ---- low level -------------------------------------------------------------------------------------
    def _call(self, fn: Callable, *args, **kw):
        err: Exception | None = None
        for attempt in range(self.retries):
            self.throttle.wait()
            try:
                return fn(*args, **kw)
            except Exception as e:  # network / parse errors from an unofficial API
                err = e
                log.warning("yfinance call failed (%s/%s): %s", attempt + 1, self.retries, e)
                time.sleep(self.backoff_s * (2**attempt))
        raise ProviderError(f"yfinance failed after {self.retries} attempts: {err}")

    def _ttl(self, instrument: Instrument, interval: str) -> float:
        if interval in MAX_LOOKBACK:
            return 60.0
        return 900.0 if mcal.market_status(instrument.calendar) == "open" else 6 * 3600.0

    def _native(self, symbol: str, interval: str, start: datetime | None, end: datetime | None) -> pd.DataFrame:
        yf_int, period = NATIVE[interval]
        if start is not None and interval in MAX_LOOKBACK:
            floor = datetime.now(UTC) - MAX_LOOKBACK[interval]
            start = max(start, floor)
        raw = self._call(self._fetch, symbol, yf_int, period=None if start else period, start=start, end=end)
        return normalize(raw)

    # ---- DataProvider ----------------------------------------------------------------------------------
    def _load(self, inst: Instrument, interval: str, start, end) -> tuple[pd.DataFrame, datetime, bool]:
        as_of = datetime.now(UTC)
        use_cache = self.cache is not None and start is None and end is None
        if use_cache:
            hit = self.cache.get(self.name, inst.symbol, interval, max_age_s=self._ttl(inst, interval))
            if hit is not None:
                df, info = hit
                return df, datetime.fromtimestamp(info.get("fetched_at", info["stored_at"]), UTC), True
        df = self._native(inst.symbol, interval, start, end)
        if use_cache and not df.empty:
            self.cache.put(self.name, inst.symbol, interval, df, {"fetched_at": as_of.timestamp()})
        return df, as_of, False

    def meta(self, symbol: str) -> Instrument:
        return resolve(symbol, search=self.search)

    def search(self, query: str) -> list[dict]:
        try:
            return self._call(self._search, query)
        except ProviderError:
            return []

    def history(self, symbol: str, interval: str, start: datetime | None = None, end: datetime | None = None,
                adjusted: bool = True, instrument: Instrument | None = None) -> History:
        inst = instrument or resolve(symbol)
        as_of = datetime.now(UTC)
        notes: list[str] = []
        resampled_from = None
        if interval in NATIVE:
            chain = [interval] + SOURCES.get(interval, [])
        elif interval in SOURCES:
            chain = SOURCES[interval]
        else:
            raise ValueError(f"unsupported interval {interval}")

        df = None
        errors: list[str] = []
        for base_interval in chain:
            try:
                df, as_of, cached = self._load(inst, base_interval, start, end)
            except ProviderError as e:
                errors.append(str(e))
                continue
            if df.empty:
                errors.append(f"empty {base_interval}")
                df = None
                continue
            if cached:
                notes.append("served from cache")
            if base_interval != interval:
                resampled_from = base_interval
            break
        if df is None:
            raise ProviderError(f"no data for {inst.symbol} {interval}: {errors}")

        if start is not None:
            df = df[df.index >= _utc(start)]
        if end is not None:
            df = df[df.index < _utc(end)]

        if adjusted:
            df = adjust(df)
        else:
            notes.append("as traded (split-adjusted by Yahoo, not dividend-adjusted)")
        if resampled_from:
            session_open = mcal.SESSION.get(inst.calendar, {}).get("open")
            df = resample_ohlcv(df, interval, inst.timezone, session_open)
        return History(symbol=inst.symbol, interval=interval, df=df, source=self.name, as_of=as_of,
                       adjusted=adjusted, delayed=True, resampled_from=resampled_from, notes=notes)

    def quote(self, symbol: str, instrument: Instrument | None = None) -> Quote:
        inst = instrument or resolve(symbol)
        as_of = datetime.now(UTC)
        daily = self._native(inst.symbol, "1d", None, None) if self.cache is None else self.history(
            inst.symbol, "1d", adjusted=False, instrument=inst).df
        if daily.empty:
            raise ProviderError(f"no quote for {inst.symbol}")
        last = daily.iloc[-1]
        price, t = float(last["close"]), daily.index[-1].to_pydatetime()
        try:
            intra = self._native(inst.symbol, "1m", None, None)
            if not intra.empty and intra.index[-1] >= daily.index[-1]:
                price, t = float(intra["close"].iloc[-1]), intra.index[-1].to_pydatetime() + timedelta(minutes=1)
        except ProviderError:
            pass
        prev = float(daily["close"].iloc[-2]) if len(daily) > 1 else None
        change = price - prev if prev else None
        return Quote(symbol=inst.symbol, price=price, prev_close=prev, change=change,
                     change_pct=(change / prev * 100) if prev else None, open=float(last["open"]),
                     high=float(last["high"]), low=float(last["low"]), volume=float(last["volume"]),
                     time=t, source=self.name, delayed=True, as_of=as_of)

    async def stream(self, symbols: list[str], poll_s: float = 15.0) -> AsyncIterator[Quote]:
        """Polling stream: one quote per symbol every `poll_s` seconds while its market is open."""
        insts = [resolve(s) for s in symbols]
        while True:
            for inst in insts:
                if mcal.market_status(inst.calendar) == "open":
                    try:
                        yield await asyncio.to_thread(self.quote, inst.symbol, inst)
                    except ProviderError as e:
                        log.warning("poll failed for %s: %s", inst.symbol, e)
            await asyncio.sleep(poll_s)
