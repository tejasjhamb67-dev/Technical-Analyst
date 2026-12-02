"""SQLite store (WAL mode) for analysis snapshots, drawings, plan state (taken tranches) and FII/DII flows.

SQLite rather than DuckDB so the API (`make dev`) and the MCP server can use the same file at the same time:
DuckDB allows only one process to open a database file for writing.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (symbol TEXT, ts TEXT, score REAL, verdict TEXT, payload TEXT);
CREATE INDEX IF NOT EXISTS snapshots_sym_ts ON snapshots(symbol, ts);
CREATE TABLE IF NOT EXISTS drawings (symbol TEXT PRIMARY KEY, payload TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS plan_state (symbol TEXT PRIMARY KEY, payload TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS flows (day TEXT PRIMARY KEY, fii_net REAL, dii_net REAL);
"""


class Store:
    def __init__(self, path: Path | str = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        if str(path) != ":memory:":
            self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript(SCHEMA)
        self._lock = threading.Lock()

    def _x(self, sql: str, params: list | tuple = ()):
        with self._lock:
            cur = self.con.execute(sql, params)
            self.con.commit()
            return cur

    @staticmethod
    def _now() -> str:
        return datetime.now(UTC).isoformat()

    def save_snapshot(self, symbol: str, score: float, verdict: str, payload: dict) -> None:
        self._x("INSERT INTO snapshots VALUES (?, ?, ?, ?, ?)", (symbol, self._now(), score, verdict, json.dumps(payload)))

    def latest_snapshot(self, symbol: str) -> dict | None:
        r = self._x("SELECT payload FROM snapshots WHERE symbol = ? ORDER BY ts DESC LIMIT 1", (symbol,)).fetchone()
        return json.loads(r[0]) if r else None

    def score_history(self, symbol: str, limit: int = 100) -> list[tuple[str, float]]:
        rows = self._x("SELECT ts, score FROM snapshots WHERE symbol = ? ORDER BY ts DESC LIMIT ?", (symbol, limit)).fetchall()
        return [(t, s) for t, s in rows]

    def _put(self, table: str, symbol: str, payload) -> None:
        self._x(f"INSERT OR REPLACE INTO {table} VALUES (?, ?, ?)", (symbol, json.dumps(payload), self._now()))

    def _get(self, table: str, symbol: str):
        r = self._x(f"SELECT payload FROM {table} WHERE symbol = ?", (symbol,)).fetchone()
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
            self._x("INSERT OR REPLACE INTO flows VALUES (?, ?, ?)", (day, v.get("fii_net"), v.get("dii_net")))

    def flows(self) -> pd.DataFrame | None:
        with self._lock:
            df = pd.read_sql_query("SELECT day, fii_net, dii_net FROM flows ORDER BY day", self.con)
        if not len(df):
            return None
        df["day"] = pd.to_datetime(df["day"]).dt.date
        return df.set_index("day")
