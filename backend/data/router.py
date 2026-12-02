"""Provider router: picks the best available provider per request and falls back automatically,
logging which source served each response."""

from __future__ import annotations

import logging
from datetime import datetime

from .models import History, Instrument, Quote
from .providers.base import DataProvider, ProviderError
from .resolver import resolve

log = logging.getLogger(__name__)


class DataRouter:
    def __init__(self, providers: list[DataProvider]):
        if not providers:
            raise ValueError("at least one provider is required")
        self.providers = providers
        self.last_source: dict[str, str] = {}

    def _search_fn(self, q: str) -> list[dict]:
        for p in self.providers:
            if p.available():
                hits = p.search(q)
                if hits:
                    return hits
        return []

    def resolve(self, query: str) -> Instrument:
        return resolve(query, search=self._search_fn)

    def _chain(self, inst: Instrument, interval: str) -> list[DataProvider]:
        return [p for p in self.providers if p.available() and p.supports(inst, interval)]

    def history(self, symbol: str, interval: str, start: datetime | None = None, end: datetime | None = None,
                adjusted: bool = True) -> History:
        inst = self.resolve(symbol)
        errors = []
        for p in self._chain(inst, interval):
            try:
                h = p.history(inst.symbol, interval, start=start, end=end, adjusted=adjusted, instrument=inst)
                log.info("history %s %s served by %s", inst.symbol, interval, p.name)
                self.last_source[f"history:{inst.symbol}:{interval}"] = p.name
                if errors:
                    h.notes.append("fallback after: " + "; ".join(errors))
                return h
            except (ProviderError, NotImplementedError) as e:
                errors.append(f"{p.name}: {e}")
        raise ProviderError(f"no provider could serve {inst.symbol} {interval}: {errors}")

    def quote(self, symbol: str) -> Quote:
        inst = self.resolve(symbol)
        errors = []
        for p in self._chain(inst, "1m"):
            try:
                q = p.quote(inst.symbol, instrument=inst)
                log.info("quote %s served by %s", inst.symbol, p.name)
                self.last_source[f"quote:{inst.symbol}"] = p.name
                return q
            except (ProviderError, NotImplementedError) as e:
                errors.append(f"{p.name}: {e}")
        raise ProviderError(f"no provider could quote {inst.symbol}: {errors}")
