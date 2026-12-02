"""Persistent request budgets for rate-limited free APIs (Alpha Vantage 25/day + 5/min, Twelve Data 800/day + 8/min)."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path


class BudgetExceeded(RuntimeError):
    pass


class Budget:
    def __init__(self, name: str, per_day: int, per_minute: int, path: Path | None = None, clock=time.time):
        self.name, self.per_day, self.per_minute = name, per_day, per_minute
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        self._minute: list[float] = []
        self._day, self._count = self._load()

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), UTC).strftime("%Y-%m-%d")

    def _load(self) -> tuple[str, int]:
        if self.path and self.path.exists():
            try:
                d = json.loads(self.path.read_text())
                return d.get("day", self._today()), int(d.get("count", 0))
            except Exception:
                pass
        return self._today(), 0

    def _save(self) -> None:
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"day": self._day, "count": self._count}))

    def remaining(self) -> int:
        with self._lock:
            if self._day != self._today():
                self._day, self._count = self._today(), 0
            return self.per_day - self._count

    def spend(self) -> None:
        """Record one request or raise BudgetExceeded (never sleeps on the daily limit)."""
        with self._lock:
            now = self.clock()
            if self._day != self._today():
                self._day, self._count = self._today(), 0
            if self._count >= self.per_day:
                raise BudgetExceeded(f"{self.name}: daily budget of {self.per_day} requests used")
            self._minute = [t for t in self._minute if now - t < 60]
            if len(self._minute) >= self.per_minute:
                raise BudgetExceeded(f"{self.name}: {self.per_minute} requests/minute limit reached")
            self._minute.append(now)
            self._count += 1
            self._save()
