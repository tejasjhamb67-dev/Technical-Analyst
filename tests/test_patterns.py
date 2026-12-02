import numpy as np
import pandas as pd
import pytest

from engine import patterns as P
from tests.replay import load_daily
from tests.synth import from_bars, from_closes, zigzag_path


def _find(df, key, **kw):
    res = P.detect_patterns(df, include_inactive=True, **kw)
    return [p for p in res.patterns if p.key == key]


def _with_volume_spike(df, i, mult=3.0):
    df = df.copy()
    df.iloc[i, df.columns.get_loc("volume")] = df["volume"].iloc[0] * mult
    return df


def _lead(n=60, level=None, start=100.0):
    """A quiet lead-in so ATR/volume averages are warmed up."""
    return list(start + 1.5 * np.sin(np.arange(n) / 3)) if level is None else [level] * n


def test_bulkowski_table_ranks():
    t = P.bulkowski()
    assert t["head_and_shoulders_top"]["bearish"]["failure_rate_pct"] > 0
    bull_ranks = sorted(v["bullish"]["performance_rank"] for v in t.values() if "bullish" in v)
    assert bull_ranks == list(range(1, len(bull_ranks) + 1))
    assert all(v[s]["approximate"] for v in t.values() for s in v)


def test_double_bottom_confirmed_with_volume():
    closes = _lead(60, start=130) + list(zigzag_path([130, 100, 120, 100.5, 123, 141], 12))
    df = from_closes(closes, spread=0.5)
    brk = next(i for i in range(len(df)) if i > 100 and df.close.iloc[i] > 120.5)
    df = _with_volume_spike(df, brk)
    found = _find(df, "double_bottom")
    assert found, "double bottom not detected"
    p = found[-1]
    assert p.direction == "bullish" and p.status in ("confirmed", "target hit")
    assert p.breakout_level == pytest.approx(120.5, abs=1.0)
    assert p.target == pytest.approx(p.breakout_level + p.height, rel=1e-6)
    assert p.volume_confirmed is True
    assert p.reliability["avg_move_pct"] > 0


def test_head_and_shoulders_top():
    closes = _lead(60, start=100) + list(zigzag_path([100, 120, 108, 132, 108.5, 120.5, 98, 84], 12))
    df = from_closes(closes, spread=0.5)
    found = [p for p in _find(df, "head_and_shoulders_top")]
    assert found
    p = found[-1]
    assert p.direction == "bearish" and p.status in ("confirmed", "target hit")
    assert [k.label for k in p.points] == ["LS", "N1", "H", "N2", "RS"]
    assert p.target == pytest.approx(p.breakout_level - p.height, rel=1e-6)
    assert p.invalidation > p.points[-1].price


def test_inverse_head_and_shoulders_forming():
    closes = _lead(60, start=130) + list(zigzag_path([130, 110, 122, 98, 121.5, 110.5, 118], 12))
    df = from_closes(closes, spread=0.5)
    found = _find(df, "head_and_shoulders_bottom")
    assert found and found[-1].direction == "bullish" and found[-1].status == "forming"


def test_triple_top():
    closes = _lead(60, start=100) + list(zigzag_path([100, 125, 110, 125.5, 110.5, 124.8, 108, 92], 12))
    df = from_closes(closes, spread=0.5)
    found = _find(df, "triple_top")
    assert found and found[-1].status in ("confirmed", "target hit")


def test_ascending_triangle_breakout():
    pts = [100, 120, 104, 120.2, 109, 119.9, 113, 120.1, 116]
    closes = _lead(60, start=100) + list(zigzag_path(pts, 10)) + list(np.linspace(116, 128, 6)[1:])
    df = from_closes(closes, spread=0.4)
    found = _find(df, "ascending_triangle")
    assert found, [p.key for p in P.detect_patterns(df, include_inactive=True).patterns]
    p = found[-1]
    assert p.direction == "bullish" and p.status in ("confirmed", "target hit")
    assert p.breakout_level == pytest.approx(120, abs=1.0)


def test_symmetrical_triangle_and_falling_wedge_shapes():
    sym = _lead(60, start=110) + list(zigzag_path([100, 130, 105, 125, 110, 120.5, 113], 10))
    keys = {p.key for p in P.detect_patterns(from_closes(sym, spread=0.4), include_inactive=True).patterns}
    assert "symmetrical_triangle" in keys
    fw = _lead(60, start=140) + list(zigzag_path([140, 125, 132, 118, 123, 112, 115.5, 108], 10))
    keys = {p.key for p in P.detect_patterns(from_closes(fw, spread=0.4), include_inactive=True).patterns}
    assert "falling_wedge" in keys


def test_rectangle():
    r = _lead(60, start=110) + list(zigzag_path([100, 120, 100.3, 119.8, 100.1, 120.2, 100.4, 110], 10))
    keys = {p.key for p in P.detect_patterns(from_closes(r, spread=0.4), include_inactive=True).patterns}
    assert "rectangle" in keys


