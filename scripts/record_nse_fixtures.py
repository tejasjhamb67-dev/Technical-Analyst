"""Record NSE archive files, Yahoo earnings dates and Nifty 50 constituent history as offline test fixtures.

Writes to tests/fixtures/nse/ (raw NSE formats filtered to the fixture symbols, keeping the original columns)
and tests/fixtures/yf/ (constituent daily history, 3 years). Never calls Alpha Vantage.
Usage: python scripts/record_nse_fixtures.py
"""

from __future__ import annotations

import io
import json
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.data.cache import safe_name  # noqa: E402
from backend.data.nse import NSEArchives, bhav_url, fo_url, http_fetch, parse_fo, seclist_url  # noqa: E402
from backend.data.providers.yfinance_provider import default_fetch  # noqa: E402

OUT = ROOT / "tests" / "fixtures" / "nse"
YF = ROOT / "tests" / "fixtures" / "yf"
EQ = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "SUZLON", "A2ZINFRA"]
FO = ["RELIANCE", "TCS", "HDFCBANK", "INFY", "NIFTY", "BANKNIFTY"]


def filter_csv(raw: bytes, col: str, keep: list[str]) -> bytes:
    text = raw.decode("utf-8", errors="replace").splitlines()
    header, rows = text[0], text[1:]
    idx = [h.strip() for h in header.split(",")].index(col)
    kept = [r for r in rows if r.split(",")[idx].strip() in keep]
    return ("\n".join([header, *kept]) + "\n").encode()


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    nse = NSEArchives()
    today = date.today()
    days = nse.trading_days(today, 32)
    got = 0
    for d in days:
        raw = http_fetch(bhav_url(d))
        if raw:
            (OUT / f"bhav_{d:%Y%m%d}.csv").write_bytes(filter_csv(raw, "SYMBOL", EQ))
            got += 1
        time.sleep(0.3)
    print("bhavcopies", got, "of", len(days))
    fo_got = 0
    for d in reversed(days):
        raw = http_fetch(fo_url(d))
        if raw:
            df = parse_fo(raw)
            df = df[df["TckrSymb"].isin(FO)]
            buf = io.StringIO()
            df.assign(TradDt=df["TradDt"].dt.strftime("%Y-%m-%d"), XpryDt=df["XpryDt"].dt.strftime("%Y-%m-%d")).to_csv(buf, index=False)
            (OUT / f"fo_{d:%Y%m%d}.csv").write_text(buf.getvalue())
            fo_got += 1
        if fo_got == 2:
            break
    print("fo bhavcopies", fo_got)
    raw = http_fetch(seclist_url(days[-1])) or http_fetch(seclist_url(None))
    if raw:
        bands = pd.read_csv(io.BytesIO(raw))
        sample = pd.concat([bands[bands["Symbol"].str.strip().isin(EQ)], bands.head(40)])
        sample.to_csv(OUT / "sec_list.csv", index=False)
        print("sec_list rows", len(sample))
    fii = http_fetch("https://www.nseindia.com/api/fiidiiTradeReact")
    print("fii/dii", "ok" if fii else "unavailable (blocked)")
    if fii:
        (OUT / "fiidii.json").write_bytes(fii)

    import yfinance as yf

    earn = {}
    for s in ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "AAPL"]:
        try:
            e = yf.Ticker(s).get_earnings_dates(limit=60)
            earn[s] = [pd.Timestamp(t).isoformat() for t in e.index] if e is not None else []
        except Exception as ex:
            print("earnings failed", s, ex)
        time.sleep(0.5)
    (OUT / "earnings_dates.json").write_text(json.dumps(earn, indent=1))
    print("earnings", {k: len(v) for k, v in earn.items()})

    seed = json.loads((ROOT / "engine" / "data" / "instruments.json").read_text())
    n = 0
    for row in seed["india"]:
        if not row.get("nifty50"):
            continue
        sym = row["nse_symbol"] + ".NS"
        path = YF / f"{safe_name(sym)}_1d.parquet"
        if path.exists() and len(pd.read_parquet(path)) > 700:
            continue
        try:
            df = default_fetch(sym, "1d", period="3y")
            if df is not None and len(df):
                df.to_parquet(YF / f"universe_{safe_name(sym)}_1d.parquet")
                n += 1
        except Exception as ex:
            print("constituent failed", sym, ex)
        time.sleep(0.4)
    print("constituents recorded", n)
    (OUT / "RECORDED_AT.txt").write_text(datetime.now(UTC).isoformat() + "\n")


if __name__ == "__main__":
    main()
