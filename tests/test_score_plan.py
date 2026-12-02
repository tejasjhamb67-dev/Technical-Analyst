"""Milestone 7: composite score, analysis orchestrator, plan generator (with property tests) and tracker."""

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from engine import plan as P
from engine.analysis import AnalysisInputs, run_analysis
from engine.levels import Zone
from engine.score import ScoreInputs, compute_score, lerp, load_config, verdict_for
from tests.replay import NSE_FIXTURES, load_daily, load_universe, nse_archives, nse_last_date
from tests.synth import from_closes

BULL = ScoreInputs(weekly_trend="uptrend", weekly_close=120, ma40w=100, ma40w_slope_pct=6, close=120, sma20=115, sma50=110,
                   sma200=100, adx=35, plus_di=30, minus_di=10, rsi=68, rsi_min_20=55, rsi_max_20=75, macd=2, macd_hist=1,
                   macd_hist_prev=0.5, roc_12_1=30, rs_new_high=True, rs_quintile=5, mansfield=15, obv_slope=0.01,
                   price_slope=0.01, cmf=0.2, delivery_trend="rising", bull_patterns=["cup with handle (confirmed)"],
                   support_dist_atr=0.5, support_score=20, index_above_200=True, index_200_slope="rising", breadth_200=75,
                   data_delayed=False)
BEAR = ScoreInputs(weekly_trend="downtrend", weekly_close=80, ma40w=100, ma40w_slope_pct=-6, close=80, sma20=85, sma50=90,
                   sma200=100, adx=35, plus_di=10, minus_di=30, rsi=32, rsi_min_20=22, rsi_max_20=48, macd=-2, macd_hist=-1,
                   macd_hist_prev=-0.5, roc_12_1=-30, rs_new_low=True, rs_quintile=1, mansfield=-15, obv_slope=-0.01,
                   price_slope=0.0, cmf=-0.2, bear_patterns=["head & shoulders top (confirmed)"], resistance_dist_atr=0.4,
                   resistance_score=20, index_above_200=False, index_200_slope="falling", breadth_200=20, data_delayed=False)


# ---------------- score ----------------


def test_lerp_and_bands():
    assert lerp(0, -1, 1) == 0 and lerp(5, -1, 1) == 1 and lerp(None, 0, 1) == 0
    assert verdict_for(60) == "strong bullish" and verdict_for(59.9) == "bullish" and verdict_for(20) == "bullish"
    assert verdict_for(19) == "neutral/range" and verdict_for(-19) == "neutral/range" and verdict_for(-20) == "bearish"
    assert verdict_for(-60) == "strong bearish"


def test_extremes_and_breakdown():
    b = compute_score(BULL)
    assert b.total >= 60 and b.verdict == "strong bullish" and b.confidence == "High"
    assert sum(c.weight for c in b.components) == 100
    assert all(c.contribution == pytest.approx(c.sub_score * c.weight, abs=1e-3) for c in b.components)
    assert b.total == pytest.approx(sum(c.contribution for c in b.components), abs=0.01)
    assert len(b.top_evidence) == 3 and all(c.explain and c.inputs for c in b.components)
    s = compute_score(BEAR)
    assert s.total <= -60 and s.verdict == "strong bearish"


def test_confidence_drops():
    weak = BULL.model_copy(update={"adx": 15, "data_delayed": True, "event_in_window": True})
    r = compute_score(weak)
    assert r.confidence == "Low" and len(r.confidence_reasons) >= 4
    conflict = BULL.model_copy(update={"weekly_trend": "downtrend", "weekly_close": 80, "ma40w_slope_pct": -6})
    assert any("conflict" in x for x in compute_score(conflict).confidence_reasons)


def test_missing_data_degrades():
    r = compute_score(ScoreInputs(close=100, rsi=50))
    assert r.degraded and r.confidence == "Low"
    assert {c.key for c in r.components if not c.available} >= {"primary_trend", "relative_strength", "regime"}


def test_weights_from_config():
    w = dict(load_config()["weights"])
    w["primary_trend"], w["momentum"] = 15, 25
    r = compute_score(BULL, weights=w)
    assert next(c for c in r.components if c.key == "momentum").weight == 25


# ---------------- orchestrator ----------------


