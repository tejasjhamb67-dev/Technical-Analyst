"""NSE public data (India extras): delivery %, F&O bhavcopy (OI, PCR), price bands and FII/DII flows.

Sources (all public, no key):
- nsearchives.nseindia.com/products/content/sec_bhavdata_full_DDMMYYYY.csv  security-wise bhavcopy with delivery %
- nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_YYYYMMDD_F_0000.csv.zip  UDiFF F&O bhavcopy
- nsearchives.nseindia.com/content/equities/sec_list_DDMMYYYY.csv  price-band list
- www.nseindia.com/api/fiidiiTradeReact  provisional FII/DII cash flows (needs a cookie warm-up; often
  blocked from data-centre IPs)

NSE data is fragile: every call is wrapped, cached on disk, and failures return None so callers can show
"unavailable" instead of failing. The raw fetch is injectable so tests replay recorded files.
"""

from __future__ import annotations

import io
import json
import logging
import time
import zipfile
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from . import calendar as mcal

log = logging.getLogger(__name__)

ARCHIVES = "https://nsearchives.nseindia.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}

FetchBytes = Callable[[str], bytes | None]


def bhav_url(d: date) -> str:
    return f"{ARCHIVES}/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"


def fo_url(d: date) -> str:
    return f"{ARCHIVES}/content/fo/BhavCopy_NSE_FO_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"


def seclist_url(d: date | None = None) -> str:
    return f"{ARCHIVES}/content/equities/sec_list_{d:%d%m%Y}.csv" if d else f"{ARCHIVES}/content/equities/sec_list.csv"


FIIDII_URL = "https://www.nseindia.com/api/fiidiiTradeReact"


def http_fetch(url: str, timeout: float = 20.0) -> bytes | None:
    """Polite GET with browser headers; warms up cookies for www.nseindia.com API calls."""
    import httpx

    try:
        with httpx.Client(headers=HEADERS, timeout=timeout, follow_redirects=True) as c:
            if "/api/" in url:
                c.get("https://www.nseindia.com/")
                time.sleep(0.5)
            r = c.get(url)
            if r.status_code != 200 or r.content[:15].lower().startswith((b"<!doctype", b"<html")):
                log.info("NSE %s -> HTTP %s", url, r.status_code)
                return None
            return r.content
    except Exception as e:  # network, TLS, proxy
        log.info("NSE fetch failed %s: %s", url, e)
        return None


def parse_bhav(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), skipinitialspace=True)
    df.columns = [c.strip() for c in df.columns]
    for c in ("SERIES", "DATE1", "SYMBOL"):
        df[c] = df[c].astype(str).str.strip()
    for c in ("DELIV_QTY", "DELIV_PER", "TTL_TRD_QNTY", "CLOSE_PRICE", "PREV_CLOSE"):
        df[c] = pd.to_numeric(df[c].astype(str).str.strip().replace({"-": None}), errors="coerce")
    df["date"] = pd.to_datetime(df["DATE1"], format="%d-%b-%Y")
    return df


def parse_fo(raw: bytes) -> pd.DataFrame:
    if raw[:2] == b"PK":
        z = zipfile.ZipFile(io.BytesIO(raw))
        raw = z.read(z.namelist()[0])
    df = pd.read_csv(io.BytesIO(raw))
    df["TradDt"] = pd.to_datetime(df["TradDt"])
    df["XpryDt"] = pd.to_datetime(df["XpryDt"])
    return df


def parse_seclist(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw))
    df.columns = [c.strip() for c in df.columns]
    df["Symbol"] = df["Symbol"].astype(str).str.strip()
    df["Series"] = df["Series"].astype(str).str.strip()
    df["band_pct"] = pd.to_numeric(df["Band"], errors="coerce")  # "No Band" -> NaN
    return df


