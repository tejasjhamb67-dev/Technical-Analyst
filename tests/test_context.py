"""Milestone 6: relative strength, regime, India extras, seasonality."""

import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from backend.data.nse import parse_fiidii
from engine import india, regime, seasonality
from engine import relative_strength as rs
from tests.replay import NSE_FIXTURES, load_daily, load_universe, nse_archives, nse_last_date
from tests.synth import from_closes

# ---------------- relative strength ----------------


def test_rs_versus_benchmark_matches_manual():
    s, b = load_daily("RELIANCE.NS")["close"], load_daily("^NSEI")["close"]
    res = rs.analyze_relative_strength("RELIANCE.NS", s, b, "^NSEI")
    v = res.benchmark
    a, bb = rs.align(s, b)
    exp = ((a.iloc[-1] / a.iloc[-127]) / (bb.iloc[-1] / bb.iloc[-127]) - 1) * 100
    assert v.relative["6m"] == pytest.approx(exp)
    ratio = a / bb
    assert v.mansfield == pytest.approx((ratio.iloc[-1] / ratio.iloc[-252:].mean() - 1) * 100)
    assert v.rrg_quadrant in ("leading", "weakening", "lagging", "improving") and len(v.rrg_trail) == 8
    assert 0 <= v.rs_pct_of_52w_range <= 100


def test_rs_synthetic_outperformer():
    n = 400
    bench = from_closes(100 + np.sin(np.arange(n) / 10) * 3)["close"]
    stock = bench * np.linspace(1, 1.6, n)
    v = rs.versus(stock, bench, "bench")
    assert v.rs_new_high and not v.rs_new_low and v.relative["12m"] > 0 and v.mansfield > 0


def test_rrg_quadrants():
    assert rs.quadrant(101, 101) == "leading" and rs.quadrant(101, 99) == "weakening"
    assert rs.quadrant(99, 99) == "lagging" and rs.quadrant(99, 101) == "improving"


