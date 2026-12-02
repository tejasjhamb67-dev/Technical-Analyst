import numpy as np
import pandas as pd
import pytest

from backend.data.resample import resample_ohlcv
from engine import candles, divergence, fibonacci, levels, structure, trendlines
from engine.structure import analyze_structure, classify, fractals, zigzag
from tests.replay import load_daily
from tests.synth import from_bars, from_closes, zigzag_path

# ---------------- structure ----------------


def test_zigzag_finds_turning_points():
    pts = [100, 150, 120, 170, 140, 200]
    df = from_closes(zigzag_path(pts, 20))
    sw = zigzag(df, k=2.5)
    kinds = [s.kind for s in sw]
    assert all(a != b for a, b in zip(kinds, kinds[1:], strict=False))  # alternating
    highs = [round(s.price) for s in sw if s.kind == "H"]
    lows = [round(s.price) for s in sw if s.kind == "L"]
    assert 150 <= highs[0] <= 151 and 170 <= highs[1] <= 171
    assert 119 <= lows[-2] <= 120 and 139 <= lows[-1] <= 140


def test_zigzag_no_lookahead():
    df = load_daily("TCS.NS").iloc[-800:]
    full = zigzag(df, 2.5)
    for m in (300, 500, 700):
        part = zigzag(df.iloc[:m], 2.5)
        confirmed = [s for s in full if s.confirmed_index < m]
        assert [(s.index, s.kind) for s in part] == [(s.index, s.kind) for s in confirmed]


def test_classify():
    up = from_closes(zigzag_path([100, 130, 115, 150, 135, 170, 160], 15))
    assert analyze_structure(up).trend == "uptrend"
    dn = from_closes(zigzag_path([170, 140, 155, 120, 135, 100, 110], 15))
    assert analyze_structure(dn).trend == "downtrend"
    assert classify([])[0] == "range"


def test_fractals():
    df = from_closes([1, 2, 3, 4, 3, 2, 1, 2, 3, 4, 5, 6, 5], spread=0.1)
    highs, lows = fractals(df, 3)
    assert 3 in highs and 6 in lows


def test_dominant_leg_and_weekly_k():
    d = load_daily("RELIANCE.NS")
    w = resample_ohlcv(d, "1wk", "Asia/Kolkata")
    sd, sw = analyze_structure(d.iloc[-1000:]), analyze_structure(w.iloc[-300:], "1wk")
    assert sd.k == 2.5 and sw.k == 2.0 and sd.dominant is not None and sd.dominant.size > 0
    assert sd.trend in ("uptrend", "downtrend", "range") and sd.overlays


# ---------------- fibonacci ----------------


def test_fib_math():
    lv = {(x.kind, x.ratio): x.price for x in fibonacci.fib_levels(100, 200)}
    assert lv[("retracement", 0.618)] == pytest.approx(138.2)
    assert lv[("retracement", 0.5)] == pytest.approx(150)
    assert lv[("extension", 1.618)] == pytest.approx(261.8)
    down = {(x.kind, x.ratio): x.price for x in fibonacci.fib_levels(200, 100)}
    assert down[("retracement", 0.382)] == pytest.approx(138.2)
    assert down[("extension", 1.272)] == pytest.approx(72.8)


def test_abcd_and_confluence():
    from engine.structure import Swing

    sw = [Swing(index=0, time=0, price=100, kind="L", confirmed_index=1), Swing(index=5, time=5, price=120, kind="H", confirmed_index=6),
          Swing(index=9, time=9, price=110, kind="L", confirmed_index=10)]
    assert fibonacci.abcd(sw)[0].price == pytest.approx(130)
    leg = structure.Leg(start=sw[0], end=sw[1], end_price=120, end_time=5, direction="up", size=20)
    res = fibonacci.analyze_fibonacci(leg, sw, {"SMA 50": 112.5}, tol=0.2)
    f382 = next(x for x in res.levels if x.ratio == 0.382)  # 120 - 0.382*20 = 112.36
    assert "SMA 50" in f382.confluence