def parse_fiidii(raw: bytes) -> list[dict]:
    rows = json.loads(raw)
    out = []
    for r in rows:
        out.append({"category": r.get("category", "").strip(), "date": r.get("date"),
                    "buy": float(str(r.get("buyValue", "0")).replace(",", "")),
                    "sell": float(str(r.get("sellValue", "0")).replace(",", "")),
                    "net": float(str(r.get("netValue", "0")).replace(",", ""))})
    return out


class NSEArchives:
    """Cached access to NSE archive files. `fetch(url) -> bytes | None` is injectable for tests."""

    name = "nse"

    def __init__(self, fetch: FetchBytes | None = None, cache_dir: Path | str | None = None):
        self._fetch = fetch or http_fetch
        self.cache_dir = Path(cache_dir) if cache_dir else None

    def _get(self, url: str, cache_key: str | None, max_age_s: float | None = None) -> bytes | None:
        path = self.cache_dir / "nse" / cache_key if (self.cache_dir and cache_key) else None
        if path and path.exists() and (max_age_s is None or time.time() - path.stat().st_mtime < max_age_s):
            return path.read_bytes()
        raw = self._fetch(url)
        if raw is not None and path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        return raw

    def trading_days(self, end: date, n: int) -> list[date]:
        sch = mcal.schedule("XNSE", datetime.combine(end - timedelta(days=int(n * 1.6) + 10), datetime.min.time()),
                            datetime.combine(end, datetime.min.time()))
        return [d.date() for d in sch.index[-n:]]

    def bhavcopy(self, d: date) -> pd.DataFrame | None:
        raw = self._get(bhav_url(d), f"bhav_{d:%Y%m%d}.csv")
        try:
            return parse_bhav(raw) if raw else None
        except Exception as e:
            log.warning("bad bhavcopy %s: %s", d, e)
            return None

    def delivery_history(self, symbol: str, end: date, days: int = 30) -> pd.DataFrame | None:
        """Daily delivery % for an NSE symbol (EQ series) over the last `days` trading days up to `end`."""
        from concurrent.futures import ThreadPoolExecutor

        rows = []
        days_ = self.trading_days(end, days)
        with ThreadPoolExecutor(max_workers=8) as pool:  # ~30 small files: fetch in parallel
            copies = list(pool.map(self.bhavcopy, days_))
        for b in copies:
            if b is None:
                continue
            r = b[(b["SYMBOL"] == symbol) & (b["SERIES"] == "EQ")]
            if len(r):
                rows.append(r.iloc[0][["date", "CLOSE_PRICE", "TTL_TRD_QNTY", "DELIV_QTY", "DELIV_PER"]])
        if not rows:
            return None
        return pd.DataFrame(rows).set_index("date").sort_index()

    def fo_bhavcopy(self, d: date) -> pd.DataFrame | None:
        raw = self._get(fo_url(d), f"fo_{d:%Y%m%d}.csv.zip")
        try:
            return parse_fo(raw) if raw else None
        except Exception as e:
            log.warning("bad F&O bhavcopy %s: %s", d, e)
            return None

    def latest_fo(self, end: date, lookback: int = 6) -> tuple[pd.DataFrame, pd.DataFrame] | None:
        """The latest two available F&O bhavcopies on or before `end` (latest, previous)."""
        got = []
        for d in reversed(self.trading_days(end, lookback)):
            f = self.fo_bhavcopy(d)
            if f is not None:
                got.append(f)
            if len(got) == 2:
                return got[0], got[1]
        return None

    def price_bands(self, d: date | None = None) -> pd.DataFrame | None:
        raw = self._get(seclist_url(d), f"seclist_{d:%Y%m%d}.csv" if d else None, max_age_s=12 * 3600)
        if raw is None and d is not None:
            raw = self._get(seclist_url(None), None)
        try:
            return parse_seclist(raw) if raw else None
        except Exception as e:
            log.warning("bad sec_list: %s", e)
            return None

    def fii_dii(self) -> list[dict] | None:
        raw = self._get(FIIDII_URL, None)
        try:
            return parse_fiidii(raw) if raw else None
        except Exception as e:
            log.warning("bad FII/DII payload: %s", e)
            return None
