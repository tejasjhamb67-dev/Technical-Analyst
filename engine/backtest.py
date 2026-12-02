"""Event-driven backtester of the plan's setup with the Indian delivery cost model and walk-forward validation
(SPEC Section 7).

No look-ahead: every signal at bar t uses data up to t's close only, and orders fill on bar t+1 (market orders at
the open; resting limit/stop orders at their level, or at the open when price gaps through it).

The per-bar score uses `engine.score.compute_score` on the indicator-computable inputs (weekly trend via the
40-week ≈ 200-day MA, daily MA stack/ADX, momentum, relative strength, volume, regime). Pattern/level geometry is
excluded from the historical score because re-running pattern detection on every bar is too slow; the breakout
trigger (close above the prior N-bar high on ≥1.5× volume) plays its role.
"""

from __future__ import annotations

import itertools
import math
import time
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from pydantic import BaseModel

from . import indicators as ind
from .plan import HORIZON_BARS, STOP_ATR, STRUCT_PAD, TRANCHES, SetupStats
from .score import ScoreInputs, compute_score

COSTS = Path(__file__).resolve().parent.parent / "config" / "costs.yaml"


# ------------------------------------------------------------------------------------------------ costs


@lru_cache
def load_costs(path: str | None = None) -> dict:
    return yaml.safe_load(Path(path or COSTS).read_text())


class CostBreakdown(BaseModel):
    turnover: float
    brokerage: float
    stt: float
    exchange: float
    sebi: float
    stamp: float
    gst: float
    total: float


def trade_costs(side: str, price: float, qty: int, exchange: str = "NSE", cfg: dict | None = None) -> CostBreakdown:
    """Statutory and broker charges for one delivery-equity order (slippage is applied to the fill price separately)."""
    c = cfg or load_costs()
    t = price * qty
    brokerage = c["brokerage_per_order_inr"] + t * c["brokerage_pct"] if qty else 0.0
    stt = t * (c["stt_buy"] if side == "buy" else c["stt_sell"])
    exch = t * (c["exchange_txn_bse"] if exchange == "BSE" else c["exchange_txn_nse"])
    sebi = t * c["sebi_fee"]
    stamp = t * c["stamp_duty_buy"] if side == "buy" else 0.0
    gst = c["gst"] * (brokerage + exch + sebi)
    return CostBreakdown(turnover=t, brokerage=brokerage, stt=stt, exchange=exch, sebi=sebi, stamp=stamp, gst=gst,
                         total=brokerage + stt + exch + sebi + stamp + gst)


# ------------------------------------------------------------------------------------------------ signals


@dataclass(frozen=True)
class Params:
    horizon: str = "Positional"
    entry_score: float = 20.0
    breakout_n: int = 20
    vol_mult: float = 1.5
    stop_atr: float | None = None  # defaults to STOP_ATR[horizon]
    target1_r: float = 2.0
    target2_r: float = 3.5
    risk_pct: float = 1.0
    capital: float = 1_000_000.0
    slippage: float | None = None  # defaults to costs.yaml


