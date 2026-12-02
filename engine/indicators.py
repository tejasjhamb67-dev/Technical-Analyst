"""Technical indicators implemented in numpy/pandas (SPEC Section 4.6).

Conventions
- Input frames have lower-case `open, high, low, close, volume` columns and a DatetimeIndex.
- EMAs use `ewm(span=n, adjust=False, min_periods=n)` (seeded at the first value; identical after warm-up
  to the SMA-seeded variant). Wilder smoothing (RSI, ATR, ADX) is seeded with the simple average of the
  first n values, then x_t = x_{t-1} + (v_t - x_{t-1}) / n.
- Every function is pure and returns Series/DataFrames aligned to the input index (NaN during warm-up).
- Parameters default to the SPEC values; `IndicatorParams` collects them so the UI can edit any of them.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from pydantic import BaseModel

# ------------------------------------------------------------------------------------------------ helpers


def sma(s: pd.Series, n: int) -> pd.Series:
    return s.rolling(n, min_periods=n).mean()


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def wilder(s: pd.Series, n: int) -> pd.Series:
    """Wilder's smoothing (RMA) seeded with the SMA of the first n valid values."""
    v = s.to_numpy(dtype=float)
    out = np.full(len(v), np.nan)
    valid = np.flatnonzero(~np.isnan(v))
    if len(valid) < n:
        return pd.Series(out, index=s.index)
    start = valid[0]
    seed_end = start + n  # assumes contiguous valid values after the first
    out[seed_end - 1] = np.mean(v[start:seed_end])
    for i in range(seed_end, len(v)):
        x = v[i] if not np.isnan(v[i]) else 0.0
        out[i] = out[i - 1] + (x - out[i - 1]) / n
    return pd.Series(out, index=s.index)


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["close"].shift(1)
    tr = pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)
    return tr


# ------------------------------------------------------------------------------------------------ trend


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = line.ewm(span=signal, adjust=False, min_periods=signal).mean()
    return pd.DataFrame({"macd": line, "macd_signal": sig, "macd_hist": line - sig})


def adx(df: pd.DataFrame, n: int = 14) -> pd.DataFrame:
    """ADX with +DI/-DI (Wilder). DX is smoothed with Wilder's RMA seeded by the mean of the first n DX values."""
    up = df["high"].diff()
    down = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = true_range(df)
    # Wilder sums (equivalent to RMA*n); start at bar 1 where the first difference exists
    atr_ = wilder(tr.iloc[1:], n)
    pdi = 100 * wilder(plus_dm.iloc[1:], n) / atr_
    mdi = 100 * wilder(minus_dm.iloc[1:], n) / atr_
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi)
    adx_ = wilder(dx.replace([np.inf, -np.inf], np.nan), n)
    out = pd.DataFrame({"adx": adx_, "plus_di": pdi, "minus_di": mdi}).reindex(df.index)
    return out


def psar(df: pd.DataFrame, step: float = 0.02, max_step: float = 0.2, clamp: str = "wilder") -> pd.DataFrame:
    """Wilder's Parabolic SAR. Starts in an uptrend at bar 0; the SAR never moves inside the prior two bars.

    clamp="wilder" (default) limits the SAR to the extreme of the prior two bars. clamp="ta" reproduces the
    `ta` library's variant (checks bar i-2 first, then i-1) and exists only to cross-validate the rest of
    the algorithm in tests.
    """
    wilder_clamp = clamp == "wilder"
    high, low, close = (df[c].to_numpy(dtype=float) for c in ("high", "low", "close"))
    n = len(close)
    sar = close.copy()
    trend = np.ones(n)
    up = True
    af = step
    ep_high, ep_low = high[0], low[0]
    for i in range(2, n):
        if up:
            sar[i] = sar[i - 1] + af * (ep_high - sar[i - 1])
            if low[i] < sar[i]:
                up, sar[i], ep_low, af = False, ep_high, low[i], step
            else:
                if high[i] > ep_high:
                    ep_high, af = high[i], min(af + step, max_step)
                if wilder_clamp:
                    sar[i] = min(sar[i], low[i - 1], low[i - 2])
                elif low[i - 2] < sar[i]:
                    sar[i] = low[i - 2]
                elif low[i - 1] < sar[i]:
                    sar[i] = low[i - 1]
        else:
            sar[i] = sar[i - 1] - af * (sar[i - 1] - ep_low)
            if high[i] > sar[i]:
                up, sar[i], ep_high, af = True, ep_low, high[i], step
            else:
                if low[i] < ep_low:
                    ep_low, af = low[i], min(af + step, max_step)
                if wilder_clamp:
                    sar[i] = max(sar[i], high[i - 1], high[i - 2])
                elif high[i - 2] > sar[i]:
                    sar[i] = high[i - 2]
                elif high[i - 1] > sar[i]:
                    sar[i] = high[i - 1]
        trend[i] = 1.0 if up else -1.0
    out = pd.DataFrame({"psar": sar, "psar_trend": trend}, index=df.index)
    out.iloc[:2] = np.nan
    return out


