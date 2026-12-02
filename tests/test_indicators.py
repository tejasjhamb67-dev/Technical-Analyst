"""Indicators cross-checked against the `ta` library on recorded data (tolerance 1e-6 after warm-up)."""

import numpy as np
import pandas as pd
import pytest
import ta

from engine import indicators as ind
from tests.replay import load_daily, replay_provider

WARM = 300  # bars ignored at the start (EMA/Wilder seeding differences decay below 1e-6 by then)
TOL = 1e-6


@pytest.fixture(scope="module", params=["RELIANCE.NS", "AAPL"])
def df(request):
    d = load_daily(request.param)
    return d.iloc[-2500:].copy()


def close_enough(a: pd.Series, b: pd.Series, warm: int = WARM, tol: float = TOL, rel: bool = False, drop_last: int = 0):
    a, b = a.iloc[warm: len(a) - drop_last], b.iloc[warm: len(b) - drop_last]
    mask = a.notna() & b.notna()
    assert mask.sum() > 100, "not enough overlapping values"
    x, y = a[mask].to_numpy(), b[mask].to_numpy()
    if rel:
        err = np.max(np.abs(x - y) / np.maximum(np.abs(y), 1e-12))
    else:
        err = np.max(np.abs(x - y))
    assert err < tol, f"max error {err}"


def test_sma_ema(df):
    close_enough(ind.sma(df.close, 50), ta.trend.sma_indicator(df.close, 50), warm=0)
    close_enough(ind.ema(df.close, 20), ta.trend.ema_indicator(df.close, 20), warm=0)


def test_macd(df):
    m = ind.macd(df.close)
    t = ta.trend.MACD(df.close, 26, 12, 9)
    close_enough(m.macd, t.macd())
    close_enough(m.macd_signal, t.macd_signal())
    close_enough(m.macd_hist, t.macd_diff())


def test_adx(df):
    a = ind.adx(df, 14)
    t = ta.trend.ADXIndicator(df.high, df.low, df.close, 14)
    # ta's smoothing loop stops one bar early (its last value is invalid), so the final bar is excluded
    close_enough(a.plus_di, t.adx_pos(), drop_last=1)
    close_enough(a.minus_di, t.adx_neg(), drop_last=1)
    close_enough(a.adx, t.adx(), drop_last=1)


def test_psar(df):
    # ta assigns `psar[i] = high2` by label, which only works on a RangeIndex, so compare positionally
    r = df.reset_index(drop=True)
    t = ta.trend.PSARIndicator(r.high, r.low, r.close, 0.02, 0.2)
    # identical algorithm when using ta's clamping order...
    close_enough(ind.psar(r, clamp="ta").psar, t.psar(), warm=2)
    # ...and Wilder's rule never places the SAR inside the prior two bars
    p = ind.psar(df).dropna()
    lows2 = pd.concat([df.low.shift(1), df.low.shift(2)], axis=1).min(axis=1)[p.index]
    highs2 = pd.concat([df.high.shift(1), df.high.shift(2)], axis=1).max(axis=1)[p.index]
    up = p.psar_trend == 1
    cont = up & up.shift(1, fill_value=False)
    assert (p.psar[cont] <= lows2[cont] + 1e-9).all()
    dn = (p.psar_trend == -1) & (p.psar_trend.shift(1) == -1)
    assert (p.psar[dn] >= highs2[dn] - 1e-9).all()


def test_ichimoku(df):
    i = ind.ichimoku(df)
    t = ta.trend.IchimokuIndicator(df.high, df.low, 9, 26, 52, visual=False)
    close_enough(i.ichi_tenkan, t.ichimoku_conversion_line(), warm=0)
    close_enough(i.ichi_kijun, t.ichimoku_base_line(), warm=0)
    close_enough(i.ichi_span_a, t.ichimoku_a(), warm=0)
    close_enough(i.ichi_span_b, t.ichimoku_b(), warm=0)


def test_aroon(df):
    a = ind.aroon(df, 25)
    t = ta.trend.AroonIndicator(df.high, df.low, 25)
    close_enough(a.aroon_up, t.aroon_up(), warm=0)
    close_enough(a.aroon_down, t.aroon_down(), warm=0)


def test_rsi(df):
    close_enough(ind.rsi(df.close, 14), ta.momentum.rsi(df.close, 14))


def test_stochastic(df):
    s = ind.stochastic(df, 14, 3, 3)
    t = ta.momentum.StochasticOscillator(df.high, df.low, df.close, 14, 3)
    close_enough(s.stoch_fast_k, t.stoch(), warm=0)
    close_enough(s.stoch_k, t.stoch_signal(), warm=0)


def test_stoch_rsi(df):
    s = ind.stoch_rsi(df.close)
    t = ta.momentum.StochRSIIndicator(df.close, 14, 3, 3)
    close_enough(s.stochrsi, t.stochrsi(), tol=1e-5)
    close_enough(s.stochrsi_k, t.stochrsi_k(), tol=1e-5)
    close_enough(s.stochrsi_d, t.stochrsi_d(), tol=1e-5)


def test_roc_cci_willr(df):
    close_enough(ind.roc(df.close, 12), ta.momentum.roc(df.close, 12), warm=0)
    close_enough(ind.cci(df, 20), ta.trend.cci(df.high, df.low, df.close, 20), warm=0)
    close_enough(ind.williams_r(df, 14), ta.momentum.williams_r(df.high, df.low, df.close, 14), warm=0)


def test_atr(df):
    close_enough(ind.atr(df, 14), ta.volatility.average_true_range(df.high, df.low, df.close, 14), warm=14)