# ---------------- levels ----------------


def test_cluster_and_helpers():
    cs = [levels.Candidate(price=p, tool="swing", label=str(p)) for p in (100, 100.4, 100.9, 105, 105.2)]
    groups = levels.cluster(cs, atr=2.0)
    assert [len(g) for g in groups] == [3, 2]
    assert levels.round_step(1345) == 100 and levels.round_step(3.2) == 0.25
    p = levels.classic_pivots(pd.Series({"high": 110, "low": 90, "close": 100}))
    assert p["P"] == 100 and p["R1"] == 110 and p["S2"] == 80


def test_unfilled_gap():
    bars = [(100, 101, 99, 100)] * 5 + [(105, 106, 104.5, 105.5)] + [(105.5, 107, 104.8, 106)] * 4
    gaps = levels.unfilled_gaps(from_bars(bars), atr=1.0)
    assert gaps and gaps[0][0] == 101 and gaps[0][1] == 104.5


@pytest.mark.parametrize("symbol,tz", [("RELIANCE.NS", "Asia/Kolkata"), ("AAPL", "America/New_York"), ("^NSEI", "Asia/Kolkata")])
def test_levels_on_recorded(symbol, tz):
    d = load_daily(symbol)
    w = resample_ohlcv(d, "1wk", tz)
    sd, sw = analyze_structure(d.iloc[-1500:]), analyze_structure(w.iloc[-400:], "1wk")
    fib = fibonacci.analyze_fibonacci(sd.dominant, sd.swings)
    res = levels.analyze_levels(d, w, sd, sw, {f"Fib {x.ratio}": x.price for x in fib.levels})
    assert 1 <= len(res.support) <= 3 and 1 <= len(res.resistance) <= 3
    assert all(z.mid < res.price for z in res.support) and all(z.mid > res.price for z in res.resistance)
    assert all(z.tools for z in res.support + res.resistance)
    for z in res.all_zones:
        assert z.high - z.low <= 0.5 * res.atr + 1e-9 or z.high - z.low == pytest.approx(0.1 * res.atr)
    assert [z.mid for z in res.support] == sorted([z.mid for z in res.support], reverse=True)
    assert res.overlays and all(o.kind == "zone" for o in res.overlays)


# ---------------- trendlines ----------------


def test_support_trendline_and_break():
    # rising lows on a line y = 100 + 0.5 i touched at bars 10, 30, 50, 70, then a breakdown
    closes = []
    for i in range(90):
        base = 100 + 0.5 * i
        closes.append(base + 6 * abs(np.sin(i * np.pi / 20)))
    closes += [closes[-1] - 8 * k for k in range(1, 6)]
    df = from_closes(closes, spread=0.2)
    hi, lo = fractals(df, 3)
    res = trendlines.analyze_trendlines(df, hi, lo, lookback=200)
    sup = [t for t in res.lines if t.kind == "support"]
    assert sup and sup[0].touches >= 3 and sup[0].status == "broken"
    assert sup[0].slope == pytest.approx(0.5, abs=0.1)


def test_regression_channel_linear():
    df = from_closes(np.linspace(100, 200, 150), spread=0.1)
    ch = trendlines.regression_channel(df, 100)
    assert ch.r2 > 0.999 and ch.sigma < 1e-6 and ch.slope == pytest.approx(100 / 149, rel=1e-6)


# ---------------- candles ----------------


def _names(df):
    return {(s.index, s.name) for s in candles.detect_all(df)}


DOWN = [(110 - i, 110.5 - i, 108.5 - i, 109 - i) for i in range(12)]  # steady decline, bearish bars
UP = [(98 + i, 99.5 + i, 97.5 + i, 99 + i) for i in range(12)]