def ichimoku(df: pd.DataFrame, conv: int = 9, base: int = 26, span_b: int = 52) -> pd.DataFrame:
    """Unshifted Ichimoku lines. For plotting, spans A/B are drawn `base` bars ahead and the lagging span
    (chikou) is the close drawn `base` bars back."""
    h, lo = df["high"], df["low"]

    def mid(n):
        return (h.rolling(n, min_periods=n).max() + lo.rolling(n, min_periods=n).min()) / 2

    tenkan, kijun = mid(conv), mid(base)
    return pd.DataFrame({
        "ichi_tenkan": tenkan,
        "ichi_kijun": kijun,
        "ichi_span_a": (tenkan + kijun) / 2,
        "ichi_span_b": mid(span_b),
        "ichi_chikou": df["close"],
    })


def supertrend(df: pd.DataFrame, n: int = 10, mult: float = 3.0) -> pd.DataFrame:
    """Supertrend on hl2 ± mult×ATR(n) with the standard ratcheting final bands."""
    a = atr(df, n).to_numpy()
    hl2 = ((df["high"] + df["low"]) / 2).to_numpy()
    close = df["close"].to_numpy(dtype=float)
    ub, lb = hl2 + mult * a, hl2 - mult * a
    fu, fl = ub.copy(), lb.copy()
    st = np.full(len(close), np.nan)
    direction = np.zeros(len(close))
    first = int(np.argmax(~np.isnan(a))) if np.any(~np.isnan(a)) else len(close)
    for i in range(first, len(close)):
        if i == first:
            direction[i] = 1 if close[i] >= hl2[i] else -1
            st[i] = fl[i] if direction[i] == 1 else fu[i]
            continue
        fu[i] = ub[i] if (ub[i] < fu[i - 1] or close[i - 1] > fu[i - 1]) else fu[i - 1]
        fl[i] = lb[i] if (lb[i] > fl[i - 1] or close[i - 1] < fl[i - 1]) else fl[i - 1]
        if direction[i - 1] == 1:
            direction[i] = -1 if close[i] < fl[i] else 1
        else:
            direction[i] = 1 if close[i] > fu[i] else -1
        st[i] = fl[i] if direction[i] == 1 else fu[i]
    d = pd.Series(direction, index=df.index).replace(0, np.nan)
    return pd.DataFrame({"supertrend": st, "supertrend_dir": d}, index=df.index)


def aroon(df: pd.DataFrame, n: int = 25) -> pd.DataFrame:
    """Aroon up/down over n+1 bars: 100 × (n − bars since the highest high / lowest low) / n."""
    up = df["high"].rolling(n + 1, min_periods=n + 1).apply(lambda x: float(np.argmax(x)) / n * 100, raw=True)
    dn = df["low"].rolling(n + 1, min_periods=n + 1).apply(lambda x: float(np.argmin(x)) / n * 100, raw=True)
    return pd.DataFrame({"aroon_up": up, "aroon_down": dn, "aroon_osc": up - dn})


# ------------------------------------------------------------------------------------------------ momentum


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    gain = wilder(d.clip(lower=0).iloc[1:], n)
    loss = wilder((-d).clip(lower=0).iloc[1:], n)
    rs = gain / loss
    out = 100 - 100 / (1 + rs)
    out = out.where(loss != 0, 100.0).where(~(gain.isna() | loss.isna()))
    return out.reindex(close.index)


def stochastic(df: pd.DataFrame, n: int = 14, k_smooth: int = 3, d_smooth: int = 3) -> pd.DataFrame:
    """Slow stochastic (n, k_smooth, d_smooth): %K = SMA(fast %K, k_smooth), %D = SMA(%K, d_smooth)."""
    hh = df["high"].rolling(n, min_periods=n).max()
    ll = df["low"].rolling(n, min_periods=n).min()
    fast = 100 * (df["close"] - ll) / (hh - ll)
    k = sma(fast, k_smooth)
    return pd.DataFrame({"stoch_fast_k": fast, "stoch_k": k, "stoch_d": sma(k, d_smooth)})


