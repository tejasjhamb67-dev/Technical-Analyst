"""Milestone 8: backtester, Indian cost model, walk-forward."""

import time

import numpy as np
import pandas as pd
import pytest

from engine import backtest as B
from engine.plan import SetupStats
from tests.replay import load_daily


@pytest.fixture(scope="module")
def rel():
    d = load_daily("RELIANCE.NS")
    d = d[d.index >= d.index[-1] - pd.DateOffset(years=12)]
    b = load_daily("^NSEI")
    return d, b, B.score_series(d, b)


def test_cost_model_buy_sell():
    c = B.trade_costs("buy", 1000.0, 100)  # ₹1,00,000 turnover on NSE
    assert c.stt == pytest.approx(100) and c.stamp == pytest.approx(15) and c.exchange == pytest.approx(2.97)
    assert c.sebi == pytest.approx(0.1) and c.gst == pytest.approx(0.18 * (2.97 + 0.1)) and c.brokerage == 0
    assert c.total == pytest.approx(100 + 15 + 2.97 + 0.1 + 0.18 * 3.07)
    s = B.trade_costs("sell", 1000.0, 100)
    assert s.stamp == 0 and s.stt == pytest.approx(100)
    assert B.trade_costs("buy", 1000.0, 100, "BSE").exchange == pytest.approx(3.75)
    cfg = dict(B.load_costs())
    cfg["brokerage_per_order_inr"] = 20
    assert B.trade_costs("buy", 1000.0, 100, cfg=cfg).gst == pytest.approx(0.18 * (20 + 2.97 + 0.1))


def test_score_series_no_lookahead(rel):
    d, b, sc = rel
    k = len(d) - 300
    part = B.score_series(d.iloc[:k], b)
    np.testing.assert_allclose(part.to_numpy()[200:], sc.to_numpy()[200:k], rtol=1e-9, atol=1e-9, equal_nan=True)


def test_simulation_no_lookahead(rel):
    d, b, sc = rel
    p = B.Params()
    full, _, _ = B.simulate(d, sc, p, start=300)
    k = len(d) - 400
    part, _, _ = B.simulate(d.iloc[:k], sc.iloc[:k], p, start=300)
    closed_before = [t for t in full if t.exit_index < k - 1]
    assert [(t.entry_index, t.exit_index, round(t.pnl, 6)) for t in part[: len(closed_before)]] == \
        [(t.entry_index, t.exit_index, round(t.pnl, 6)) for t in closed_before]


def test_entries_follow_signals_and_fill_next_open(rel):
    d, b, sc = rel
    p = B.Params()
    trades, _, _ = B.simulate(d, sc, p, start=300)
    assert trades
    prior_hi = d["high"].shift(1).rolling(p.breakout_n).max()
    vol50 = d["volume"].shift(1).rolling(50, min_periods=20).mean()
    for t in trades:
        s = t.entry_index - 1  # the signal bar
        assert sc.iloc[s] >= p.entry_score and d["close"].iloc[s] > prior_hi.iloc[s] and d["volume"].iloc[s] >= 1.5 * vol50.iloc[s]
        assert t.exit_index >= t.entry_index and t.initial_stop < d["open"].iloc[t.entry_index]


def test_backtest_metrics_and_speed(rel):
    d, b, _ = rel
    t0 = time.time()
    r = B.run_backtest(d, b, years=10, symbol="RELIANCE.NS")
    assert time.time() - t0 < 20, "SPEC: under 20 s for 10 years of daily data"
    m = r.metrics
    assert 9.5 <= m.years <= 10.5 and m.trades == len(r.trades) > 0
    assert m.max_drawdown_pct <= 0 and 0 <= m.exposure_pct <= 100 and 0 <= m.win_rate_pct <= 100
    assert m.total_costs > 0 and sum(r.r_distribution.values()) == m.trades
    assert len(r.equity) == len(r.buy_hold) == len(r.drawdown)
    assert r.equity[-1][1] == pytest.approx(1_000_000 * (1 + m.total_return_pct / 100), rel=1e-6)
    # each trade risks about r: a stop-out loses ~1R (more only on gaps/costs)
    assert all(t.r_multiple > -3 for t in r.trades)
    assert all(t.pnl <= 0.03 * 1_000_000 for t in r.trades if t.stopped)
    assert r.setup_stats.trades == m.trades and 0 <= r.setup_stats.hit_rate <= 1


def test_us_backtest_runs():
    r = B.run_backtest(load_daily("AAPL"), load_daily("^GSPC"), years=5, symbol="AAPL", exchange="NYSE")
    assert r.metrics.years > 4.5


def test_walk_forward(rel):
    d, b, sc = rel
    wf = B.walk_forward(d, b, score=sc, grid={"entry_score": [20.0, 40.0], "stop_atr": [2.0, 3.0]})
    assert wf.windows and wf.combos_tested == 4
    for w in wf.windows:
        is_end = pd.Timestamp(w.in_sample.split("..")[1])
        oos_start = pd.Timestamp(w.out_of_sample.split("..")[0])
        assert oos_start > is_end, "out-of-sample must follow in-sample"
        assert set(w.best_params) == {"entry_score", "stop_atr"}
    assert wf.oos_summary["windows"] == len(wf.windows) and "avg_expectancy_r" in wf.is_summary
    assert wf.oos_trades == sum(w.oos_metrics.trades for w in wf.windows)


def test_overfit_warning_when_few_trades(rel):
    d, b, sc = rel
    wf = B.walk_forward(d, b, score=sc, grid={"entry_score": [90.0, 95.0], "stop_atr": [2.0, 3.0]})
    assert wf.overfit_warning and "overfit" in wf.overfit_warning


def test_pooled_stats():
    own = SetupStats(trades=10, hit_rate=0.5, stop_rate=0.3, source="X")
    peers = [SetupStats(trades=30, hit_rate=0.3, stop_rate=0.4, source="P")]
    pooled = B.pooled_stats(own, peers)
    assert pooled.trades == 40 and pooled.hit_rate == pytest.approx((5 + 9) / 40) and "peers" in pooled.source
    big = SetupStats(trades=35, hit_rate=0.5, stop_rate=0.3, source="X")
    assert B.pooled_stats(big, peers) is big