def score_series(df: pd.DataFrame, bench: pd.DataFrame | None = None) -> pd.Series:
    """Historical composite score per bar from indicator-computable inputs (no look-ahead: rolling windows only)."""
    c = df["close"]
    i = ind.compute_all(df)
    sma200 = i["sma200"]
    ma_slope = (sma200 / sma200.shift(50) - 1) * 100
    rsi_min, rsi_max = i["rsi"].rolling(20).min(), i["rsi"].rolling(20).max()
    obv_sl = i["obv"].diff(20)
    px_sl = c.diff(20)
    rs_pct = mans = idx_above = idx_slope = None
    if bench is not None:
        b = bench["close"].reindex(df.index).ffill()
        ratio = c / b
        hi, lo = ratio.rolling(252, min_periods=60).max(), ratio.rolling(252, min_periods=60).min()
        rs_pct = ((ratio - lo) / (hi - lo) * 100).where(hi > lo)
        mans = (ratio / ratio.rolling(252, min_periods=252).mean() - 1) * 100
        bs = ind.sma(b, 200)
        idx_above = b > bs
        ch = (bs / bs.shift(20) - 1) * 100
        idx_slope = pd.Series(np.where(ch > 0.25, "rising", np.where(ch < -0.25, "falling", "flat")), index=df.index)
    cols = {k: i[k].to_numpy() for k in ("sma20", "sma50", "sma200", "adx", "plus_di", "minus_di", "rsi", "macd", "macd_hist",
                                         "roc_12_1", "cmf")}
    hist_prev = i["macd_hist"].shift(3).to_numpy()
    out = np.full(len(df), np.nan)

    def f(x):
        return None if x != x else float(x)

    for t in range(200, len(df)):
        si = ScoreInputs(
            weekly_trend=None, weekly_close=float(c.iloc[t]), ma40w=f(sma200.iloc[t]), ma40w_slope_pct=f(ma_slope.iloc[t]),
            close=float(c.iloc[t]), sma20=f(cols["sma20"][t]), sma50=f(cols["sma50"][t]), sma200=f(cols["sma200"][t]),
            adx=f(cols["adx"][t]), plus_di=f(cols["plus_di"][t]), minus_di=f(cols["minus_di"][t]), rsi=f(cols["rsi"][t]),
            rsi_min_20=f(rsi_min.iloc[t]), rsi_max_20=f(rsi_max.iloc[t]), macd=f(cols["macd"][t]), macd_hist=f(cols["macd_hist"][t]),
            macd_hist_prev=f(hist_prev[t]), roc_12_1=f(cols["roc_12_1"][t]),
            rs_pct_of_range=f(rs_pct.iloc[t]) if rs_pct is not None else None, mansfield=f(mans.iloc[t]) if mans is not None else None,
            obv_slope=f(obv_sl.iloc[t]), price_slope=f(px_sl.iloc[t]), cmf=f(cols["cmf"][t]),
            index_above_200=bool(idx_above.iloc[t]) if idx_above is not None else None,
            index_200_slope=str(idx_slope.iloc[t]) if idx_slope is not None else None, data_delayed=False)
        out[t] = compute_score(si).total
    return pd.Series(out, index=df.index, name="score")


# ------------------------------------------------------------------------------------------------ simulation


class Trade(BaseModel):
    entry_time: str
    exit_time: str
    entry_index: int
    exit_index: int
    avg_entry: float
    avg_exit: float
    quantity: int
    tranches: int
    initial_stop: float
    risk_per_share: float
    pnl: float  # net of costs
    costs: float
    r_multiple: float
    hit_target1: bool
    stopped: bool
    exit_reason: str
    bars: int


class Metrics(BaseModel):
    start: str
    end: str
    years: float
    trades: int
    cagr_pct: float
    total_return_pct: float
    buy_hold_return_pct: float
    buy_hold_cagr_pct: float
    max_drawdown_pct: float
    sharpe: float
    sortino: float
    win_rate_pct: float
    avg_win: float
    avg_loss: float
    expectancy_r: float
    profit_factor: float | None
    exposure_pct: float
    avg_holding_bars: float
    total_costs: float


class BacktestResult(BaseModel):
    params: dict
    metrics: Metrics
    trades: list[Trade]
    equity: list[tuple[int, float]]  # (unix time, equity)
    buy_hold: list[tuple[int, float]]
    drawdown: list[tuple[int, float]]
    r_distribution: dict[str, int]
    setup_stats: SetupStats
    elapsed_s: float