def stoch_rsi(close: pd.Series, n: int = 14, k_smooth: int = 3, d_smooth: int = 3) -> pd.DataFrame:
    r = rsi(close, n)
    lo, hi = r.rolling(n, min_periods=n).min(), r.rolling(n, min_periods=n).max()
    raw = (r - lo) / (hi - lo)
    k = sma(raw, k_smooth)
    return pd.DataFrame({"stochrsi": raw, "stochrsi_k": k, "stochrsi_d": sma(k, d_smooth)})


def roc(close: pd.Series, n: int = 12) -> pd.Series:
    return 100 * (close / close.shift(n) - 1)


def roc_12_1(close: pd.Series, year: int = 252, month: int = 21) -> pd.Series:
    """12-1 month momentum: return from 12 months ago to 1 month ago (skips the latest month)."""
    return 100 * (close.shift(month) / close.shift(year) - 1)


def cci(df: pd.DataFrame, n: int = 20, c: float = 0.015) -> pd.Series:
    tp = (df["high"] + df["low"] + df["close"]) / 3
    m = sma(tp, n)
    mad = tp.rolling(n, min_periods=n).apply(lambda x: np.mean(np.abs(x - x.mean())), raw=True)
    return (tp - m) / (c * mad)


def williams_r(df: pd.DataFrame, n: int = 14) -> pd.Series:
    hh = df["high"].rolling(n, min_periods=n).max()
    ll = df["low"].rolling(n, min_periods=n).min()
    return -100 * (hh - df["close"]) / (hh - ll)


# ------------------------------------------------------------------------------------------------ volatility


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    return wilder(true_range(df), n)


def bollinger(close: pd.Series, n: int = 20, k: float = 2.0) -> pd.DataFrame:
    mid = sma(close, n)
    sd = close.rolling(n, min_periods=n).std(ddof=0)
    up, lo = mid + k * sd, mid - k * sd
    return pd.DataFrame({"bb_mid": mid, "bb_upper": up, "bb_lower": lo, "bb_pctb": (close - lo) / (up - lo),
                         "bb_width": (up - lo) / mid})


def keltner(df: pd.DataFrame, n: int = 20, mult: float = 2.0, atr_n: int = 10) -> pd.DataFrame:
    mid = ema(df["close"], n)
    a = atr(df, atr_n)
    return pd.DataFrame({"kc_mid": mid, "kc_upper": mid + mult * a, "kc_lower": mid - mult * a})


def donchian(df: pd.DataFrame, n: int = 20) -> pd.DataFrame:
    hi = df["high"].rolling(n, min_periods=n).max()
    lo = df["low"].rolling(n, min_periods=n).min()
    return pd.DataFrame({f"dc{n}_upper": hi, f"dc{n}_lower": lo, f"dc{n}_mid": (hi + lo) / 2})


def hist_vol(close: pd.Series, n: int = 20, periods_per_year: int = 252) -> pd.Series:
    """Annualised close-to-close volatility (sample std of log returns), in percent."""
    lr = np.log(close / close.shift(1))
    return 100 * lr.rolling(n, min_periods=n).std(ddof=1) * np.sqrt(periods_per_year)


# ------------------------------------------------------------------------------------------------ volume


def obv(df: pd.DataFrame) -> pd.Series:
    """On-balance volume (Granville): +vol on up closes, −vol on down closes, 0 when unchanged."""
    sign = np.sign(df["close"].diff()).fillna(0.0)
    return (sign * df["volume"]).cumsum()


def clv(df: pd.DataFrame) -> pd.Series:
    rng = df["high"] - df["low"]
    return (((df["close"] - df["low"]) - (df["high"] - df["close"])) / rng).where(rng != 0, 0.0)


def ad_line(df: pd.DataFrame) -> pd.Series:
    return (clv(df) * df["volume"]).cumsum()


def cmf(df: pd.DataFrame, n: int = 20) -> pd.Series:
    mfv = clv(df) * df["volume"]
    return mfv.rolling(n, min_periods=n).sum() / df["volume"].rolling(n, min_periods=n).sum()


def mfi(df: pd.DataFrame, n: int = 14) -> pd.Series:
    tp = (df["high"] + df["low"] + df["close"]) / 3
    flow = tp * df["volume"]
    direction = np.sign(tp.diff())
    pos = flow.where(direction > 0, 0.0).rolling(n, min_periods=n).sum()
    neg = flow.where(direction < 0, 0.0).rolling(n, min_periods=n).sum()
    out = 100 - 100 / (1 + pos / neg)
    return out.where(neg != 0, 100.0).where(pos.notna())


