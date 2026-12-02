"""Streaming hub: one feed task per symbol fans out ticks, candle updates and re-computed signals to WebSocket
clients. Uses the Upstox V3 feed when logged in (tick-by-tick), otherwise polls yfinance every 15 s while the
market is open (labelled "delayed")."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime

from ..data import calendar as mcal
from ..data.models import Quote
from ..data.providers.base import ProviderError
from .candles import Candle, CandleBuilder

log = logging.getLogger(__name__)

StreamFactory = Callable[[str], AsyncIterator[Quote]]


class SymbolFeed:
    def __init__(self, hub: Hub, symbol: str, intervals: list[str]):
        self.hub, self.symbol, self.intervals = hub, symbol, intervals
        self.clients: set = set()
        self.task: asyncio.Task | None = None
        self.last_quote: Quote | None = None


class Hub:
    def __init__(self, workspace, stream_factory: StreamFactory | None = None, poll_s: float = 15.0, heartbeat_s: float = 30.0):
        self.ws = workspace
        self.poll_s, self.heartbeat_s = poll_s, heartbeat_s
        self.stream_factory = stream_factory or self._default_stream
        self.feeds: dict[str, SymbolFeed] = {}

    async def _default_stream(self, symbol: str) -> AsyncIterator[Quote]:
        inst = self.ws.resolve(symbol)
        if inst.currency == "INR" and self.ws.upstox.available():
            async for q in self.ws.upstox.stream([inst.symbol]):
                yield q
            return
        while True:
            if mcal.market_status(inst.calendar) == "open":
                try:
                    yield await asyncio.to_thread(self.ws.quote, inst.symbol)
                except ProviderError as e:
                    log.warning("poll failed %s: %s", inst.symbol, e)
                await asyncio.sleep(self.poll_s)
            else:
                yield None  # market closed: heartbeat
                await asyncio.sleep(self.heartbeat_s)

    async def subscribe(self, symbol: str, client, intervals: list[str]) -> SymbolFeed:
        feed = self.feeds.get(symbol)
        if feed is None:
            feed = SymbolFeed(self, symbol, intervals)
            self.feeds[symbol] = feed
        feed.clients.add(client)
        if feed.task is None or feed.task.done():
            feed.task = asyncio.create_task(self._run(feed))
        return feed

    async def unsubscribe(self, symbol: str, client) -> None:
        feed = self.feeds.get(symbol)
        if not feed:
            return
        feed.clients.discard(client)
        if not feed.clients and feed.task:
            feed.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await feed.task
            self.feeds.pop(symbol, None)

    async def broadcast(self, feed: SymbolFeed, msg: dict) -> None:
        dead = []
        for c in list(feed.clients):
            try:
                await c.send_json(msg)
            except Exception:
                dead.append(c)
        for c in dead:
            feed.clients.discard(c)

    async def _run(self, feed: SymbolFeed) -> None:
        inst = self.ws.resolve(feed.symbol)
        session = mcal.SESSION.get(inst.calendar, {}).get("open", "09:30")
        builder = CandleBuilder(feed.intervals, inst.timezone, session)
        # seed from the latest provider bars so live candles continue them
        for iv in feed.intervals:
            try:
                h = await asyncio.to_thread(self.ws.history, inst.symbol, iv)
                last = h.df.iloc[-1]
                builder.seed(iv, Candle(iv, int(h.df.index[-1].timestamp()), float(last["open"]), float(last["high"]),
                                        float(last["low"]), float(last["close"]), float(last["volume"])))
            except Exception as e:
                log.info("seed %s %s failed: %s", inst.symbol, iv, e)
        async for q in self.stream_factory(inst.symbol):
            if not feed.clients:
                break
            if q is None:
                await self.broadcast(feed, {"type": "status", "symbol": inst.symbol, "market": "closed",
                                            "time": datetime.now(UTC).isoformat()})
                continue
            feed.last_quote = q
            await self.broadcast(feed, {"type": "tick", "symbol": inst.symbol, "quote": q.model_dump(mode="json"),
                                        "status": "live" if not q.delayed else "delayed"})
            updates = builder.on_tick(q.time, q.price, day_volume=q.volume if q.source == "upstox" else None)
            closed_any = False
            for candle, closed in updates:
                await self.broadcast(feed, {"type": "candle", "symbol": inst.symbol, "closed": closed, "candle": candle.as_dict(),
                                            "source": q.source})
                closed_any |= closed
            await self.broadcast(feed, {"type": "light", "symbol": inst.symbol, **(await asyncio.to_thread(self.light, inst.symbol, q.price))})
            if closed_any:
                try:
                    a, _ = await asyncio.to_thread(self.ws.analyze, inst.symbol, None, 0)
                    await self.broadcast(feed, {"type": "analysis", "symbol": inst.symbol, "score": a.score.total,
                                                "verdict": a.score.verdict, "confidence": a.score.confidence, "as_of": a.as_of})
                except Exception as e:
                    log.warning("re-analysis failed %s: %s", inst.symbol, e)

    def light(self, symbol: str, price: float) -> dict:
        """Cheap per-tick update: distance to each level zone and the plan tracker state (from the cached analysis)."""
        try:
            a, _ = self.ws.analyze(symbol, None, max_age_s=3600)
        except Exception:
            return {}
        atr = a.atr or 1.0
        zones = [{"kind": z.kind, "low": z.low, "high": z.high, "distance_pct": (z.mid / price - 1) * 100,
                  "distance_atr": (z.mid - price) / atr} for z in a.levels.support + a.levels.resistance]
        out = {"price": price, "zones": zones}
        try:
            p, _ = self.ws.plan(symbol)
            if p.entries:
                out["tracker"] = self.ws.tracker(symbol, p, price).model_dump()
        except Exception as e:
            log.info("tracker unavailable: %s", e)
        return out
