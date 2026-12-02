"""Zerodha Kite Connect provider (optional, needs a paid Connect key for market data). Analysis only: no order APIs.

Login: https://kite.zerodha.com/connect/login?v=3&api_key=KEY -> redirect with request_token ->
POST /session/token with checksum = sha256(api_key + request_token + api_secret).
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import pandas as pd

from ..models import History, Instrument, Quote
from ..resolver import resolve
from .base import DataProvider, ProviderError
from .upstox import TokenStore

API = "https://api.kite.trade"
INTERVALS = {"1m": "minute", "5m": "5minute", "15m": "15minute", "30m": "30minute", "1h": "60minute", "1d": "day"}
MAX_DAYS = {"minute": 60, "5minute": 100, "15minute": 200, "30minute": 200, "60minute": 400, "day": 2000}


class KiteProvider(DataProvider):
    name = "kite"
    live = True

    def __init__(self, api_key: str | None, api_secret: str | None, token_store: TokenStore, cache_dir: Path,
                 client: httpx.Client | None = None):
        self.api_key, self.api_secret, self.tokens, self.cache_dir = api_key, api_secret, token_store, cache_dir
        self.client = client or httpx.Client(timeout=20)
        self._tokens: dict[str, int] | None = None

    def login_url(self) -> str:
        return f"https://kite.zerodha.com/connect/login?v=3&api_key={self.api_key}"

    def exchange_request_token(self, request_token: str) -> dict:
        checksum = hashlib.sha256(f"{self.api_key}{request_token}{self.api_secret}".encode()).hexdigest()
        r = self.client.post(f"{API}/session/token", data={"api_key": self.api_key, "request_token": request_token, "checksum": checksum},
                             headers={"X-Kite-Version": "3"})
        if r.status_code != 200:
            raise ProviderError(f"Kite session failed: HTTP {r.status_code}")
        d = r.json()["data"]
        self.tokens.save(d["access_token"], d.get("user_id"))
        return {"user": d.get("user_id")}

    def available(self) -> bool:
        return bool(self.api_key) and self.tokens.load() is not None

    def supports(self, instrument: Instrument, interval: str) -> bool:
        return instrument.currency == "INR" and interval in INTERVALS

    def _headers(self) -> dict:
        tok = self.tokens.load()
        if not tok:
            raise ProviderError("Kite: not logged in")
        return {"X-Kite-Version": "3", "Authorization": f"token {self.api_key}:{tok}"}

    def instrument_tokens(self) -> dict[str, int]:
        if self._tokens is not None:
            return self._tokens
        path = self.cache_dir / "kite" / f"instruments_{date.today():%Y%m%d}.json"
        if path.exists():
            self._tokens = json.loads(path.read_text())
            return self._tokens
        r = self.client.get(f"{API}/instruments", headers=self._headers())
        if r.status_code != 200:
            raise ProviderError(f"Kite instruments HTTP {r.status_code}")
        m = {}
        for row in csv.DictReader(io.StringIO(r.text)):
            if row["segment"] in ("NSE", "BSE") and row["instrument_type"] == "EQ":
                m[f"{row['tradingsymbol']}.{'NS' if row['exchange'] == 'NSE' else 'BO'}"] = int(row["instrument_token"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(m))
        self._tokens = m
        return m

    def history(self, symbol: str, interval: str, start: datetime | None = None, end: datetime | None = None,
                adjusted: bool = True, instrument: Instrument | None = None) -> History:
        inst = instrument or resolve(symbol)
        tok = self.instrument_tokens().get(inst.symbol)
        if tok is None:
            raise ProviderError(f"Kite: unknown instrument {inst.symbol}")
        kint = INTERVALS[interval]
        end = end or datetime.now(UTC)
        start = start or end - timedelta(days=MAX_DAYS[kint])
        r = self.client.get(f"{API}/instruments/historical/{tok}/{kint}", headers=self._headers(),
                            params={"from": f"{start:%Y-%m-%d %H:%M:%S}", "to": f"{end:%Y-%m-%d %H:%M:%S}"})
        if r.status_code != 200:
            raise ProviderError(f"Kite history HTTP {r.status_code}")
        rows = r.json()["data"]["candles"]
        df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"][: len(rows[0])] if rows else
                          ["time", "open", "high", "low", "close", "volume"])
        df["time"] = pd.to_datetime(df["time"], utc=True)
        df = df.set_index("time")[["open", "high", "low", "close", "volume"]].astype(float)
        return History(symbol=inst.symbol, interval=interval, df=df, source=self.name, as_of=datetime.now(UTC), adjusted=False,
                       delayed=False, notes=["as traded"])

    def quote(self, symbol: str, instrument: Instrument | None = None) -> Quote:
        inst = instrument or resolve(symbol)
        ex = "NSE" if inst.symbol.endswith(".NS") else "BSE"
        k = f"{ex}:{inst.symbol[:-3]}"
        r = self.client.get(f"{API}/quote/ohlc", params={"i": k}, headers=self._headers())
        if r.status_code != 200:
            raise ProviderError(f"Kite quote HTTP {r.status_code}")
        row = r.json()["data"][k]
        ltp, cp = float(row["last_price"]), float(row["ohlc"]["close"])
        now = datetime.now(UTC)
        return Quote(symbol=inst.symbol, price=ltp, prev_close=cp, change=ltp - cp, change_pct=(ltp / cp - 1) * 100 if cp else None,
                     open=row["ohlc"]["open"], high=row["ohlc"]["high"], low=row["ohlc"]["low"], time=now, source=self.name,
                     delayed=False, as_of=now)

    def search(self, query: str) -> list[dict]:
        return []

    def meta(self, symbol: str) -> Instrument:
        return resolve(symbol)

    async def stream(self, symbols: list[str], poll_s: float = 2.0) -> AsyncIterator[Quote]:
        """REST polling of /quote (KiteTicker needs the separate kiteconnect package and is not required)."""
        while True:
            for s in symbols:
                try:
                    yield await asyncio.to_thread(self.quote, s)
                except ProviderError:
                    pass
            await asyncio.sleep(poll_s)