def vwap_session(df: pd.DataFrame, tz: str) -> pd.Series:
    """Intraday VWAP reset at each exchange-local session (day). Until the session has traded volume
    (Yahoo often reports 0 volume for the NSE opening bar) the typical price is used."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = df.index.tz_convert(tz).date if df.index.tz is not None else df.index.date
    pv = (tp * df["volume"]).groupby(day).cumsum()
    vol = df["volume"].groupby(day).cumsum()
    return (pv / vol.replace(0, np.nan)).fillna(tp).rename("vwap")


def anchored_vwap(df: pd.DataFrame, anchor) -> pd.Series:
    """VWAP accumulated from `anchor` (a timestamp in the index) forward; NaN before the anchor."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    mask = df.index >= anchor
    pv = (tp * df["volume"]).where(mask).cumsum()
    vol = df["volume"].where(mask).cumsum()
    return (pv / vol.replace(0, np.nan)).where(mask)


def volume_ratio(df: pd.DataFrame, n: int = 50) -> pd.Series:
    """Volume divided by its n-bar average (excluding the current bar)."""
    return df["volume"] / df["volume"].shift(1).rolling(n, min_periods=n).mean()


# ------------------------------------------------------------------------------------------------ bundle


class IndicatorParams(BaseModel):
    sma: list[int] = [20, 50, 100, 200]
    ema: list[int] = [20, 50]
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    adx: int = 14
    psar_step: float = 0.02
    psar_max: float = 0.2
    ichi_conv: int = 9
    ichi_base: int = 26
    ichi_span_b: int = 52
    st_period: int = 10
    st_mult: float = 3.0
    aroon: int = 25
    rsi: int = 14
    stoch_n: int = 14
    stoch_k: int = 3
    stoch_d: int = 3
    roc: int = 12
    cci: int = 20
    willr: int = 14
    atr: int = 14
    bb_n: int = 20
    bb_k: float = 2.0
    kc_n: int = 20
    kc_mult: float = 2.0
    kc_atr: int = 10
    donchian: list[int] = [20, 55]
    hv: list[int] = [20, 60]
    cmf: int = 20
    mfi: int = 14
    vol_avg: int = 50


def compute_all(df: pd.DataFrame, params: IndicatorParams | None = None, tz: str | None = None,
                intraday: bool = False, periods_per_year: int = 252) -> pd.DataFrame:
    """All indicators as columns of one frame aligned to `df`."""
    p = params or IndicatorParams()
    c = df["close"]
    cols: dict[str, pd.Series] = {}
    for n in p.sma:
        cols[f"sma{n}"] = sma(c, n)
    for n in p.ema:
        cols[f"ema{n}"] = ema(c, n)
    frames = [
        macd(c, p.macd_fast, p.macd_slow, p.macd_signal),
        adx(df, p.adx),
        psar(df, p.psar_step, p.psar_max),
        ichimoku(df, p.ichi_conv, p.ichi_base, p.ichi_span_b),
        supertrend(df, p.st_period, p.st_mult),
        aroon(df, p.aroon),
        stochastic(df, p.stoch_n, p.stoch_k, p.stoch_d),
        stoch_rsi(c, p.rsi, p.stoch_k, p.stoch_d),
        bollinger(c, p.bb_n, p.bb_k),
        keltner(df, p.kc_n, p.kc_mult, p.kc_atr),
        *[donchian(df, n) for n in p.donchian],
    ]
    cols["rsi"] = rsi(c, p.rsi)
    cols["roc"] = roc(c, p.roc)
    cols["roc_12_1"] = roc_12_1(c) if not intraday else pd.Series(np.nan, index=df.index)
    cols["cci"] = cci(df, p.cci)
    cols["willr"] = williams_r(df, p.willr)
    cols["atr"] = atr(df, p.atr)
    for n in p.hv:
        cols[f"hv{n}"] = hist_vol(c, n, periods_per_year)
    cols["obv"] = obv(df)
    cols["ad"] = ad_line(df)
    cols["cmf"] = cmf(df, p.cmf)
    cols["mfi"] = mfi(df, p.mfi)
    cols["vol_ratio"] = volume_ratio(df, p.vol_avg)
    if intraday and tz:
        cols["vwap"] = vwap_session(df, tz)
    out = pd.concat([pd.DataFrame(cols, index=df.index), *frames], axis=1)
    return out