def test_hammer_and_confirmation():
    bars = DOWN + [(96.5, 97.7, 94.0, 97.5), (97.6, 99.0, 97.4, 98.8)]
    df = from_bars(bars)
    sig = [s for s in candles.detect_all(df) if s.name == "hammer"]
    assert sig and sig[0].index == 12 and sig[0].confirmed is True


def test_bullish_engulfing():
    bars = DOWN + [(98, 98.2, 96.8, 97.0), (96.8, 98.9, 96.6, 98.6)]
    assert (13, "bullish engulfing") in _names(from_bars(bars))


def test_bearish_engulfing_and_shooting_star():
    bars = UP + [(110, 111.2, 109.8, 111.0), (111.2, 111.4, 109.5, 109.7)]
    assert (13, "bearish engulfing") in _names(from_bars(bars))
    bars2 = UP + [(110.0, 113.5, 109.9, 110.6)]
    assert (12, "shooting star") in _names(from_bars(bars2))


def test_morning_star_and_doji():
    bars = DOWN + [(98, 98.1, 95.0, 95.2), (95.0, 95.3, 94.6, 94.9), (95.1, 97.9, 95.0, 97.8)]
    names = _names(from_bars(bars))
    assert (14, "morning star") in names
    bars2 = UP + [(110, 111, 109, 110.05)]
    assert any(n.endswith("doji") for i, n in _names(from_bars(bars2)) if i == 12)


def test_three_white_soldiers():
    bars = DOWN + [(97, 99, 96.9, 98.9), (98.2, 101, 98.1, 100.9), (100.2, 103, 100.1, 102.9)]
    assert (14, "three white soldiers") in _names(from_bars(bars))


def test_candle_level_filter():
    bars = DOWN + [(96.5, 97.7, 94.0, 97.5), (97.6, 99.0, 97.4, 98.8)]
    df = from_bars(bars)
    near, ovs = candles.analyze_candles(df, [(93.5, 94.5, "S1")], lookback=5)
    assert any(s.name == "hammer" and s.near_zone == "S1" for s in near) and ovs
    far, _ = candles.analyze_candles(df, [(150, 151, "R1")], lookback=5)
    assert not any(s.name == "hammer" for s in far)


# ---------------- divergence ----------------


def test_regular_bullish_divergence_synthetic():
    df = from_closes(zigzag_path([120, 100, 112, 98, 110], 12), spread=0.3)
    hi, lo = fractals(df, 3)
    # indicator with a higher low at the second price low
    osc = pd.Series(np.zeros(len(df)), index=df.index)
    osc.iloc[lo[0]], osc.iloc[lo[1]] = -10, -5
    divs = divergence.find_divergences(df, hi, lo, {"OSC": osc})
    assert any(d.kind == "regular bullish" and d.i1 == lo[0] and d.i2 == lo[1] for d in divs)


def test_divergence_on_recorded_runs():
    df = load_daily("HDFCBANK.NS").iloc[-600:]
    hi, lo = fractals(df, 3)
    divs = divergence.find_divergences(df, hi, lo)
    assert all(d.i2 > d.i1 for d in divs)
    assert {d.indicator for d in divs} <= {"RSI", "MACD hist", "OBV"}
    assert len(divergence.divergence_overlays(divs)) == len(divs)


@pytest.mark.parametrize("symbol", ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "^NSEI", "AAPL", "SUZLON.NS"])
def test_full_pipeline_recorded(symbol):
    d = load_daily(symbol).iloc[-1500:]
    sd = analyze_structure(d)
    fib = fibonacci.analyze_fibonacci(sd.dominant, sd.swings)
    lv = levels.analyze_levels(d, None, sd, None, {f"Fib {x.ratio}": x.price for x in fib.levels})
    tl = trendlines.analyze_trendlines(d, sd.fractal_highs, sd.fractal_lows)
    zones = [(z.low, z.high, f"{z.kind} {z.mid:.2f}") for z in lv.support + lv.resistance]
    cs, _ = candles.analyze_candles(d, zones)
    assert tl.channel is not None
    assert all(s.near_zone for s in cs)
