"""Symbol resolver: free text ("reliance", "RELIANCE", "500325", "AAPL", "TCS.BO") -> canonical Instrument.

Resolution order: exact symbol/suffix rules -> BSE code -> seed list name/ticker match -> live provider
search (if a search function is supplied). The seed list lives in engine/data/instruments.json.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from functools import lru_cache
from importlib import resources

from .models import Instrument

SearchFn = Callable[[str], list[dict]]

IN_TZ, US_TZ = "Asia/Kolkata", "America/New_York"
NIFTY, SP500 = "^NSEI", "^GSPC"


@lru_cache
def _seed() -> dict:
    return json.loads(resources.files("engine").joinpath("data/instruments.json").read_text())


def _india(row: dict, exchange: str = "NSE") -> Instrument:
    suffix = ".NS" if exchange == "NSE" else ".BO"
    return Instrument(
        symbol=row["nse_symbol"] + suffix,
        name=row["name"],
        exchange=exchange,
        currency="INR",
        timezone=IN_TZ,
        calendar="XNSE",
        sector=row.get("sector"),
        benchmark=NIFTY if exchange == "NSE" else "^BSESN",
        sector_index=row.get("sector_index"),
        nse_symbol=row["nse_symbol"],
        bse_code=row.get("bse_code"),
        fno=row.get("fno", False),
    )


def _index(row: dict) -> Instrument:
    region = row.get("region")
    kind = {"FX": "fx", "COMMODITY": "commodity"}.get(row["exchange"], "index")
    if region == "IN":
        tz, cal, ccy, bm = IN_TZ, "XNSE", "INR", None if row["symbol"] == NIFTY else NIFTY
    elif region == "US":
        tz, cal, ccy, bm = US_TZ, "NYSE", "USD", None if row["symbol"] == SP500 else SP500
    else:
        tz, cal, ccy, bm = "UTC", "24x5", "INR" if "INR" in row["symbol"] else "USD", None
    return Instrument(symbol=row["symbol"], name=row["name"], exchange=row["exchange"], kind=kind, currency=ccy,
                      timezone=tz, calendar=cal, benchmark=bm)


def _us(row: dict) -> Instrument:
    return Instrument(symbol=row["symbol"], name=row["name"], exchange=row["exchange"], currency="USD", timezone=US_TZ,
                      calendar="NYSE", sector=row.get("sector"), benchmark=SP500, sector_index=row.get("sector_index"))


def _from_search(hit: dict) -> Instrument | None:
    sym = hit.get("symbol")
    if not sym:
        return None
    name = hit.get("longname") or hit.get("shortname") or sym
    qtype = (hit.get("quoteType") or "").upper()
    if sym.endswith((".NS", ".BO")):
        exch = "NSE" if sym.endswith(".NS") else "BSE"
        return Instrument(symbol=sym, name=name, exchange=exch, currency="INR", timezone=IN_TZ, calendar="XNSE",
                          sector=hit.get("sector") or hit.get("sectorDisp"), industry=hit.get("industry"),
                          benchmark=NIFTY if exch == "NSE" else "^BSESN", nse_symbol=sym[:-3])
    if sym.startswith("^"):
        return Instrument(symbol=sym, name=name, exchange="INDEX", kind="index", currency="USD", timezone=US_TZ, calendar="NYSE")
    if "." in sym:  # other foreign listings are out of scope
        return None
    kind = "etf" if qtype == "ETF" else "equity"
    return Instrument(symbol=sym, name=name, exchange=hit.get("exchDisp") or hit.get("exchange") or "US", kind=kind,
                      currency="USD", timezone=US_TZ, calendar="NYSE", sector=hit.get("sector") or hit.get("sectorDisp"),
                      industry=hit.get("industry"), benchmark=SP500)


def candidates(query: str, limit: int = 10) -> list[Instrument]:
    """Offline matches from the seed list, best first."""
    q = query.strip()
    if not q:
        return []
    qu = q.upper()
    seed = _seed()
    scored: list[tuple[int, Instrument]] = []
    for row in seed["india"]:
        sym, name = row["nse_symbol"], row["name"].upper()
        if qu in (sym, row.get("bse_code")):
            scored.append((0, _india(row)))
        elif sym.startswith(qu) or name.startswith(qu):
            scored.append((1, _india(row)))
        elif qu in name:
            scored.append((2, _india(row)))
    for row in seed["indices"]:
        if qu == row["symbol"].upper():
            scored.append((0, _index(row)))
        elif qu in row["name"].upper() or qu in row["symbol"].upper():
            scored.append((2, _index(row)))
    for row in seed["us"]:
        if qu == row["symbol"]:
            scored.append((0, _us(row)))
        elif row["symbol"].startswith(qu) or row["name"].upper().startswith(qu):
            scored.append((1, _us(row)))
    scored.sort(key=lambda t: t[0])
    seen, out = set(), []
    for _, inst in scored:
        if inst.symbol not in seen:
            seen.add(inst.symbol)
            out.append(inst)
    return out[:limit]


def resolve(query: str, search: SearchFn | None = None) -> Instrument:
    """Resolve free text to one canonical Instrument. Raises LookupError if nothing matches."""
    q = query.strip()
    if not q:
        raise LookupError("empty query")
    qu = q.upper()
    seed = _seed()
    by_nse = {r["nse_symbol"]: r for r in seed["india"]}
    by_bse = {r["bse_code"]: r for r in seed["india"] if r.get("bse_code")}

    m = re.fullmatch(r"(.+)\.(NS|BO)", qu)
    if m:
        base, sfx = m.groups()
        exch = "NSE" if sfx == "NS" else "BSE"
        if base in by_nse:
            return _india(by_nse[base], exch)
        if base.isdigit() and base in by_bse:
            return _india(by_bse[base], "BSE")
    if qu.isdigit() and qu in by_bse:  # BSE scrip code
        return _india(by_bse[qu], "BSE")
    if qu in by_nse:
        return _india(by_nse[qu])
    for row in seed["indices"]:
        if qu == row["symbol"].upper():
            return _index(row)
    for row in seed["us"]:
        if qu == row["symbol"]:
            return _us(row)
    for row in seed.get("us_etfs", []):
        if qu == row["symbol"]:
            return _us(row).model_copy(update={"kind": "etf", "benchmark": None if qu == "SPY" else SP500})

    offline = candidates(q, limit=1)
    if offline and offline[0].symbol.upper().split(".")[0] != qu:
        # fuzzy name match (e.g. "reliance") — accept the best seed hit
        return offline[0]
    if search is not None:
        for hit in search(q):
            inst = _from_search(hit)
            if inst is not None:
                return inst
    if offline:
        return offline[0]
    if m:  # unknown but well-formed Indian ticker
        base, sfx = m.groups()
        exch = "NSE" if sfx == "NS" else "BSE"
        return Instrument(symbol=qu, name=base, exchange=exch, currency="INR", timezone=IN_TZ, calendar="XNSE",
                          benchmark=NIFTY if exch == "NSE" else "^BSESN", nse_symbol=base if exch == "NSE" else None)
    raise LookupError(f"could not resolve {query!r}")