def _inputs(symbol="RELIANCE.NS"):
    if symbol == "AAPL":
        return AnalysisInputs(symbol="AAPL", name="Apple", exchange="NASDAQ", currency="USD", timezone="America/New_York",
                              daily=load_daily("AAPL"), benchmark_name="^GSPC", benchmark=load_daily("^GSPC"),
                              sector_name="XLK", sector=load_daily("XLK"))
    nse = nse_archives()
    end = nse_last_date()
    fo = nse.latest_fo(end)
    earn = [pd.Timestamp(t) for t in json.loads((NSE_FIXTURES / "earnings_dates.json").read_text())[symbol]]
    base = symbol.split(".")[0]
    return AnalysisInputs(symbol=symbol, name=base, exchange="NSE", currency="INR", timezone="Asia/Kolkata",
                          daily=load_daily(symbol), benchmark_name="^NSEI", benchmark=load_daily("^NSEI"),
                          vix=load_daily("^INDIAVIX"), universe=load_universe(), usdinr=load_daily("USDINR=X"),
                          brent=load_daily("BZ=F"), delivery=nse.delivery_history(base, end), fo=fo[0] if fo else None,
                          bands=nse.price_bands(None), fno=True, earnings_dates=earn, sources={"delivery": "NSE bhavcopy"})


@pytest.fixture(scope="module")
def reliance():
    return run_analysis(_inputs("RELIANCE.NS"))


def test_analysis_recorded(reliance):
    a = reliance
    assert a.price > 0 and a.atr > 0 and -100 <= a.score.total <= 100
    assert a.levels.support and a.levels.resistance and a.overlays
    assert a.india and a.india.delivery and a.india.fno and a.regime and a.regime.breadth
    assert a.relative_strength.universe_quintile in range(1, 6)
    assert a.sources["prices"].startswith("yfinance @") and a.next_results_date
    assert a.score.confidence in ("High", "Medium", "Low")
    json.loads(a.model_dump_json())  # fully serialisable


def test_analysis_us_and_index():
    a = run_analysis(_inputs("AAPL"))
    assert a.india is None and a.relative_strength.sector.against == "XLK"
    n = run_analysis(AnalysisInputs(symbol="^NSEI", name="Nifty 50", exchange="INDEX", currency="INR", timezone="Asia/Kolkata",
                                    daily=load_daily("^NSEI")))
    assert n.relative_strength is None and any("benchmark" in w for w in n.warnings)


def test_plan_no_trade_has_reasons(reliance):
    p = P.build_plan(reliance, load_daily("RELIANCE.NS"))
    if p.status == "no trade":
        assert p.no_trade_reasons and len(p.scenarios) == 3
    assert len(p.cone) == 3 and p.cone[0].high_1s > reliance.price > p.cone[0].low_1s
    assert any("expiry" in c.event for c in p.calendar)


# ---------------- plan generator (property tests) ----------------


def fake_analysis(price, atr, total, sup_gaps, res_gaps, swing_high_gap):
    def zone(mid, kind):
        return Zone(low=mid - 0.1 * atr, high=mid + 0.1 * atr, mid=mid, score=10, kind=kind, tools=["t"], members=[],
                    distance_pct=0, distance_atr=0, touches=1)

    sup, m = [], price
    for g in sup_gaps:
        m -= g * atr
        if m > 0.2 * atr:
            sup.append(zone(m, "support"))
    res, m = [], price
    for g in res_gaps:
        m += g * atr
        res.append(zone(m, "resistance"))
    comps = [SimpleNamespace(key=k, sub_score=s) for k, s in (("primary_trend", 0.5), ("intermediate_trend", 0.4))]
    score = SimpleNamespace(total=total, verdict=verdict_for(total), confidence="Medium", top_evidence=["a", "b", "c"], components=comps)
    sh = SimpleNamespace(price=price + swing_high_gap * atr)
    return SimpleNamespace(score=score, price=price, atr=atr, levels=SimpleNamespace(support=sup, resistance=res),
                           candles=[], patterns=[], fibonacci=SimpleNamespace(direction="up", levels=[]),
                           structure_daily=SimpleNamespace(last_swing_high=sh), next_results_date=None, currency="INR", india=None)


DAILY = from_closes(100 + np.cumsum(np.random.default_rng(0).normal(0.1, 1.5, 400)) + 50)