def test_universe_quintile():
    uni = {k: v["close"] for k, v in load_universe().items()}
    assert len(uni) >= 45
    bench = load_daily("^NSEI")["close"]
    pct, q, size = rs.universe_rank("TCS.NS", uni["TCS.NS"], bench, {k: v for k, v in uni.items() if k != "TCS.NS"})
    assert size >= 45 and 0 <= pct <= 100 and q == min(5, int(pct // 20) + 1)
    # the strongest name in the universe is in the top quintile
    rel = {k: (v.iloc[-1] / v.iloc[-127]) for k, v in uni.items()}
    best = max(rel, key=rel.get)
    assert rs.universe_rank(best, uni[best], bench, uni)[1] == 5


def test_sector_comparison():
    res = rs.analyze_relative_strength("TCS.NS", load_daily("TCS.NS")["close"], load_daily("^NSEI")["close"], "^NSEI",
                                       load_daily("^CNXIT")["close"], "^CNXIT")
    assert res.sector is not None and res.sector.against == "^CNXIT"


# ---------------- regime ----------------


def test_regime_nifty():
    uni = load_universe()
    r = regime.analyze_regime("^NSEI", load_daily("^NSEI"), load_daily("^INDIAVIX"), uni,
                              usdinr=load_daily("USDINR=X"), brent=load_daily("BZ=F"))
    assert r.index_sma200 and r.sma200_slope in ("rising", "falling", "flat")
    assert 0 <= r.vix_percentile_1y <= 100 and r.vix > 0
    assert r.breadth and r.breadth.constituents >= 45 and 0 <= r.breadth.pct_above_200 <= 100
    assert r.usdinr.direction in ("rising", "falling", "flat") and r.brent is not None
    assert "FII/DII flows" in r.unavailable and r.label in ("risk-on", "neutral", "risk-off") and r.reasons


def test_regime_labels_synthetic():
    up = from_closes(np.linspace(100, 200, 300))
    assert regime.analyze_regime("X", up).label == "risk-on"
    dn = from_closes(np.linspace(200, 100, 300))
    assert regime.analyze_regime("X", dn).label == "risk-off"


def test_breadth_synthetic():
    rising = from_closes(np.linspace(100, 150, 250))
    falling = from_closes(np.linspace(150, 100, 250))
    b = regime.compute_breadth({f"u{i}": rising for i in range(3)} | {f"d{i}": falling for i in range(2)})
    assert b.pct_above_200 == 60 and b.pct_above_50 == 60


def test_flows():
    idx = pd.date_range("2026-01-01", periods=25, freq="B")
    f = pd.DataFrame({"fii_net": np.arange(25.0), "dii_net": -np.ones(25)}, index=idx)
    out = regime.flow_sums(f)
    assert out.fii_net_5d == sum(range(20, 25)) and out.dii_net_20d == -20
    assert regime.flow_sums(None) is None


def test_fiidii_parser():
    payload = json.dumps([{"category": "DII **", "date": "01-Dec-2026", "buyValue": "12,345.6", "sellValue": "10,000",
                           "netValue": "2,345.6"}, {"category": "FII/FPI *", "date": "01-Dec-2026", "buyValue": "9000",
                                                    "sellValue": "11000.5", "netValue": "-2000.5"}]).encode()
    rows = parse_fiidii(payload)
    assert rows[0]["net"] == pytest.approx(2345.6) and rows[1]["net"] == pytest.approx(-2000.5)


# ---------------- India extras (recorded NSE archives) ----------------


def test_delivery_history_and_trend():
    dl = nse_archives().delivery_history("RELIANCE", nse_last_date(), days=30)
    assert dl is not None and len(dl) >= 25
    assert dl["DELIV_PER"].between(0, 100).all()
    t = india.delivery_trend(dl)
    assert t.days == 20 and t.trend in ("rising", "falling", "flat")
    assert t.avg_20d == pytest.approx(dl["DELIV_PER"].iloc[-20:].mean())


def test_fno_snapshot_stock_and_index():
    latest = nse_archives().latest_fo(nse_last_date())
    assert latest is not None
    fo, _prev = latest
    snap = india.fno_snapshot("RELIANCE", fo)
    assert snap.quadrant in ("long build-up", "short build-up", "short covering", "long unwinding")
    if snap.future_change >= 0:
        assert snap.quadrant in ("long build-up", "short covering")
    assert snap.pcr_oi > 0 and snap.max_call_oi_strike > 0 and snap.max_put_oi_strike > 0
    nifty = india.analyze_india("^NSEI", fo=fo)
    assert nifty.fno is not None and nifty.fno.underlying == "NIFTY" and nifty.fno.pcr_oi > 0


def test_fno_quadrant_rules():
    def fo(ch_price, ch_oi):
        return pd.DataFrame([{"TckrSymb": "X", "TradDt": pd.Timestamp("2026-12-01"), "FinInstrmTp": "STF",
                              "XpryDt": pd.Timestamp("2026-12-29"), "ClsPric": 100 + ch_price, "PrvsClsgPric": 100.0,
                              "OpnIntrst": 1000 + ch_oi, "ChngInOpnIntrst": ch_oi, "OptnTp": None, "StrkPric": None}])
    assert india.fno_snapshot("X", fo(1, 10)).quadrant == "long build-up"
    assert india.fno_snapshot("X", fo(-1, 10)).quadrant == "short build-up"
    assert india.fno_snapshot("X", fo(1, -10)).quadrant == "short covering"
    assert india.fno_snapshot("X", fo(-1, -10)).quadrant == "long unwinding"


def test_price_band():
    bands = nse_archives().price_bands(None)
    assert bands is not None and len(bands)
    banded = bands[bands["band_pct"].notna()].iloc[0]
    b = india.price_band(banded["Symbol"], bands, prev_close=100.0, price=104.5)
    assert b.band_pct == banded["band_pct"] and b.upper == pytest.approx(100 * (1 + b.band_pct / 100))
    five = india.price_band("ZZZ", pd.DataFrame({"Symbol": ["ZZZ"], "Series": ["EQ"], "band_pct": [5.0]}), 100.0, 104.5)
    assert five.near_circuit and five.to_upper_pct == pytest.approx((105 / 104.5 - 1) * 100)
    fno = india.price_band("RELIANCE", bands, 1380.0, 1370.0, fno=True)
    assert fno.band_pct is None or fno.band_pct > 0


def test_analyze_india_unavailable():
    r = india.analyze_india("RELIANCE.NS", fno=True)
    assert set(r.unavailable) == {"delivery %", "price band", "F&O data"}


# ---------------- seasonality ----------------


def test_seasonality_recorded():
    close = load_daily("RELIANCE.NS")["close"]
    earn = [pd.Timestamp(t) for t in json.loads((NSE_FIXTURES / "earnings_dates.json").read_text())["RELIANCE.NS"]]
    s = seasonality.analyze_seasonality(close, "Asia/Kolkata", earn)
    assert s.sufficient and s.years >= 10 and len(s.months) == 12
    assert all(m.years >= 10 for m in s.months)
    assert s.results.events >= 10 and s.results.avg_abs_move_pct > 0 and s.results.last_date


def test_seasonality_synthetic_january():
    idx = pd.date_range("2010-01-01", "2021-12-31", freq="B", tz="Asia/Kolkata").tz_convert("UTC")
    # +1%/day in January, flat otherwise
    steps = np.where(idx.tz_convert("Asia/Kolkata").month == 1, 1.01, 1.0)
    close = pd.Series(100 * np.cumprod(steps), index=idx)
    s = seasonality.analyze_seasonality(close, "Asia/Kolkata")
    jan = s.months[0]
    assert jan.hit_rate_pct == 100 and jan.mean_pct > 15
    assert s.months[5].mean_pct == pytest.approx(0, abs=1e-9)


def test_results_reaction_synthetic():
    idx = pd.date_range("2020-01-01", periods=300, freq="B", tz="America/New_York").tz_convert("UTC")  # local-midnight bars
    close = pd.Series(100.0, index=idx)
    close.iloc[100:] = 110.0  # +10% on the session of 'results day' bar 100
    d = pd.Timestamp(idx[100].date()).tz_localize("America/New_York") + pd.Timedelta(hours=8)  # pre-market
    r = seasonality.results_reaction(close, "America/New_York", [d], now=idx[-1])
    assert r.events == 1 and r.avg_move_pct == pytest.approx(10)


def test_last_date_matches_fixtures():
    assert isinstance(nse_last_date(), date)


def test_price_band_outside_flagged():
    b = india.price_band("ZZZ", pd.DataFrame({"Symbol": ["ZZZ"], "Series": ["EQ"], "band_pct": [5.0]}), 100.0, 110.0)
    assert b.note and b.reference_close == 100.0
    assert india.price_band("ZZZ", pd.DataFrame({"Symbol": ["ZZZ"], "Series": ["EQ"], "band_pct": [5.0]}), 100.0, 103.0).note == ""