def test_bull_flag():
    base = _lead(60, start=100)
    pole = list(np.linspace(100, 130, 9))[1:]
    flag = [129 - 0.35 * i + (0.8 if i % 2 else -0.8) for i in range(10)]
    brk = list(np.linspace(127, 140, 6))
    df = from_closes(base + pole + flag + brk, spread=0.4)
    found = [p for p in _find(df, "flag_bull") + _find(df, "pennant_bull")]
    assert found
    p = found[-1]
    assert p.direction == "bullish" and p.status in ("confirmed", "target hit")
    assert p.height >= 4 * 2  # pole of at least 4 ATR


def test_cup_with_handle():
    lead = list(np.linspace(80, 100, 60))
    t = np.linspace(-1, 1, 120)
    cup = list(100 - 20 * (1 - t**2))  # 100 → 80 → 100, 20% deep, 24 weeks
    handle = list(np.linspace(100, 95, 6)) + list(np.linspace(95, 98, 5))
    brk = [101, 104, 108]
    closes = lead + cup + handle + brk
    df = from_closes(closes, spread=0.4)
    vol = df["volume"].copy()
    h0 = len(lead) + len(cup)
    vol.iloc[h0: h0 + len(handle)] = 400.0
    vol.iloc[-3] = 5000.0
    df["volume"] = vol
    found = _find(df, "cup_with_handle")
    assert found
    p = found[-1]
    assert p.status in ("confirmed", "target hit") and p.volume_confirmed
    assert {k.label for k in p.points} >= {"left rim", "cup bottom", "right rim", "handle low"}


def test_rounding_bottom():
    t = np.linspace(-1, 1, 100)
    closes = _lead(60, start=120) + list(120 - 25 * (1 - t**2)) + [123, 126, 129]
    found = _find(from_closes(closes, spread=0.4), "rounding_bottom")
    assert found and found[-1].direction == "bullish"


def test_island_top():
    bars = [(100 + i * 0.2, 100.6 + i * 0.2, 99.6 + i * 0.2, 100.3 + i * 0.2) for i in range(40)]
    top = bars[-1][1]
    bars += [(top + 2, top + 3, top + 1.5, top + 2.5), (top + 2.5, top + 3.2, top + 1.8, top + 2.2), (top + 2.1, top + 2.9, top + 1.7, top + 2.0)]
    bars += [(top - 1, top - 0.5, top - 2.0, top - 1.5), (top - 1.6, top - 1.0, top - 3.0, top - 2.8)]
    found = _find(from_bars(bars), "island_reversal_top")
    assert found and found[-1].direction == "bearish" and found[-1].status in ("confirmed", "target hit")


def test_bump_and_run_top():
    lead = list(100 + 0.1 * np.arange(100) + np.sin(np.arange(100)) * 0.5)
    bump = list(np.linspace(110, 140, 30)) + list(np.linspace(140, 105, 30))
    df = from_closes(lead + bump, spread=0.4)
    found = _find(df, "bump_and_run_top")
    assert found and found[-1].direction == "bearish" and found[-1].status in ("confirmed", "target hit")


def test_failure_rule():
    """Breakout above the neckline that reverses before moving 5% beyond it is a failure."""
    closes = _lead(60, start=130) + list(zigzag_path([130, 100, 120, 100.5, 122, 112], 12))
    found = _find(from_closes(closes, spread=0.3), "double_bottom")
    assert found and found[-1].status == "failed"


def test_lifecycle_no_lookahead():
    closes = _lead(60, start=130) + list(zigzag_path([130, 100, 120, 100.5, 123, 141], 12))
    df = from_closes(closes, spread=0.5)
    full = _find(df, "double_bottom")[-1]
    before = P.detect_patterns(df.iloc[: full.breakout_index], include_inactive=True).patterns
    db = [p for p in before if p.key == "double_bottom"]
    assert db and db[-1].status == "forming" and db[-1].breakout_index is None


@pytest.mark.parametrize("symbol", ["RELIANCE.NS", "TCS.NS", "^NSEI", "AAPL", "SUZLON.NS"])
def test_recorded_patterns_consistent(symbol):
    df = load_daily(symbol)
    res = P.detect_patterns(df, include_inactive=True)
    assert res.patterns, "expected at least one historical pattern"
    for p in res.patterns:
        assert p.start_index <= p.end_index < len(df)
        assert p.status in ("forming", "confirmed", "failed", "target hit")
        if p.breakout_index is not None:
            assert p.breakout_index > p.end_index
            if p.direction == "bullish":
                assert p.target > p.breakout_level
            elif p.direction == "bearish":
                assert p.target < p.breakout_level
        assert p.reliability, p.key
    active = P.detect_patterns(df)
    assert all(p.status in ("forming", "confirmed") for p in active.patterns)
    assert len(active.overlays) >= 3 * len(active.patterns)


def test_pattern_times_match_index():
    df = load_daily("RELIANCE.NS")
    for p in P.detect_patterns(df, include_inactive=True).patterns[:20]:
        for k in p.points:
            assert k.time == int(pd.Timestamp(df.index[k.index]).timestamp())