@settings(max_examples=300, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(price=st.floats(5, 5000), atr_frac=st.floats(0.005, 0.08), total=st.floats(20, 100),
       sup=st.lists(st.floats(0.2, 6), min_size=0, max_size=4), res=st.lists(st.floats(0.5, 12), min_size=0, max_size=4),
       sh=st.floats(-2, 6), capital=st.floats(10_000, 50_000_000), risk=st.floats(0.25, 2.0),
       hz=st.sampled_from(["Swing", "Positional", "Long-term"]))
def test_plan_properties(price, atr_frac, total, sup, res, sh, capital, risk, hz):
    a = fake_analysis(price, price * atr_frac, total, sup, res, sh)
    p = P.build_plan(a, DAILY, capital=capital, risk_pct=risk, horizon=hz)
    if p.status == "no trade":
        assert p.no_trade_reasons
    if not p.entries:
        return
    assert sum(t.weight for t in p.entries) == pytest.approx(1.0)
    assert sum(x.weight for x in p.exits) == pytest.approx(1.0)
    assert len(p.entries) == 3 and len(p.exits) == 3 and len(p.scenarios) == 3
    assert all(p.stop < t.zone_low for t in p.entries), "stop must be beyond (below) every entry"
    s = p.sizing
    assert s.risk_amount <= capital * risk / 100 + 1e-6, "risk never exceeds r"
    assert s.deployed <= capital + 1e-6, "no leverage"
    assert sum(t.quantity for t in p.entries) == s.shares and all(t.quantity >= 0 for t in p.entries)
    assert s.gap_risk_shares <= max(s.shares, s.gap_risk_shares)
    assert p.exits[0].price > p.entries[0].ref_price and p.exits[1].price >= p.exits[0].price
    assert p.time_stop and p.thesis_stop


def test_plan_rr_rejection():
    # first resistance 3.5 ATR above price: beyond the breakout trigger range, reward ≈ 1.3R with a 2.5×ATR stop
    a = fake_analysis(100, 2, 50, [1.0], [3.5], 1)
    p = P.build_plan(a, DAILY, horizon="Positional")
    assert p.status == "no trade" and any("< 2R" in r for r in p.no_trade_reasons)


def test_plan_low_score_and_heat():
    assert P.build_plan(fake_analysis(100, 2, 5, [1], [5], 1), DAILY).status == "no trade"
    p = P.build_plan(fake_analysis(100, 2, 50, [1], [9], 1), DAILY, risk_pct=2, open_heat_pct=5, max_heat_pct=6)
    assert p.status == "no trade" and "heat" in p.no_trade_reasons[0]


def test_scenario_probabilities_from_backtest():
    stats = P.SetupStats(trades=40, hit_rate=0.55, stop_rate=0.3, source="test")
    p = P.build_plan(fake_analysis(100, 2, 50, [1, 2], [9, 12], 1), DAILY, setup_stats=stats)
    probs = {s.name: s.probability for s in p.scenarios}
    assert probs["Bull"] == 0.55 and probs["Bear"] == 0.3 and probs["Base"] == pytest.approx(0.15)
    assert all(s.sample_size == 40 for s in p.scenarios)


def test_horizon_inference_and_expiry():
    assert P.infer_horizon(0.6, 0.5, 70)[0] == "Long-term"
    assert P.infer_horizon(0.3, 0.3, 40)[0] == "Positional"
    assert P.infer_horizon(-0.1, 0.5, 30)[0] == "Swing"
    from datetime import date

    assert P.nse_monthly_expiry(date(2026, 12, 2)) == date(2026, 12, 29)  # last Tuesday
    assert P.nse_monthly_expiry(date(2027, 3, 1)).weekday() == 1


def test_tracker():
    p = P.build_plan(fake_analysis(100, 2, 50, [1, 2], [9, 12], 1), DAILY, horizon="Positional")
    t1 = p.entries[0]
    st0 = P.track(p, {}, price=(t1.zone_low + t1.zone_high) / 2)
    assert st0.open_quantity == 0 and any(a.kind == "entry_zone" for a in st0.alerts) and "T1" in st0.next_rule
    st1 = P.track(p, {"T1": t1.ref_price}, price=p.exits[0].price + 0.01, score_now=55, score_prev=65)
    assert st1.open_quantity == t1.quantity and st1.unrealised_pnl > 0
    kinds = {a.kind for a in st1.alerts}
    assert {"target", "score_band"} <= kinds
    st2 = P.track(p, {"T1": t1.ref_price}, price=p.stop - 0.01)
    assert any(a.kind == "stop" for a in st2.alerts) and st2.unrealised_pnl < 0
