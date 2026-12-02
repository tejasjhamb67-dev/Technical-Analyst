"""Alpha Vantage provider: fallback daily history and NEWS_SENTIMENT (context only). Free key = 25 requests/day and
5/minute, enforced by a persistent budget; the router only reaches it after yfinance fails. Never used by tests
or scripts against the real network."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pandas as pd

from ..models import History, Instrument, Quote
from ..resolver import resolve
from .base import DataProvider, ProviderError
from .budget import Budget, BudgetExceeded

API = "https://www.alphavantage.co/query"


class AlphaVantageProvider(DataProvider):
    name = "alphavantage"

    def __init__(self, api_key: str | None, budget: Budget, client: httpx.Client | None = None):
        self.api_key, self.budget = api_key, budget
        self.client = client or httpx.Client(timeout=20)

    def available(self) -> bool:
        return bool(self.api_key) and self.budget.remaining() > 0

    def supports(self, instrument: Instrument, interval: str) -> bool:
        return interval in ("1d", "1wk", "1mo")

    def _get(self, **params) -> dict:
        try:
            self.budget.spend()
        except BudgetExceeded as e:
            raise ProviderError(str(e)) from e
        r = self.client.get(API, params={**params, "apikey": self.api_key})
        if r.status_code != 200:
            raise ProviderError(f"Alpha Vantage HTTP {r.status_code}")
        d = r.json()
        if "Note" in d or "Information" in d or "Error Message" in d:
            raise ProviderError(f"Alpha Vantage: {d.get('Note') or d.get('Information') or d.get('Error Message')}")
        return d

    @staticmethod
    def av_symbol(inst: Instrument) -> str:
        if inst.symbol.endswith(".NS"):
            return inst.symbol[:-3] + ".NSE"
        if inst.symbol.endswith(".BO"):
            return inst.symbol[:-3] + ".BSE"
        return inst.symbol

    def history(self, symbol: str, interval: str, start=None, end=None, adjusted: bool = True,
                instrument: Instrument | None = None) -> History:
        inst = instrument or resolve(symbol)
        d = self._get(function="TIME_SERIES_DAILY", symbol=self.av_symbol(inst), outputsize="full")
        ts = d.get("Time Series (Daily)") or {}
        if not ts:
            raise ProviderError("Alpha Vantage: empty series")
        df = pd.DataFrame.from_dict(ts, orient="index").astype(float)
        df.columns = ["open", "high", "low", "close", "volume"]
        df.index = pd.DatetimeIndex(pd.to_datetime(df.index)).tz_localize(inst.timezone).tz_convert("UTC")
        df.index.name = "time"
        df = df.sort_index()
        return History(symbol=inst.symbol, interval="1d", df=df, source=self.name, as_of=datetime.now(UTC), adjusted=False,
                       delayed=True, notes=["unadjusted daily series (free endpoint)"])

    def quote(self, symbol: str, instrument: Instrument | None = None) -> Quote:
        inst = instrument or resolve(symbol)
        q = self._get(function="GLOBAL_QUOTE", symbol=self.av_symbol(inst)).get("Global Quote", {})
        if not q:
            raise ProviderError("Alpha Vantage: empty quote")
        now = datetime.now(UTC)
        price, prev = float(q["05. price"]), float(q["08. previous close"])
        return Quote(symbol=inst.symbol, price=price, prev_close=prev, change=price - prev, change_pct=(price / prev - 1) * 100,
                     volume=float(q.get("06. volume", 0)), time=now, source=self.name, delayed=True, as_of=now)

    def news_sentiment(self, symbol: str) -> dict:
        inst = resolve(symbol)
        d = self._get(function="NEWS_SENTIMENT", tickers=self.av_symbol(inst).split(".")[0], limit="20")
        feed = d.get("feed", [])
        scores = []
        for item in feed:
            for t in item.get("ticker_sentiment", []):
                scores.append(float(t.get("ticker_sentiment_score", 0)))
        return {"articles": len(feed), "avg_sentiment": sum(scores) / len(scores) if scores else None,
                "label": d.get("sentiment_score_definition"),
                "headlines": [{"title": i.get("title"), "source": i.get("source"), "time": i.get("time_published"),
                               "sentiment": i.get("overall_sentiment_label")} for i in feed[:10]]}

    def search(self, query: str) -> list[dict]:
        return []

    def meta(self, symbol: str) -> Instrument:
        return resolve(symbol)
