"""Build web/universe.json: the Nifty Total Market constituents grouped into the Markets-home sectors.

Source: NSE's official index constituent CSV (Company Name, Industry, Symbol, Series, ISIN). niftyindices.com publishes
the same file; it refuses automated clients, so this reads the identical copy on nsearchives.nseindia.com, or a local
copy given as the first argument. NSE's "Industry" column is the macro-sector level; a few of them are split
(Financial Services, Automobile) into the finer navigator sectors with the rules below (see DECISIONS.md).

Usage: python scripts/build_universe.py [path/to/ind_niftytotalmarket_list.csv]
"""

from __future__ import annotations

import csv
import io
import json
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

URL = "https://nsearchives.nseindia.com/content/indices/ind_niftytotalmarket_list.csv"
OUT = Path(__file__).resolve().parent.parent / "web" / "universe.json"

PSU_BANKS = {"SBIN", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "INDIANB", "BANKINDIA", "IOB", "UCOBANK", "CENTRALBK",
             "MAHABANK", "PSB"}
PRIVATE_BANKS = {"AUBANK", "AXISBANK", "BANDHANBNK", "CSBBANK", "CUB", "DCBBANK", "EQUITASBNK", "FEDERALBNK", "HDFCBANK",
                 "ICICIBANK", "IDBI", "IDFCFIRSTB", "INDUSINDBK", "J&KBANK", "JSFB", "KTKBANK", "KARURVYSYA", "KOTAKBANK",
                 "RBLBANK", "SOUTHBANK", "TMB", "UJJIVANSFB", "YESBANK", "ESAFSFB", "SURYODAY", "UTKARSHBNK"}
INSURANCE = {"CANHLIFE", "GICRE", "HDFCLIFE", "ICICILIFE", "ICICIPRULI", "ICICIGI", "LICI", "MFSL", "NIVABUPA", "SBILIFE",
             "STARHEALTH", "NIACL", "POLICYBZR", "GODIGIT"}
CAPITAL_MARKETS = {"360ONE", "ABSLAMC", "ANANDRATHI", "ANGELONE", "BSE", "GROWW", "CRISIL", "CRAMC", "CDSL", "CHOICEIN",
                   "CAMS", "HDFCAMC", "ICICIAMC", "IIFLCAPS", "IEX", "JMFINANCIL", "KFINTECH", "MOTILALOFS", "MCX",
                   "NAM-INDIA", "NUVAMA", "SHAREINDIA", "UTIAMC", "EDELWEISS", "ICRA", "CARERATING"}
PAYMENTS_TECH = {"PAYTM", "PINELABS"}
AUTO_OEMS = {"ATHERENERG", "BAJAJ-AUTO", "EICHERMOT", "FORCEMOT", "HEROMOTOCO", "HYUNDAI", "M&M", "MARUTI", "OLAELEC",
             "OLECTRA", "TVSMOTOR", "TMPV", "TMCV", "TATAMOTORS", "ASHOKLEY", "ESCORTS", "SMLMAH"}

INDUSTRY_TO_SECTOR = {
    "Capital Goods": "Capital Goods",
    "Healthcare": "Pharma & Healthcare",
    "Chemicals": "Chemicals",
    "Fast Moving Consumer Goods": "FMCG",
    "Consumer Services": "Consumer Services",
    "Information Technology": "IT & Tech",
    "Consumer Durables": "Consumer Durables",
    "Metals & Mining": "Metals & Mining",
    "Services": "Logistics & Business Services",
    "Construction": "Construction & Infra",
    "Power": "Power & Utilities",
    "Utilities": "Power & Utilities",
    "Realty": "Realty",
    "Oil Gas & Consumable Fuels": "Oil, Gas & Fuels",
    "Construction Materials": "Cement & Building Materials",
    "Textiles": "Textiles",
    "Telecommunication": "Telecom",
    "Media Entertainment & Publication": "Media & Entertainment",
    "Diversified": "Diversified",
    "Forest Materials": "Diversified",
}

# Display order on the Markets home.
SECTORS = ["Banks – Private", "Banks – PSU", "NBFC & Housing Finance", "Insurance", "Capital Markets", "Automobile",
           "Auto Components", "IT & Tech", "FMCG", "Pharma & Healthcare", "Metals & Mining", "Oil, Gas & Fuels",
           "Power & Utilities", "Capital Goods", "Construction & Infra", "Cement & Building Materials", "Chemicals",
           "Consumer Durables", "Realty", "Telecom", "Media & Entertainment", "Textiles", "Consumer Services",
           "Logistics & Business Services", "Diversified"]


def sector_of(symbol: str, industry: str) -> str:
    if industry == "Financial Services":
        if symbol in PSU_BANKS:
            return "Banks – PSU"
        if symbol in PRIVATE_BANKS:
            return "Banks – Private"
        if symbol in INSURANCE:
            return "Insurance"
        if symbol in CAPITAL_MARKETS:
            return "Capital Markets"
        if symbol in PAYMENTS_TECH:
            return "IT & Tech"
        return "NBFC & Housing Finance"
    if industry == "Automobile and Auto Components":
        return "Automobile" if symbol in AUTO_OEMS else "Auto Components"
    return INDUSTRY_TO_SECTOR.get(industry, "Diversified")


def build(text: str, source: str) -> dict:
    rows = [r for r in csv.DictReader(io.StringIO(text)) if r.get("Symbol")]
    stocks = [{"s": r["Symbol"].strip(), "n": r["Company Name"].strip().removesuffix(".").strip(),
               "sec": sector_of(r["Symbol"].strip(), r["Industry"].strip()), "ind": r["Industry"].strip()} for r in rows]
    stocks.sort(key=lambda x: x["n"].lower())
    used = {x["sec"] for x in stocks}
    return {"index": "Nifty Total Market", "source": source, "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "count": len(stocks), "sectors": [s for s in SECTORS if s in used], "stocks": stocks}


def main() -> None:
    if len(sys.argv) > 1:
        text, source = Path(sys.argv[1]).read_text(encoding="utf-8"), f"NSE index constituents CSV ({Path(sys.argv[1]).name})"
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0"})
        text, source = urllib.request.urlopen(req, timeout=30).read().decode("utf-8"), f"NSE index constituents CSV ({URL})"
    out = build(text, source)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT} ({out['count']} stocks, {len(out['sectors'])} sectors)")


if __name__ == "__main__":
    main()
