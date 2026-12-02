"""DuckDB store for analysis snapshots, drawings, plan state (taken tranches) and FII/DII flows."""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (symbol VARCHAR, ts TIMESTAMP, score DOUBLE, verdict VARCHAR, payload JSON);
CREATE TABLE IF NOT EXISTS drawings (symbol VARCHAR PRIMARY KEY, payload JSON, updated TIMESTAMP);
CREATE TABLE IF NOT EXISTS plan_state (symbol VARCHAR PRIMARY KEY, payload JSON, updated TIMESTAMP);
CREATE TABLE IF NOT EXISTS flows (day DATE PRIMARY KEY, fii_net DOUBLE, dii_net DOUBLE);
"""


class Store:
    def __init__(self, path: Path | str = ":memory:"):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path))
        self.con.execute(SCHEMA)
        self._lock = threading.Lock()

    def _x(self, sql: str, params: list | None = None):
        with self._lock:
            return self.con.execute(sql, params or [])

    def save_snapshot(self, symbol: str, score: float, verdict: str, payload: dict) -> None:
        self._x("INSERT INTO snapshots VALUES (?, ?, ?, ?, ?)", [symbol, datetime.now(UTC).replace(tzinfo=None), score, verdict, json.dumps(payload)])

    def latest_snapshot(self, symbol: str) -> dict | None:
        r = self._x("SELECT payload FROM snapshots WHERE symbol = ? ORDER BY ts DESC LIMIT 1", [symbol]).fetchone()
        return json.loads(r[0]) if r else None

    def score_history(self, symbol: str, limit: int = 100) -> list[tuple[str, float]]:
        rows = self._x("SELECT ts, score FROM snapshots WHERE symbol = ? ORDER BY ts DESC LIMIT ?", [symbol, limit]).fetchall()
        return [(str(t), s) for t, s in rows]

    def _put(self, table: str, symbol: str, payload) -> None:
        self._x(f"INSERT OR REPLACE INTO {table} VALUES (?, ?, ?)", [symbol, json.dumps(payload), datetime.now(UTC).replace(tzinfo=None)])

    def _get(self, table: str, symbol: str):
        r = self._x(f"SELECT payload FROM {table} WHERE symbol = ?", [symbol]).fetchone()
        return json.loads(r[0]) if r else None

    def put_drawings(self, symbol: str, drawings: list) -> None:
        self._put("drawings", symbol, drawings)

    def get_drawings(self, symbol: str) -> list:
        return self._get("drawings", symbol) or []

    def put_plan_state(self, symbol: str, state: dict) -> None:
        self._put("plan_state", symbol, state)

    def get_plan_state(self, symbol: str) -> dict:
        return self._get("plan_state", symbol) or {}

    def add_flows(self, rows: list[dict]) -> None:
        """rows from backend.data.nse.parse_fiidii (one FII and one DII row per day)."""
        by_day: dict[str, dict] = {}
        for r in rows:
            day = pd.to_datetime(r["date"], format="%d-%b-%Y").date()
            k = "fii_net" if "FII" in r["category"].upper() else "dii_net"
            by_day.setdefault(str(day), {})[k] = r["net"]
        for day, v in by_day.items():
            self._x("INSERT OR REPLACE INTO flows VALUES (?, ?, ?)", [day, v.get("fii_net"), v.get("dii_net")])

    def flows(self) -> pd.DataFrame | None:
        df = self._x("SELECT day, fii_net, dii_net FROM flows ORDER BY day").df()
        return df.set_index("day") if len(df) else None
