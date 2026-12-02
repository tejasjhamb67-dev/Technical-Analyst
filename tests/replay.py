"""Offline replay of recorded yfinance fixtures (tests only)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from backend.data.cache import safe_name
from backend.data.providers.yfinance_provider import YFinanceProvider

FIXTURES = Path(__file__).parent / "fixtures" / "yf"


def fixture_fetch(symbol: str, interval: str, period=None, start=None, end=None) -> pd.DataFrame:
    path = FIXTURES / f"{safe_name(symbol)}_{interval}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"no fixture for {symbol} {interval}")
    df = pd.read_parquet(path)
    if start is not None:
        df = df[df.index >= pd.Timestamp(start).tz_localize(df.index.tz) if pd.Timestamp(start).tzinfo is None else df.index >= pd.Timestamp(start)]
    if end is not None:
        df = df[df.index < pd.Timestamp(end).tz_localize(df.index.tz) if pd.Timestamp(end).tzinfo is None else df.index < pd.Timestamp(end)]
    return df


def fixture_search(query: str) -> list[dict]:
    hits = json.loads((FIXTURES / "search.json").read_text())
    return hits.get(query.lower(), [])


def replay_provider() -> YFinanceProvider:
    return YFinanceProvider(fetch=fixture_fetch, search_fn=fixture_search, cache=None, retries=1)


def load_daily(symbol: str, adjusted: bool = True) -> pd.DataFrame:
    return replay_provider().history(symbol, "1d", adjusted=adjusted).df
