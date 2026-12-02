"""DataProvider interface (SPEC Section 3)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from datetime import datetime

from ..models import History, Instrument, Quote


class ProviderError(RuntimeError):
    pass


class DataProvider(ABC):
    name: str = "base"
    live: bool = False  # True when quotes are real-time

    def available(self) -> bool:
        return True

    def supports(self, instrument: Instrument, interval: str) -> bool:
        return True

    @abstractmethod
    def search(self, query: str) -> list[dict]: ...

    @abstractmethod
    def history(self, symbol: str, interval: str, start: datetime | None = None, end: datetime | None = None,
                adjusted: bool = True) -> History: ...

    @abstractmethod
    def quote(self, symbol: str) -> Quote: ...

    @abstractmethod
    def meta(self, symbol: str) -> Instrument: ...

    async def stream(self, symbols: list[str]) -> AsyncIterator[Quote]:  # pragma: no cover - overridden
        raise NotImplementedError
        yield  # noqa
