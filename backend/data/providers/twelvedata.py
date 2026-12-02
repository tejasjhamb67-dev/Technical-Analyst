"""Twelve Data provider: US/FX real-time fallback (free plan: 8 credits/min, 800/day; does not cover NSE)."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pandas as pd

from ..models import History, Instrument, Quote
from ..resolver import resolve
from .base import DataProvider, ProviderError
from .budget import Budget, BudgetExceeded

API = "https://api.twelvedata.com"
INTERVALS = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "1h": "1h", "1d": "1day", "1wk": "1week", "1mo": "1month"}


class TwelveDataProvider(DataProvider):
    name = "twelvedata"

    def __init__(self, api_key: str | None, budget: Budget, client: httpx.Client | None = None):
        self.api_key, self.budget = api_key, budget
        self.client = client or httpx.Client(timeout=20)

    def available(self) -> bool:
        return bool(self.api_key) and self.budget.remaining() > 0

    def supports(self, instrument: Instrument, interval: str) -> bool:
        return instrument.currency != "INR" or instrument.kind == "fx"

    @staticmethod
    def td_symbol(inst: Instrument) -> str:
        return {"USDINR=X": "USD/INR"}.get(inst.symbol, inst.symbol)

    def _get(self, path: str, **params) -> dict:
        try:
            self.budget.spend()
        except BudgetExceeded as e:
            raise ProviderError(str(e)) from e
        r = self.client.get(f"{API}/{path}", params={**params, "apikey": self.api_key})
        d = r.json() if r.status_code == 200 else {}
        if r.status_code != 200 or d.get("status") == "error":
            raise ProviderError(f"Twelve Data: {d.get('message') or r.status_code}")
        return d

    def history(self, symbol: str, interval: str, start=None, end=None, adjusted: bool = True,
                instrument: Instrument | None = None) -> History:
        inst = instrument or resolve(symbol)
        d = self._get("time_series", symbol=self.td_symbol(inst), interval=INTERVALS[interval], outputsize=5000, timezone="UTC")
        vals = d.get("values", [])
        if not vals:
            raise ProviderError("Twelve Data: empty series")
        df = pd.DataFrame(vals)
        df["time"] = pd.to_datetime(df["datetime"], utc=True)
        if "volume" not in df:
            df["volume"] = 0
        df = df.set_index("time")[["open", "high", "low", "close", "volume"]].astype(float).sort_index()
        return History(symbol=inst.symbol, interval=interval, df=df, source=self.name, as_of=datetime.now(UTC), adjusted=False,
                       delayed=False)

    def quote(self, symbol: str, instrument: Instrument | None = None) -> Quote:
        inst = instrument or resolve(symbol)
        q = self._get("quote", symbol=self.td_symbol(inst))
        now = datetime.now(UTC)
        price, prev = float(q["close"]), float(q.get("previous_close") or q["close"])
        return Quote(symbol=inst.symbol, price=price, prev_close=prev, change=price - prev, change_pct=(price / prev - 1) * 100,
                     open=float(q["open"]), high=float(q["high"]), low=float(q["low"]), volume=float(q.get("volume") or 0),
                     time=datetime.fromtimestamp(int(q.get("timestamp", now.timestamp())), UTC), source=self.name, delayed=False, as_of=now)

    def search(self, query: str) -> list[dict]:
        return []

    def meta(self, symbol: str) -> Instrument:
        return resolve(symbol)
