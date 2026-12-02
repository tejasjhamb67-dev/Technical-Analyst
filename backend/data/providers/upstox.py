"""Upstox Developer API provider (India real-time): OAuth login, instrument master, V3 historical/intraday candles,
LTP quotes and the Market Data Feed V3 WebSocket (protobuf). Analysis only: no order endpoints are used.

Docs: https://upstox.com/developer/api-documentation/
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pandas as pd

from ..models import History, Instrument, Quote
from ..resolver import resolve
from .base import DataProvider, ProviderError

log = logging.getLogger(__name__)

API = "https://api.upstox.com"
AUTH_DIALOG = f"{API}/v2/login/authorization/dialog"
TOKEN_URL = f"{API}/v2/login/authorization/token"
INSTRUMENTS_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
FEED_AUTH = f"{API}/v3/feed/market-data-feed/authorize"

# our interval -> (V3 unit, interval number)
UNITS = {"1m": ("minutes", 1), "5m": ("minutes", 5), "15m": ("minutes", 15), "30m": ("minutes", 30), "1h": ("hours", 1),
         "1d": ("days", 1), "1wk": ("weeks", 1), "1mo": ("months", 1)}
INDEX_KEYS = {"^NSEI": "NSE_INDEX|Nifty 50", "^NSEBANK": "NSE_INDEX|Nifty Bank", "^INDIAVIX": "NSE_INDEX|India VIX",
              "^BSESN": "BSE_INDEX|SENSEX", "^CNXIT": "NSE_INDEX|Nifty IT"}


class TokenStore:
    """Stores the daily Upstox access token on disk (tokens expire at ~03:30 IST the next day)."""

    def __init__(self, path: Path):
        self.path = path

    def save(self, token: str, user: str | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        now = datetime.now(UTC)
        # 03:30 IST = 22:00 UTC; expire at the next such instant
        exp = now.replace(hour=22, minute=0, second=0, microsecond=0)
        if exp <= now:
            exp += timedelta(days=1)
        self.path.write_text(json.dumps({"access_token": token, "user": user, "saved_at": now.isoformat(), "expires_at": exp.isoformat()}))

    def load(self) -> str | None:
        if not self.path.exists():
            return None
        d = json.loads(self.path.read_text())
        if datetime.fromisoformat(d["expires_at"]) <= datetime.now(UTC):
            return None
        return d["access_token"]

    def info(self) -> dict:
        if not self.path.exists():
            return {"logged_in": False}
        d = json.loads(self.path.read_text())
        return {"logged_in": self.load() is not None, "user": d.get("user"), "expires_at": d.get("expires_at")}


class UpstoxProvider(DataProvider):
    name = "upstox"
    live = True

    def __init__(self, api_key: str | None, api_secret: str | None, redirect_uri: str, token_store: TokenStore,
                 cache_dir: Path, client: httpx.Client | None = None):
        self.api_key, self.api_secret, self.redirect_uri = api_key, api_secret, redirect_uri
        self.tokens = token_store
        self.cache_dir = cache_dir
        self.client = client or httpx.Client(timeout=20)
        self._master: dict[str, str] | None = None

    # ---- auth ----------------------------------------------------------------------------------------
    def login_url(self, state: str = "ta") -> str:
        return f"{AUTH_DIALOG}?{urlencode({'response_type': 'code', 'client_id': self.api_key, 'redirect_uri': self.redirect_uri, 'state': state})}"

    def exchange_code(self, code: str) -> dict:
        r = self.client.post(TOKEN_URL, data={"code": code, "client_id": self.api_key, "client_secret": self.api_secret,
                                              "redirect_uri": self.redirect_uri, "grant_type": "authorization_code"},
                             headers={"Accept": "application/json"})
        if r.status_code != 200:
            raise ProviderError(f"Upstox token exchange failed: HTTP {r.status_code} {r.text[:200]}")
        d = r.json()
        self.tokens.save(d["access_token"], d.get("user_name") or d.get("user_id"))
        return {"user": d.get("user_name") or d.get("user_id")}

    def available(self) -> bool:
        return bool(self.api_key) and self.tokens.load() is not None

    def supports(self, instrument: Instrument, interval: str) -> bool:
        return instrument.currency == "INR"

    def _headers(self) -> dict:
        tok = self.tokens.load()
        if not tok:
            raise ProviderError("Upstox: not logged in (open /auth/upstox/login)")
        return {"Authorization": f"Bearer {tok}", "Accept": "application/json"}

    # ---- instruments ---------------------------------------------------------------------------------
    def master(self) -> dict[str, str]:
        """trading symbol (e.g. RELIANCE.NS / RELIANCE.BO) -> instrument_key, cached daily."""
        if self._master is not None:
            return self._master
        path = self.cache_dir / "upstox" / f"instruments_{date.today():%Y%m%d}.json"
        if path.exists():
            self._master = json.loads(path.read_text())
            return self._master
        r = self.client.get(INSTRUMENTS_URL)
        if r.status_code != 200:
            raise ProviderError(f"Upstox instrument master: HTTP {r.status_code}")
        rows = json.loads(gzip.decompress(r.content))
        m = {}
        for row in rows:
            seg, sym = row.get("segment"), row.get("trading_symbol")
            if seg == "NSE_EQ" and row.get("instrument_type") in ("EQ", "BE", None):
                m[f"{sym}.NS"] = row["instrument_key"]
            elif seg == "BSE_EQ":
                m.setdefault(f"{sym}.BO", row["instrument_key"])
        m.update(INDEX_KEYS)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(m))
        self._master = m
        return m

    def key_for(self, symbol: str) -> str:
        k = self.master().get(symbol)
        if not k:
            raise ProviderError(f"Upstox: no instrument key for {symbol}")
        return k

    # ---- data ------------------------------------------------------------------------------------------
    def _candles(self, url: str) -> pd.DataFrame:
        r = self.client.get(url, headers=self._headers())
        if r.status_code != 200:
            raise ProviderError(f"Upstox candles HTTP {r.status_code}: {r.text[:200]}")
        rows = r.json().get("data", {}).get("candles", [])
        if not rows:
            return pd.DataFrame(columns=["open", "high", "low", "close", "volume"], index=pd.DatetimeIndex([], tz="UTC", name="time"))
        df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume", "oi"][: len(rows[0])])
        df["time"] = pd.to_datetime(df["time"], utc=True)
        df = df.set_index("time").sort_index()
        return df[["open", "high", "low", "close", "volume"]].astype(float)

    def history(self, symbol: str, interval: str, start: datetime | None = None, end: datetime | None = None,
                adjusted: bool = True, instrument: Instrument | None = None) -> History:
        inst = instrument or resolve(symbol)
        key = self.key_for(inst.symbol)
        unit, num = UNITS[interval]
        end_d = (end or datetime.now(UTC)).date()
        default_days = {"minutes": 30, "hours": 90, "days": 365 * 10, "weeks": 365 * 15, "months": 365 * 20}[unit]
        start_d = (start.date() if start else end_d - timedelta(days=default_days))
        q = lambda s: s.replace("|", "%7C").replace(" ", "%20")  # noqa: E731
        df = self._candles(f"{API}/v3/historical-candle/{q(key)}/{unit}/{num}/{end_d:%Y-%m-%d}/{start_d:%Y-%m-%d}")
        if unit in ("minutes", "hours") and end is None:
            intraday = self._candles(f"{API}/v3/historical-candle/intraday/{q(key)}/{unit}/{num}")
            df = pd.concat([df, intraday])
            df = df[~df.index.duplicated(keep="last")].sort_index()
        if df.empty:
            raise ProviderError(f"Upstox: no candles for {inst.symbol} {interval}")
        notes = ["as traded (Upstox candles are not adjusted)"]
        if adjusted:
            notes = ["Upstox candles are as traded; corporate-action adjustment comes from yfinance history"]
        return History(symbol=inst.symbol, interval=interval, df=df, source=self.name, as_of=datetime.now(UTC),
                       adjusted=False, delayed=False, notes=notes)

    def quote(self, symbol: str, instrument: Instrument | None = None) -> Quote:
        inst = instrument or resolve(symbol)
        key = self.key_for(inst.symbol)
        r = self.client.get(f"{API}/v3/market-quote/ltp", params={"instrument_key": key}, headers=self._headers())
        if r.status_code != 200:
            raise ProviderError(f"Upstox LTP HTTP {r.status_code}")
        data = r.json().get("data", {})
        row = next(iter(data.values()), None)
        if not row:
            raise ProviderError("Upstox LTP: empty response")
        ltp, cp = float(row["last_price"]), row.get("cp")
        now = datetime.now(UTC)
        ch = ltp - cp if cp else None
        return Quote(symbol=inst.symbol, price=ltp, prev_close=cp, change=ch, change_pct=ch / cp * 100 if cp else None,
                     volume=row.get("volume"), time=now, source=self.name, delayed=False, as_of=now)

    def search(self, query: str) -> list[dict]:
        q = query.upper()
        try:
            m = self.master()
        except ProviderError:
            return []
        return [{"symbol": s, "longname": s} for s in m if s.startswith(q)][:10]

    def meta(self, symbol: str) -> Instrument:
        return resolve(symbol)

    # ---- Market Data Feed V3 ---------------------------------------------------------------------------
    def feed_url(self) -> str:
        r = self.client.get(FEED_AUTH, headers=self._headers())
        if r.status_code != 200:
            raise ProviderError(f"Upstox feed authorize HTTP {r.status_code}")
        return r.json()["data"]["authorized_redirect_uri"]

    async def stream(self, symbols: list[str]) -> AsyncIterator[Quote]:
        import websockets

        keys = {self.key_for(s): s for s in symbols}
        backoff = 1.0
        while True:
            try:
                url = await asyncio.to_thread(self.feed_url)
                async with websockets.connect(url, max_size=2**22) as ws:
                    await ws.send(json.dumps({"guid": uuid.uuid4().hex, "method": "sub",
                                              "data": {"mode": "full", "instrumentKeys": list(keys)}}).encode())
                    backoff = 1.0
                    async for msg in ws:
                        if isinstance(msg, bytes):
                            for q in decode_feed(msg, keys):
                                yield q
            except ProviderError:
                raise
            except Exception as e:  # reconnect with backoff
                log.warning("Upstox feed disconnected: %s", e)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)


def decode_feed(raw: bytes, keys: dict[str, str]) -> list[Quote]:
    """Decode a Market Data Feed V3 protobuf message into Quotes (ltp, last trade time, cumulative volume)."""
    from upstox_client.feeder.proto import MarketDataFeedV3_pb2 as pb

    fr = pb.FeedResponse()
    fr.ParseFromString(raw)
    now = datetime.now(UTC)
    out = []
    for key, feed in fr.feeds.items():
        ltpc, vol = None, None
        if feed.HasField("ltpc"):
            ltpc = feed.ltpc
        elif feed.HasField("fullFeed"):
            ff = feed.fullFeed
            if ff.HasField("marketFF"):
                ltpc, vol = ff.marketFF.ltpc, ff.marketFF.vtt
            elif ff.HasField("indexFF"):
                ltpc = ff.indexFF.ltpc
        if ltpc is None or not ltpc.ltp:
            continue
        t = datetime.fromtimestamp(ltpc.ltt / 1000, UTC) if ltpc.ltt else now
        cp = ltpc.cp or None
        ch = ltpc.ltp - cp if cp else None
        out.append(Quote(symbol=keys.get(key, key), price=ltpc.ltp, prev_close=cp, change=ch,
                         change_pct=ch / cp * 100 if cp else None, volume=float(vol) if vol else None, time=t,
                         source="upstox", delayed=False, as_of=now))
    return out