def test_bollinger(df):
    b = ind.bollinger(df.close)
    t = ta.volatility.BollingerBands(df.close, 20, 2)
    close_enough(b.bb_upper, t.bollinger_hband(), warm=0)
    close_enough(b.bb_lower, t.bollinger_lband(), warm=0)
    close_enough(b.bb_pctb, t.bollinger_pband(), warm=0)
    close_enough(b.bb_width * 100, t.bollinger_wband(), warm=0)


def test_keltner(df):
    k = ind.keltner(df, 20, 2.0, 10)
    t = ta.volatility.KeltnerChannel(df.high, df.low, df.close, 20, 10, original_version=False, multiplier=2)
    close_enough(k.kc_mid, t.keltner_channel_mband())
    close_enough(k.kc_upper, t.keltner_channel_hband())


def test_donchian(df):
    d = ind.donchian(df, 20)
    t = ta.volatility.DonchianChannel(df.high, df.low, df.close, 20)
    close_enough(d.dc20_upper, t.donchian_channel_hband(), warm=0)
    close_enough(d.dc20_lower, t.donchian_channel_lband(), warm=0)


def test_obv_matches_ta_on_changed_closes(df):
    # ta adds volume when the close is unchanged; Granville (and we) add zero. Compare daily increments
    # only on bars where the close changed.
    mine = ind.obv(df).diff()
    theirs = ta.volume.on_balance_volume(df.close, df.volume).diff()
    changed = df.close.diff() != 0
    close_enough(mine[changed], theirs[changed], warm=1)


def test_ad_cmf_mfi(df):
    close_enough(ind.ad_line(df), ta.volume.acc_dist_index(df.high, df.low, df.close, df.volume), rel=True, tol=1e-9, warm=0)
    close_enough(ind.cmf(df, 20), ta.volume.chaikin_money_flow(df.high, df.low, df.close, df.volume, 20), warm=0)
    close_enough(ind.mfi(df, 14), ta.volume.money_flow_index(df.high, df.low, df.close, df.volume, 14), warm=0)


# ---------------- indicators without a `ta` counterpart: property tests ----------------


def test_supertrend_flips_with_price(df):
    s = ind.supertrend(df, 10, 3)
    valid = s.dropna()
    up = valid.supertrend_dir == 1
    assert (df.close[valid.index][up] >= valid.supertrend[up] - 1e-9).all()
    assert (df.close[valid.index][~up] <= valid.supertrend[~up] + 1e-9).all()
    assert valid.supertrend_dir.diff().abs().gt(0).sum() > 5


def test_supertrend_synthetic_uptrend():
    idx = pd.date_range("2024-01-01", periods=60, freq="D", tz="UTC")
    c = pd.Series(np.linspace(100, 160, 60), index=idx)
    df = pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1.0})
    assert (ind.supertrend(df).supertrend_dir.dropna() == 1).all()


def test_hist_vol_constant_returns_zero():
    idx = pd.date_range("2024-01-01", periods=40, freq="D")
    c = pd.Series(100 * 1.01 ** np.arange(40), index=idx)
    assert ind.hist_vol(c, 20).dropna().abs().max() < 1e-9


def test_hist_vol_known_value(df):
    lr = np.log(df.close / df.close.shift())
    expect = lr.iloc[-20:].std(ddof=1) * np.sqrt(252) * 100
    assert ind.hist_vol(df.close, 20).iloc[-1] == pytest.approx(expect)


def test_roc_12_1(df):
    v = ind.roc_12_1(df.close).iloc[-1]
    assert v == pytest.approx(100 * (df.close.iloc[-22] / df.close.iloc[-253] - 1))


def test_session_vwap_resets_daily():
    h = replay_provider().history("RELIANCE.NS", "5m").df
    v = ind.vwap_session(h, "Asia/Kolkata")
    local = h.index.tz_convert("Asia/Kolkata")
    first_bars = pd.Series(local.date, index=h.index).ne(pd.Series(local.date, index=h.index).shift())
    tp = (h.high + h.low + h.close) / 3
    assert np.allclose(v[first_bars], tp[first_bars])
    assert (v <= h.high.groupby(local.date).cummax() + 1e-9).all()


def test_anchored_vwap(df):
    anchor = df.index[-50]
    v = ind.anchored_vwap(df, anchor)
    assert v.iloc[:-50].isna().all()
    tp = (df.high + df.low + df.close) / 3
    tail = df.iloc[-50:]
    assert v.iloc[-1] == pytest.approx((tp.iloc[-50:] * tail.volume).sum() / tail.volume.sum())


def test_compute_all_columns(df):
    out = ind.compute_all(df)
    for c in ["sma200", "ema20", "macd", "adx", "psar", "ichi_span_b", "supertrend", "aroon_up", "rsi", "stoch_k",
              "stochrsi_k", "roc", "roc_12_1", "cci", "willr", "atr", "bb_pctb", "kc_upper", "dc55_upper", "hv60",
              "obv", "ad", "cmf", "mfi", "vol_ratio"]:
        assert c in out.columns, c
        assert out[c].iloc[-1] == out[c].iloc[-1], f"{c} is NaN at the last bar"
    assert len(out) == len(df)


def test_params_editable(df):
    out = ind.compute_all(df, ind.IndicatorParams(rsi=7, sma=[10]))
    assert "sma10" in out and "sma200" not in out
    close_enough(out.rsi, ind.rsi(df.close, 7), warm=0, tol=1e-12)
