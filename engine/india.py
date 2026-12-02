"""India extras (SPEC 4.12): delivery % trend, price-band category and circuit proximity, and for F&O stocks the
OI/price quadrant, put-call ratio and highest call/put OI strikes. Inputs come from NSE archive files
(`backend/data/nse.py`); every part degrades to None with a reason when its data is unavailable."""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

INDEX_FO = {"^NSEI": "NIFTY", "^NSEBANK": "BANKNIFTY"}

OIQuadrant = Literal["long build-up", "short build-up", "short covering", "long unwinding"]


class Delivery(BaseModel):
    latest_pct: float
    avg_5d: float
    avg_20d: float
    slope_20d: float  # percentage points per day (linear fit)
    trend: Literal["rising", "falling", "flat"]
    days: int
    as_of: str


class Band(BaseModel):
    band_pct: float | None  # None = no fixed band (F&O stocks use dynamic bands)
    category: str
    upper: float | None
    lower: float | None
    to_upper_pct: float | None
    to_lower_pct: float | None
    near_circuit: bool
    reference_close: float | None = None
    note: str = ""


class FnO(BaseModel):
    underlying: str
    as_of: str
    future_expiry: str | None
    future_close: float | None
    future_change: float | None
    oi: float | None
    oi_change: float | None
    oi_change_pct: float | None
    quadrant: OIQuadrant | None
    options_expiry: str | None
    pcr_oi: float | None
    pcr_oi_all: float | None
    max_call_oi_strike: float | None
    max_put_oi_strike: float | None


class IndiaResult(BaseModel):
    delivery: Delivery | None
    band: Band | None
    fno: FnO | None
    unavailable: list[str] = []


def delivery_trend(dlv: pd.DataFrame | None) -> Delivery | None:
    if dlv is None or dlv.empty or "DELIV_PER" not in dlv:
        return None
    s = dlv["DELIV_PER"].dropna().iloc[-20:]
    if len(s) < 5:
        return None
    slope = float(np.polyfit(np.arange(len(s)), s.to_numpy(float), 1)[0])
    a5, a20 = float(s.iloc[-5:].mean()), float(s.mean())
    tr = "rising" if a5 > a20 * 1.05 and slope > 0 else "falling" if a5 < a20 * 0.95 and slope < 0 else "flat"
    return Delivery(latest_pct=float(s.iloc[-1]), avg_5d=a5, avg_20d=a20, slope_20d=slope, trend=tr, days=len(s),
                    as_of=str(pd.Timestamp(s.index[-1]).date()))


def price_band(symbol: str, bands: pd.DataFrame | None, prev_close: float | None, price: float | None,
               fno: bool = False) -> Band | None:
    if prev_close is None or price is None:
        return None
    pct = None
    if bands is not None:
        rows = bands[bands["Symbol"] == symbol]
        if len(rows):
            row = rows[rows["Series"] == "EQ"].iloc[0] if (rows["Series"] == "EQ").any() else rows.iloc[0]
            pct = None if row["band_pct"] != row["band_pct"] else float(row["band_pct"])
        elif not fno:
            return None
    if pct is None:
        return Band(band_pct=None, category="no fixed band (F&O / dynamic price band)" if fno or bands is not None else "unknown",
                    upper=None, lower=None, to_upper_pct=None, to_lower_pct=None, near_circuit=False)
    up, lo = prev_close * (1 + pct / 100), prev_close * (1 - pct / 100)
    tu, tl = (up / price - 1) * 100, (price / lo - 1) * 100
    note = ""
    if price > up * 1.001 or price < lo * 0.999:
        note = ("price is outside today's band computed from the reference close: the band category may have changed since "
                "this price, or the reference close is not the exchange's previous close")
    return Band(band_pct=pct, category=f"{pct:g}% band", upper=up, lower=lo, to_upper_pct=tu, to_lower_pct=tl,
                near_circuit=min(tu, tl) <= 1.0, reference_close=prev_close, note=note)


