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
        path = FIXTURES / f"universe_{safe_name(symbol)}_{interval}.parquet"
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


# ---------------- NSE archives + universe ----------------

NSE_FIXTURES = Path(__file__).parent / "fixtures" / "nse"


def nse_fixture_fetch(url: str) -> bytes | None:
    import re

    if m := re.search(r"sec_bhavdata_full_(\d{2})(\d{2})(\d{4})", url):
        name = f"bhav_{m[3]}{m[2]}{m[1]}.csv"
    elif m := re.search(r"BhavCopy_NSE_FO_0_0_0_(\d{8})_F", url):
        name = f"fo_{m[1]}.csv"
    elif "sec_list" in url:
        name = "sec_list.csv"
    elif "fiidii" in url:
        name = "fiidii.json"
    else:
        return None
    p = NSE_FIXTURES / name
    return p.read_bytes() if p.exists() else None


def nse_archives():
    from backend.data.nse import NSEArchives

    return NSEArchives(fetch=nse_fixture_fetch)


def nse_last_date():
    import datetime as dt

    days = sorted(p.stem.split("_")[1] for p in NSE_FIXTURES.glob("bhav_*.csv"))
    return dt.datetime.strptime(days[-1], "%Y%m%d").date()


def load_universe() -> dict[str, pd.DataFrame]:
    """Nifty 50 constituents (3y daily) from fixtures, adjusted."""
    from backend.data.providers.yfinance_provider import normalize
    from backend.data.resample import adjust

    out = {}
    for p in FIXTURES.glob("universe_*_1d.parquet"):
        sym = p.stem[len("universe_"): -len("_1d")]
        out[sym] = adjust(normalize(pd.read_parquet(p)))
    for sym in ("RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS"):
        out[sym] = load_daily(sym).iloc[-760:]
    return out
