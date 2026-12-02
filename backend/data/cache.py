"""Parquet cache per (source, symbol, interval) with a JSON sidecar holding provenance."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pandas as pd


def safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", s)


class ParquetCache:
    def __init__(self, root: Path | str):
        self.root = Path(root)

    def _paths(self, source: str, symbol: str, interval: str) -> tuple[Path, Path]:
        base = self.root / safe_name(source) / f"{safe_name(symbol)}_{interval}"
        return base.with_suffix(".parquet"), base.with_suffix(".json")

    def get(self, source: str, symbol: str, interval: str, max_age_s: float | None = None) -> tuple[pd.DataFrame, dict] | None:
        data, meta = self._paths(source, symbol, interval)
        if not data.exists() or not meta.exists():
            return None
        info = json.loads(meta.read_text())
        if max_age_s is not None and time.time() - info.get("stored_at", 0) > max_age_s:
            return None
        try:
            return pd.read_parquet(data), info
        except Exception:
            return None

    def put(self, source: str, symbol: str, interval: str, df: pd.DataFrame, meta: dict | None = None) -> None:
        data, meta_path = self._paths(source, symbol, interval)
        data.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(data)
        meta_path.write_text(json.dumps({**(meta or {}), "stored_at": time.time()}))