def fno_snapshot(underlying: str, fo: pd.DataFrame | None) -> FnO | None:
    """OI/price quadrant from the near-month future and PCR / max-OI strikes from the nearest option expiry."""
    if fo is None:
        return None
    d = fo[fo["TckrSymb"] == underlying]
    if d.empty:
        return None
    trade = d["TradDt"].max()
    fut = d[d["FinInstrmTp"].isin(["STF", "IDF"])].sort_values("XpryDt")
    opt = d[d["FinInstrmTp"].isin(["STO", "IDO"])]
    f_exp = f_close = f_ch = oi = oi_ch = oi_pct = None
    quad = None
    if len(fut):
        nf = fut.iloc[0]
        f_exp = str(pd.Timestamp(nf["XpryDt"]).date())
        f_close = float(nf["ClsPric"])
        f_ch = float(nf["ClsPric"] - nf["PrvsClsgPric"])
        oi = float(fut["OpnIntrst"].sum())
        oi_ch = float(fut["ChngInOpnIntrst"].sum())
        prev = oi - oi_ch
        oi_pct = oi_ch / prev * 100 if prev else None
        if f_ch is not None and oi_ch is not None:
            if f_ch >= 0 and oi_ch >= 0:
                quad = "long build-up"
            elif f_ch < 0 and oi_ch >= 0:
                quad = "short build-up"
            elif f_ch >= 0 and oi_ch < 0:
                quad = "short covering"
            else:
                quad = "long unwinding"
    o_exp = pcr = pcr_all = mc = mp = None
    if len(opt):
        near = opt["XpryDt"].min()
        o = opt[opt["XpryDt"] == near]
        o_exp = str(pd.Timestamp(near).date())
        calls, puts = o[o["OptnTp"] == "CE"], o[o["OptnTp"] == "PE"]
        if calls["OpnIntrst"].sum() > 0:
            pcr = float(puts["OpnIntrst"].sum() / calls["OpnIntrst"].sum())
            mc = float(calls.loc[calls["OpnIntrst"].idxmax(), "StrkPric"])
        if len(puts) and puts["OpnIntrst"].sum() > 0:
            mp = float(puts.loc[puts["OpnIntrst"].idxmax(), "StrkPric"])
        ac, ap = opt[opt["OptnTp"] == "CE"]["OpnIntrst"].sum(), opt[opt["OptnTp"] == "PE"]["OpnIntrst"].sum()
        pcr_all = float(ap / ac) if ac else None
    return FnO(underlying=underlying, as_of=str(pd.Timestamp(trade).date()), future_expiry=f_exp, future_close=f_close,
               future_change=f_ch, oi=oi, oi_change=oi_ch, oi_change_pct=oi_pct, quadrant=quad, options_expiry=o_exp,
               pcr_oi=pcr, pcr_oi_all=pcr_all, max_call_oi_strike=mc, max_put_oi_strike=mp)


def analyze_india(symbol: str, delivery: pd.DataFrame | None = None, fo: pd.DataFrame | None = None,
                  bands: pd.DataFrame | None = None, prev_close: float | None = None, price: float | None = None,
                  fno: bool = False) -> IndiaResult:
    """`symbol` is the canonical instrument (e.g. RELIANCE.NS or ^NSEI)."""
    base = INDEX_FO.get(symbol, symbol.split(".")[0])
    is_index = symbol.startswith("^")
    dl = None if is_index else delivery_trend(delivery)
    bd = None if is_index else price_band(base, bands, prev_close, price, fno)
    fn = fno_snapshot(base, fo)
    missing = []
    if dl is None and not is_index:
        missing.append("delivery %")
    if bd is None and not is_index:
        missing.append("price band")
    if fn is None and (fno or is_index):
        missing.append("F&O data")
    return IndiaResult(delivery=dl, band=bd, fno=fn, unavailable=missing)
