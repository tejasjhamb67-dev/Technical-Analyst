"""Record real yfinance responses into tests/fixtures/yf/ (parquet) for offline replay.

Usage: python scripts/record_fixtures.py [SYMBOL ...]
Never calls Alpha Vantage. Re-run to refresh fixtures; tests do not depend on exact values beyond
what is asserted against the recorded files themselves.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.data.cache import safe_name  # noqa: E402
from backend.data.providers.yfinance_provider import default_fetch, default_search  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "yf"

DAILY = ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "SUZLON.NS", "A2ZINFRA.NS", "RELIANCE.BO", "^NSEI", "^INDIAVIX",
         "^NSEBANK", "^CNXIT", "^CNXENERGY", "^BSESN", "USDINR=X", "BZ=F", "AAPL", "^GSPC", "XLK"]
INTRADAY = {"RELIANCE.NS": ["5m", "1m"], "^NSEI": ["5m"], "AAPL": ["5m"]}
SEARCH = ["reliance", "infosys"]


def record(symbol: str, interval: str, period: str) -> None:
    for attempt in range(4):
        try:
            df = default_fetch(symbol, interval, period=period)
            break
        except Exception as e:  # pragma: no cover - network
            print(f"  retry {symbol} {interval}: {e}")
            time.sleep(2 ** (attempt + 1))
    else:
        print(f"FAILED {symbol} {interval}")
        return
    if df is None or df.empty:
        print(f"EMPTY {symbol} {interval}")
        return
    path = OUT / f"{safe_name(symbol)}_{interval}.parquet"
    df.to_parquet(path)
    print(f"{symbol:12s} {interval:4s} rows={len(df):6d} {df.index[0]} .. {df.index[-1]}")
    time.sleep(0.5)


def main(args: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    daily = args or DAILY
    for s in daily:
        record(s, "1d", "max")
    if not args:
        for s, ints in INTRADAY.items():
            for i in ints:
                record(s, i, "7d" if i == "1m" else "60d")
        hits = {q: default_search(q) for q in SEARCH}
        (OUT / "search.json").write_text(json.dumps(hits, indent=1, default=str))
    (OUT / "RECORDED_AT.txt").write_text(datetime.now(UTC).isoformat() + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