def simulate(df: pd.DataFrame, score: pd.Series, p: Params, start: int = 200, end: int | None = None,
             exchange: str = "NSE") -> tuple[list[Trade], np.ndarray, np.ndarray]:
    """Replay the plan bar by bar on df.iloc[start:end]. Returns trades, the equity curve and an in-market mask."""
    cfg = load_costs()
    slip = cfg["slippage"] if p.slippage is None else p.slippage
    o, h, lo, c, v = (df[k].to_numpy(float) for k in ("open", "high", "low", "close", "volume"))
    a = ind.atr(df, 14).to_numpy()
    a22 = ind.atr(df, 22).to_numpy()
    vol50 = df["volume"].shift(1).rolling(50, min_periods=20).mean().to_numpy()
    prior_hi = df["high"].shift(1).rolling(p.breakout_n, min_periods=p.breakout_n).max().to_numpy()
    low20 = df["low"].rolling(20, min_periods=5).min().to_numpy()
    hh22 = df["high"].rolling(22, min_periods=5).max().to_numpy()
    sc = score.to_numpy()
    end = len(df) if end is None else end
    stop_m = p.stop_atr or STOP_ATR[p.horizon]
    pad = STRUCT_PAD[p.horizon]
    hold_bars = HORIZON_BARS[p.horizon]

    cash = p.capital
    equity = np.full(end - start, np.nan)
    in_mkt = np.zeros(end - start, bool)
    trades: list[Trade] = []
    pos = None  # dict with position state
    pending: list[tuple[str, float | None]] = []  # orders to execute at the next bar: (kind, limit)

    def buy(t, price, qty):
        nonlocal cash
        fill = price * (1 + slip)
        cost = trade_costs("buy", fill, qty, exchange, cfg).total
        cash -= fill * qty + cost
        return fill, cost

    def sell(t, price, qty):
        nonlocal cash
        fill = price * (1 - slip)
        cost = trade_costs("sell", fill, qty, exchange, cfg).total
        cash += fill * qty - cost
        return fill, cost

    def close_trade(t, price, reason):
        nonlocal pos
        fill, cost = sell(t, price, pos["qty"])
        pos["proceeds"] += fill * pos["qty"]
        pos["costs"] += cost
        pos["sold"] += pos["qty"]
        pos["qty"] = 0
        total_qty = pos["bought"]
        avg_entry = pos["spent"] / total_qty
        avg_exit = pos["proceeds"] / pos["sold"]
        pnl = pos["proceeds"] - pos["spent"] - pos["costs"]
        risk = pos["risk_ps"] * total_qty
        trades.append(Trade(entry_time=str(df.index[pos["t0"]]), exit_time=str(df.index[t]), entry_index=pos["t0"], exit_index=t,
                            avg_entry=avg_entry, avg_exit=avg_exit, quantity=total_qty, tranches=pos["n_tr"],
                            initial_stop=pos["stop0"], risk_per_share=pos["risk_ps"], pnl=pnl, costs=pos["costs"],
                            r_multiple=pnl / risk if risk > 0 else 0.0, hit_target1=pos["t1_done"],
                            stopped=reason == "stop" and not pos["t1_done"], exit_reason=reason, bars=t - pos["t0"]))
        pos = None

    for t in range(start, end):
        # ---- execute orders placed at t-1's close (market at open) ----
        for kind, _lim in pending:
            if kind == "enter" and pos is None:
                entry_px = o[t]
                atr_t = a[t - 1]
                structural = low20[t - 1] - pad * atr_t
                vol_stop = entry_px - stop_m * atr_t
                stop = min(structural, vol_stop)
                t2_lvl = prior_hi[t - 1]
                t2_lvl = t2_lvl if t2_lvl == t2_lvl and stop < t2_lvl < entry_px else entry_px - 0.5 * atr_t
                t3_lvl = entry_px + 1.5 * atr_t
                refs = [entry_px, t2_lvl, t3_lvl]
                per_unit = sum(w * (r - stop) for w, r in zip(TRANCHES, refs, strict=True))
                equity_now = cash
                n = int((equity_now * p.risk_pct / 100) // per_unit) if per_unit > 0 else 0
                n = min(n, int(equity_now // (t3_lvl * (1 + slip) * 1.002)))
                q1 = int(n * TRANCHES[0])
                if q1 <= 0:
                    continue
                fill, cost = buy(t, entry_px, q1)
                risk_ps = sum(w * (r - stop) for w, r in zip(TRANCHES, refs, strict=True))
                pos = dict(t0=t, qty=q1, bought=q1, spent=fill * q1, proceeds=0.0, sold=0, costs=cost, stop=stop, stop0=stop,
                           n=n, n_tr=1, t2=t2_lvl, t3=t3_lvl, t2_done=False, t3_done=False, entry=entry_px,
                           risk_ps=risk_ps, t1_done=False, t2x_done=False, t1_px=entry_px + p.target1_r * (entry_px - stop),
                           t2_px=entry_px + p.target2_r * (entry_px - stop), hh=entry_px, best=entry_px)
            elif kind == "t3" and pos is not None and not pos["t3_done"]:
                q = int(pos["n"] * TRANCHES[2])
                if q > 0 and cash >= o[t] * q * 1.01:
                    fill, cost = buy(t, o[t], q)
                    pos.update(qty=pos["qty"] + q, bought=pos["bought"] + q, spent=pos["spent"] + fill * q, costs=pos["costs"] + cost)
                    pos["n_tr"] += 1
                pos["t3_done"] = True
            elif kind == "exit" and pos is not None:
                close_trade(t, o[t], _lim)
        pending = []

        if pos is not None:
            # stop (resting): gap through -> fill at the open
            if lo[t] <= pos["stop"]:
                close_trade(t, min(o[t], pos["stop"]), "stop" if not pos["t1_done"] else "breakeven stop")
            else:
                # T2 resting limit at the throwback level (must stay above the stop)
                if not pos["t2_done"] and t > pos["t0"] and lo[t] <= pos["t2"] and pos["t2"] > pos["stop"]:
                    q = int(pos["n"] * TRANCHES[1])
                    px = min(o[t], pos["t2"])
                    if q > 0 and cash >= px * q * 1.01:
                        fill, cost = buy(t, px, q)
                        pos.update(qty=pos["qty"] + q, bought=pos["bought"] + q, spent=pos["spent"] + fill * q, costs=pos["costs"] + cost)
                        pos["n_tr"] += 1
                    pos["t2_done"] = True
                # targets (resting limits)
                if not pos["t1_done"] and h[t] >= pos["t1_px"]:
                    q = max(1, int(pos["qty"] * 0.33)) if pos["qty"] > 1 else 0
                    if q:
                        fill, cost = sell(t, max(o[t], pos["t1_px"]), q)
                        pos.update(qty=pos["qty"] - q, sold=pos["sold"] + q, proceeds=pos["proceeds"] + fill * q, costs=pos["costs"] + cost)
                    pos["t1_done"] = True
                    pos["stop"] = max(pos["stop"], pos["spent"] / pos["bought"])  # breakeven
                if pos["t1_done"] and not pos["t2x_done"] and h[t] >= pos["t2_px"]:
                    q = int(pos["qty"] * 0.5) if pos["qty"] > 1 else 0  # 33% of the original ≈ half of what remains
                    if q:
                        fill, cost = sell(t, max(o[t], pos["t2_px"]), q)
                        pos.update(qty=pos["qty"] - q, sold=pos["sold"] + q, proceeds=pos["proceeds"] + fill * q, costs=pos["costs"] + cost)
                    pos["t2x_done"] = True
                pos["best"] = max(pos["best"], h[t])
                # signals at the close for the next bar
                if pos["qty"] <= 0:
                    close_trade(t, c[t], "targets")
                else:
                    if not pos["t3_done"] and c[t] > pos["hh"] and c[t] >= pos["t3"] and sc[t] >= p.entry_score:
                        pending.append(("t3", None))
                    pos["hh"] = max(pos["hh"], h[t])
                    trail = {"Positional": hh22[t] - 3 * a22[t], "Swing": low20[t - 1] if t > 0 else -np.inf,
                             "Long-term": -np.inf}[p.horizon]
                    if p.horizon == "Long-term" and t - pos["t0"] > 5:
                        trail = ind_sma200_cache(df)[t]
                    if pos["t1_done"] and c[t] < trail:
                        pending.append(("exit", "trailing stop"))
                    elif t - pos["t0"] >= hold_bars and pos["best"] < pos["entry"] + pos["risk_ps"]:
                        pending.append(("exit", "time stop"))
                    elif sc[t] == sc[t] and sc[t] < 0:
                        pending.append(("exit", "thesis stop (score < 0)"))
        elif t < end - 1:
            if (sc[t] == sc[t] and sc[t] >= p.entry_score and prior_hi[t] == prior_hi[t] and c[t] > prior_hi[t]
                    and vol50[t] == vol50[t] and v[t] >= p.vol_mult * vol50[t]):
                pending.append(("enter", None))

        mv = pos["qty"] * c[t] if pos is not None else 0.0
        equity[t - start] = cash + mv
        in_mkt[t - start] = pos is not None
    if pos is not None:  # mark-to-market close at the last bar
        close_trade(end - 1, c[end - 1], "end of data")
        equity[-1] = cash
    return trades, equity, in_mkt


_SMA_CACHE: dict[int, np.ndarray] = {}


def ind_sma200_cache(df: pd.DataFrame) -> np.ndarray:
    key = id(df)
    if key not in _SMA_CACHE:
        _SMA_CACHE.clear()
        _SMA_CACHE[key] = ind.sma(df["close"], 200).to_numpy()
    return _SMA_CACHE[key]


# ------------------------------------------------------------------------------------------------ metrics


def metrics(df: pd.DataFrame, trades: list[Trade], equity: np.ndarray, in_mkt: np.ndarray, start: int, capital: float,
            periods_per_year: int = 252) -> Metrics:
    idx = df.index[start: start + len(equity)]
    eq = pd.Series(equity, index=idx).ffill()
    years = max((idx[-1] - idx[0]).days / 365.25, 1e-9)
    tot = eq.iloc[-1] / capital - 1
    rets = eq.pct_change().dropna()
    dd = eq / eq.cummax() - 1
    bh = df["close"].iloc[start: start + len(equity)]
    bh_ret = bh.iloc[-1] / bh.iloc[0] - 1
    downside = rets[rets < 0]
    wins = [t.pnl for t in trades if t.pnl > 0]
    losses = [t.pnl for t in trades if t.pnl <= 0]
    gross_loss = -sum(losses)
    return Metrics(start=str(idx[0].date()), end=str(idx[-1].date()), years=years, trades=len(trades),
                   cagr_pct=((1 + tot) ** (1 / years) - 1) * 100 if tot > -1 else -100.0, total_return_pct=tot * 100,
                   buy_hold_return_pct=bh_ret * 100, buy_hold_cagr_pct=((1 + bh_ret) ** (1 / years) - 1) * 100,
                   max_drawdown_pct=float(dd.min() * 100),
                   sharpe=float(rets.mean() / rets.std() * math.sqrt(periods_per_year)) if rets.std() > 0 else 0.0,
                   sortino=float(rets.mean() / downside.std() * math.sqrt(periods_per_year)) if len(downside) > 1 and downside.std() > 0 else 0.0,
                   win_rate_pct=len(wins) / len(trades) * 100 if trades else 0.0, avg_win=float(np.mean(wins)) if wins else 0.0,
                   avg_loss=float(np.mean(losses)) if losses else 0.0,
                   expectancy_r=float(np.mean([t.r_multiple for t in trades])) if trades else 0.0,
                   profit_factor=sum(wins) / gross_loss if gross_loss > 0 else None, exposure_pct=float(in_mkt.mean() * 100),
                   avg_holding_bars=float(np.mean([t.bars for t in trades])) if trades else 0.0,
                   total_costs=float(sum(t.costs for t in trades)))


def r_histogram(trades: list[Trade]) -> dict[str, int]:
    bins = [(-np.inf, -1.5), (-1.5, -0.5), (-0.5, 0.5), (0.5, 1.5), (1.5, 2.5), (2.5, 4), (4, np.inf)]
    labels = ["< -1.5R", "-1.5..-0.5R", "-0.5..0.5R", "0.5..1.5R", "1.5..2.5R", "2.5..4R", "> 4R"]
    out = dict.fromkeys(labels, 0)
    for t in trades:
        for (lo_, hi_), lab in zip(bins, labels, strict=True):
            if lo_ <= t.r_multiple < hi_:
                out[lab] += 1
    return out


def setup_stats(trades: list[Trade], source: str) -> SetupStats:
    n = len(trades)
    return SetupStats(trades=n, hit_rate=sum(t.hit_target1 for t in trades) / n if n else 0.0,
                      stop_rate=sum(t.stopped for t in trades) / n if n else 0.0, source=source)


def run_backtest(df: pd.DataFrame, bench: pd.DataFrame | None = None, params: Params | None = None, years: float | None = 10,
                 symbol: str = "", exchange: str = "NSE", score: pd.Series | None = None) -> BacktestResult:
    t0 = time.time()
    p = params or Params()
    if years:
        cut = df.index[-1] - pd.DateOffset(years=int(years)) - pd.DateOffset(days=400)  # + warm-up
        df = df[df.index >= cut]
    sc = score if score is not None else score_series(df, bench)
    start = min(len(df) - 2, max(200, int(np.argmax(sc.notna().to_numpy())) if sc.notna().any() else 200))
    if years:
        first = df.index.searchsorted(df.index[-1] - pd.DateOffset(years=int(years)))
        start = max(start, int(first))
    trades, eq, mkt = simulate(df, sc, p, start=start, exchange=exchange)
    m = metrics(df, trades, eq, mkt, start, p.capital)
    idx = df.index[start:]
    eqs = pd.Series(eq, index=idx).ffill()
    bh = df["close"].iloc[start:] / df["close"].iloc[start] * p.capital
    dd = eqs / eqs.cummax() - 1
    tsec = [int(pd.Timestamp(x).timestamp()) for x in idx]
    return BacktestResult(params=p.__dict__, metrics=m, trades=trades, equity=list(zip(tsec, eqs.round(2).tolist(), strict=True)),
                          buy_hold=list(zip(tsec, bh.round(2).tolist(), strict=True)),
                          drawdown=list(zip(tsec, (dd * 100).round(3).tolist(), strict=True)), r_distribution=r_histogram(trades),
                          setup_stats=setup_stats(trades, f"{symbol} {int(years or 0)}y backtest".strip()), elapsed_s=time.time() - t0)


# ------------------------------------------------------------------------------------------------ walk-forward


class WalkWindow(BaseModel):
    in_sample: str
    out_of_sample: str
    best_params: dict
    is_metrics: Metrics
    oos_metrics: Metrics


class WalkForwardResult(BaseModel):
    windows: list[WalkWindow]
    combos_tested: int
    is_summary: dict
    oos_summary: dict
    oos_trades: int
    overfit_warning: str | None
    elapsed_s: float


GRID = {"entry_score": [20.0, 30.0, 40.0], "breakout_n": [20, 55], "stop_atr": [2.0, 2.5, 3.0]}


def walk_forward(df: pd.DataFrame, bench: pd.DataFrame | None = None, base: Params | None = None, is_years: int = 3,
                 oos_years: int = 1, grid: dict | None = None, exchange: str = "NSE", score: pd.Series | None = None) -> WalkForwardResult:
    """Rolling walk-forward: optimise expectancy (R) on each in-sample window over the grid, then trade the next
    out-of-sample window with the chosen parameters only."""
    t0 = time.time()
    base = base or Params()
    g = grid or GRID
    sc = score if score is not None else score_series(df, bench)
    combos = [dict(zip(g, vals, strict=True)) for vals in itertools.product(*g.values())]
    first_valid = int(np.argmax(sc.notna().to_numpy()))
    dates = df.index
    win_start = dates[first_valid]
    windows: list[WalkWindow] = []
    oos_all: list[Trade] = []
    is_all: list[Metrics] = []
    while True:
        is_end = win_start + pd.DateOffset(years=is_years)
        oos_end = is_end + pd.DateOffset(years=oos_years)
        if oos_end > dates[-1] + pd.Timedelta(days=1):
            break
        i0, i1, i2 = dates.searchsorted(win_start), dates.searchsorted(is_end), dates.searchsorted(oos_end)
        best, best_val, best_m = None, -np.inf, None
        for cmb in combos:
            p = replace(base, **cmb)
            tr, eq, mk = simulate(df, sc, p, start=max(i0, 1), end=i1, exchange=exchange)
            val = np.mean([t.r_multiple for t in tr]) if len(tr) >= 3 else -np.inf
            if val > best_val or best is None:
                best, best_val = cmb, val
                best_m = metrics(df, tr, eq, mk, max(i0, 1), p.capital)
        p = replace(base, **best)
        tr, eq, mk = simulate(df, sc, p, start=i1, end=i2, exchange=exchange)
        om = metrics(df, tr, eq, mk, i1, p.capital)
        oos_all += tr
        is_all.append(best_m)
        windows.append(WalkWindow(in_sample=f"{dates[i0].date()}..{dates[i1 - 1].date()}", out_of_sample=f"{dates[i1].date()}..{dates[i2 - 1].date()}",
                                  best_params=best, is_metrics=best_m, oos_metrics=om))
        win_start = win_start + pd.DateOffset(years=oos_years)

    def summ(ms: list[Metrics], trades: int | None = None) -> dict:
        if not ms:
            return {}
        return {"windows": len(ms), "trades": trades if trades is not None else sum(m.trades for m in ms),
                "avg_cagr_pct": float(np.mean([m.cagr_pct for m in ms])), "avg_sharpe": float(np.mean([m.sharpe for m in ms])),
                "avg_expectancy_r": float(np.mean([m.expectancy_r for m in ms])), "worst_drawdown_pct": float(min(m.max_drawdown_pct for m in ms)),
                "avg_win_rate_pct": float(np.mean([m.win_rate_pct for m in ms]))}

    n_tr = len(oos_all)
    tested = len(combos) * max(1, len(windows))
    warn = None
    if n_tr == 0 or tested > n_tr / 2:
        warn = (f"{len(combos)} parameter combinations × {len(windows)} windows = {tested} tests against only {n_tr} out-of-sample trades: "
                "results are likely overfit; trust the out-of-sample column, not the in-sample one")
    return WalkForwardResult(windows=windows, combos_tested=len(combos), is_summary=summ(is_all), oos_summary=summ([w.oos_metrics for w in windows], n_tr),
                             oos_trades=n_tr, overfit_warning=warn, elapsed_s=time.time() - t0)


def pooled_stats(own: SetupStats, peers: list[SetupStats]) -> SetupStats:
    """SPEC 6.6: if the stock's own sample is under 30 trades, pool in sector peers."""
    if own.trades >= 30 or not peers:
        return own
    allx = [own, *peers]
    n = sum(s.trades for s in allx)
    if n == 0:
        return own
    return SetupStats(trades=n, hit_rate=sum(s.hit_rate * s.trades for s in allx) / n,
                      stop_rate=sum(s.stop_rate * s.trades for s in allx) / n, source=f"{own.source} + {len(peers)} sector peers")
