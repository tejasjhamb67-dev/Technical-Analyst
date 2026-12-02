"""Investment plan generator (SPEC Section 6) and live plan tracker.

Plans are long-only: Indian cash/delivery equity cannot be held short overnight, so a bearish or neutral
analysis returns "no trade" (with the levels that would change that) instead of a short plan.

Sizing guarantees (property-tested): total risk to the stop across all tranches never exceeds capital × r, the stop
is below every entry, tranche weights sum to 100%, and the position never exceeds the capital (no leverage).
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from . import indicators as ind

Horizon = Literal["Swing", "Positional", "Long-term"]
HORIZON_BARS = {"Swing": 10, "Positional": 40, "Long-term": 120}  # expected holding period (sessions)
STOP_ATR = {"Swing": 2.0, "Positional": 2.5, "Long-term": 3.0}  # volatility stop multiple
STRUCT_PAD = {"Swing": 0.25, "Positional": 0.35, "Long-term": 0.5}  # ATR beyond the support zone
TRANCHES = (0.40, 0.30, 0.30)
EXITS = (0.33, 0.33, 0.34)


class Tranche(BaseModel):
    name: str
    weight: float
    zone_low: float
    zone_high: float
    ref_price: float
    condition: str
    order_type: str
    quantity: int


class Exit(BaseModel):
    name: str
    weight: float
    price: float | None
    rule: str


class Sizing(BaseModel):
    capital: float
    risk_pct: float
    risk_budget: float
    avg_entry: float
    stop: float
    risk_per_share: float
    shares: int
    risk_amount: float
    deployed: float
    deployed_pct: float
    gap_95_pct: float
    gap_risk_shares: int
    gap_note: str
    heat_pct: float
    max_heat_pct: float


class Scenario(BaseModel):
    name: Literal["Bull", "Base", "Bear"]
    probability: float | None
    sample_size: int | None
    probability_source: str
    trigger: str
    trigger_level: float
    path: str
    targets: list[float]
    action: str


class Cone(BaseModel):
    sessions: int
    sigma_pct: float
    low_1s: float
    high_1s: float
    low_2s: float
    high_2s: float


class CalendarItem(BaseModel):
    date: str
    event: str
    in_horizon: bool


class SetupStats(BaseModel):
    """Backtest statistics of the same setup (filled by engine/backtest.py)."""

    trades: int
    hit_rate: float  # fraction of trades reaching target 1
    stop_rate: float  # fraction stopped out
    source: str  # e.g. "RELIANCE.NS 10y backtest" or "sector peers"


class Plan(BaseModel):
    status: Literal["trade", "no trade"]
    direction: Literal["long", "none"]
    horizon: Horizon
    horizon_reason: str
    bias: str
    thesis: list[str]
    no_trade_reasons: list[str] = []
    stop: float | None = None
    stop_detail: dict = {}
    reward_risk_t1: float | None = None
    entries: list[Tranche] = []
    exits: list[Exit] = []
    sizing: Sizing | None = None
    time_stop: str = ""
    thesis_stop: str = ""
    scenarios: list[Scenario] = []
    cone: list[Cone] = []
    calendar: list[CalendarItem] = []
    notes: list[str] = Field(default_factory=list)


def infer_horizon(primary_sub: float, intermediate_sub: float, total: float) -> tuple[Horizon, str]:
    if primary_sub >= 0.5 and intermediate_sub >= 0.3 and total >= 60:
        return "Long-term", "weekly and daily strongly aligned with a strong-bullish score"
    if primary_sub > 0.2 and intermediate_sub > 0.2:
        return "Positional", "weekly and daily trends agree"
    return "Swing", "only the daily timeframe supports the trade"


def gap_percentile(df: pd.DataFrame, q: float = 95, lookback: int = 750) -> float:
    """95th percentile of adverse (down) overnight gaps, as a positive fraction."""
    d = df.iloc[-lookback:]
    gaps = (d["open"] / d["close"].shift(1) - 1).dropna()
    down = (-gaps.clip(upper=0)).to_numpy()
    return float(np.percentile(down, q)) if len(down) else 0.0


def nse_monthly_expiry(d: date) -> date:
    """Last Tuesday of the month (NSE equity-derivative monthly expiry since September 2025)."""
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - 1) % 7)


def cone(price: float, close: pd.Series, horizons=(5, 20, 60)) -> list[Cone]:
    sd = float(np.log(close / close.shift(1)).iloc[-60:].std(ddof=1))
    out = []
    for n in horizons:
        s = sd * math.sqrt(n)
        out.append(Cone(sessions=n, sigma_pct=s * 100, low_1s=price * (1 - s), high_1s=price * (1 + s),
                        low_2s=price * (1 - 2 * s), high_2s=price * (1 + 2 * s)))
    return out


def build_plan(analysis, daily: pd.DataFrame, capital: float = 1_000_000, risk_pct: float = 1.0,
               horizon: Horizon | None = None, max_heat_pct: float = 6.0, setup_stats: SetupStats | None = None,
               today: date | None = None, open_heat_pct: float = 0.0) -> Plan:
    """`analysis` is an engine.analysis.Analysis. `open_heat_pct` is risk already open in other positions."""
    sc = analysis.score
    comps = {c.key: c for c in sc.components}
    h_inferred, h_reason = infer_horizon(comps["primary_trend"].sub_score, comps["intermediate_trend"].sub_score, sc.total)
    hz: Horizon = horizon or h_inferred
    reason = h_reason if horizon is None else "chosen by user"
    price, atr = analysis.price, analysis.atr
    lv = analysis.levels
    supports = sorted(lv.support, key=lambda z: -z.mid)
    resists = sorted(lv.resistance, key=lambda z: z.mid)
    thesis = sc.top_evidence[:3]
    today = today or pd.Timestamp(daily.index[-1]).date()
    plan = Plan(status="trade", direction="long", horizon=hz, horizon_reason=reason,
                bias=f"{sc.verdict} ({sc.total:+.0f}), confidence {sc.confidence}", thesis=thesis)
    plan.cone = cone(price, daily["close"])
    plan.calendar = _calendar(analysis, today, HORIZON_BARS[hz])

    if sc.total < 20:
        plan.status, plan.direction = "no trade", "none"
        plan.no_trade_reasons.append(f"score {sc.total:+.0f} is below +20: no long setup (cash equity is long-only)")
        if resists:
            plan.no_trade_reasons.append(f"would turn constructive on a close above {resists[0].high:.2f} with the score ≥ +20")
        plan.scenarios = _scenarios(analysis, price, atr, None, None, resists, supports, setup_stats)
        return plan
    if open_heat_pct + risk_pct > max_heat_pct:
        plan.status, plan.direction = "no trade", "none"
        plan.no_trade_reasons.append(f"portfolio heat {open_heat_pct:.1f}% + {risk_pct:.1f}% exceeds the {max_heat_pct:.1f}% limit")
        return plan

    # ---------------- entries ----------------
    at_support = supports and (price - supports[0].high) <= 1.0 * atr
    bull_candle = [c for c in analysis.candles if c.direction == "bullish" and c.confirmed and c.index >= len(daily) - 5]
    breakout = next((p for p in analysis.patterns if p.direction == "bullish" and p.status == "forming"), None)
    if at_support and bull_candle:
        t1_ref = price
        t1 = Tranche(name="T1", weight=TRANCHES[0], zone_low=supports[0].low, zone_high=price + 0.1 * atr, ref_price=t1_ref,
                     condition=f"confirmed {bull_candle[-1].name} at support {supports[0].low:.2f}–{supports[0].high:.2f} with score ≥ +20",
                     order_type="limit", quantity=0)
        trigger = price
    else:
        trigger = breakout.breakout_level if breakout and breakout.breakout_level > price else (
            resists[0].high if resists and resists[0].high - price <= 3 * atr else price)
        trigger = max(trigger, price)
        t1_ref = trigger + 0.1 * atr
        t1 = Tranche(name="T1", weight=TRANCHES[0], zone_low=trigger, zone_high=trigger + 0.25 * atr, ref_price=t1_ref,
                     condition=f"daily close above {trigger:.2f} on ≥1.5× the 50-day average volume"
                     + (f" ({breakout.name} breakout)" if breakout and trigger == breakout.breakout_level else ""),
                     order_type="stop-limit (GTT buy-stop)" if trigger > price else "limit", quantity=0)
    first_sup_below = next((z for z in supports if z.high < t1_ref), None)
    leg = analysis.fibonacci
    fib50 = next((x.price for x in leg.levels if x.kind == "retracement" and x.ratio == 0.5), None) if leg.direction == "up" else None
    t2_low = max([v for v in (first_sup_below.mid if first_sup_below else None, fib50, t1_ref - 1.5 * atr) if v is not None and v < t1_ref],
                 default=t1_ref - 1.5 * atr)
    t2_high = max(t2_low + 0.1 * atr, min(t1_ref, trigger))
    t2 = Tranche(name="T2", weight=TRANCHES[1], zone_low=t2_low, zone_high=t2_high, ref_price=(t2_low + t2_high) / 2,
                 condition="pullback/throwback to the breakout level, first support or the 38.2–50% retracement that holds as a higher low",
                 order_type="limit (GTT)", quantity=0)
    t3_level = max(t1_ref + 1.5 * atr, (analysis.structure_daily.last_swing_high.price
                                        if analysis.structure_daily.last_swing_high and analysis.structure_daily.last_swing_high.price > t1_ref else 0))
    t3 = Tranche(name="T3", weight=TRANCHES[2], zone_low=t3_level, zone_high=t3_level + 0.25 * atr, ref_price=t3_level + 0.1 * atr,
                 condition="daily close above the post-entry swing high with the score still ≥ +20 (level shown is the current estimate)",
                 order_type="stop-limit (GTT buy-stop)", quantity=0)
    entries = [t1, t2, t3]

    # ---------------- stop ----------------
    lowest_entry = min(t.zone_low for t in entries)
    struct_zone = next((z for z in supports if z.high < lowest_entry), None)
    structural = (struct_zone.low - STRUCT_PAD[hz] * atr) if struct_zone else lowest_entry - STRUCT_PAD[hz] * atr
    volatility = t1_ref - STOP_ATR[hz] * atr
    stop = min(structural, volatility, lowest_entry - 0.1 * atr)
    if stop <= 0:
        stop = lowest_entry * 0.5
    plan.stop = round(stop, 2)
    plan.stop_detail = {"structural": structural, "structural_zone": [struct_zone.low, struct_zone.high] if struct_zone else None,
                        "volatility": volatility, "atr": atr, "rule": f"wider of structural (support − {STRUCT_PAD[hz]}×ATR) "
                        f"and volatility ({STOP_ATR[hz]}×ATR) stops"}

    # ---------------- reward : risk ----------------
    first_res = next((z for z in resists if z.low > t1_ref), None)
    risk_ps = t1_ref - stop
    if first_res is not None:
        plan.reward_risk_t1 = (first_res.low - t1_ref) / risk_ps
        if plan.reward_risk_t1 < 2:
            plan.status, plan.direction = "no trade", "none"
            plan.no_trade_reasons.append(f"reward to the first resistance ({first_res.low:.2f}) is only {plan.reward_risk_t1:.2f}R (< 2R) "
                                         f"from entry {t1_ref:.2f} with stop {stop:.2f}")
    else:
        plan.notes.append("no resistance above: price is in blue-sky territory; T1 uses 2R")

    # ---------------- exits ----------------
    tgt1 = first_res.low if first_res is not None and first_res.low >= t1_ref + 1.5 * risk_ps else t1_ref + 2 * risk_ps
    cands = [p.target for p in analysis.patterns if p.direction == "bullish" and p.target > tgt1]
    ext = next((x.price for x in leg.levels if x.kind == "extension" and abs(x.ratio - 1.618) < 1e-9 and x.price > tgt1), None)
    if ext:
        cands.append(ext)
    if cands and resists:
        tgt2 = min(cands, key=lambda c: min(abs(c - z.mid) for z in resists))
    else:
        tgt2 = cands[0] if cands else tgt1 + (tgt1 - t1_ref)
    trail = {"Positional": "Chandelier exit: highest high(22) − 3×ATR(22)", "Swing": "the 20-day low or Supertrend(10,3), whichever is higher",
             "Long-term": "a weekly close below the 40-week moving average"}[hz]
    plan.exits = [Exit(name="Target 1", weight=EXITS[0], price=round(tgt1, 2), rule="book 33% at the first resistance zone / 1.5–2R, then move the stop to breakeven"),
                  Exit(name="Target 2", weight=EXITS[1], price=round(tgt2, 2), rule="book 33% at the pattern measured target or Fib 161.8% (whichever sits nearer a resistance zone)"),
                  Exit(name="Runner", weight=EXITS[2], price=round(trail_level(daily, hz), 2), rule=f"trail with {trail} (current level shown)")]
    plan.time_stop = f"exit if price has not made 1R of progress within {HORIZON_BARS[hz]} sessions"
    plan.thesis_stop = "exit if the composite score falls below 0 or a bearish pattern is confirmed"

    # ---------------- sizing ----------------
    budget = capital * risk_pct / 100
    per_unit_risk = sum(t.weight * (t.ref_price - stop) for t in entries)
    avg_entry = sum(t.weight * t.ref_price for t in entries)
    n = int(budget // per_unit_risk) if per_unit_risk > 0 else 0
    n = min(n, int(capital // max(t.zone_high for t in entries)))  # never exceed capital even if every tranche fills high
    qty = [int(math.floor(n * t.weight)) for t in entries]
    for t, q in zip(entries, qty, strict=True):
        t.quantity = q
    shares = sum(qty)
    risk_amt = sum(q * (t.ref_price - stop) for q, t in zip(qty, entries, strict=True))
    g95 = gap_percentile(daily)
    gap_loss = (avg_entry - stop) + stop * g95
    gap_shares = int(budget // gap_loss) if gap_loss > 0 else 0
    deployed = sum(q * t.ref_price for q, t in zip(qty, entries, strict=True))
    plan.entries = entries
    plan.sizing = Sizing(capital=capital, risk_pct=risk_pct, risk_budget=budget, avg_entry=avg_entry, stop=stop,
                         risk_per_share=avg_entry - stop, shares=shares, risk_amount=risk_amt, deployed=deployed,
                         deployed_pct=deployed / capital * 100, gap_95_pct=g95 * 100, gap_risk_shares=gap_shares,
                         gap_note=f"size assuming a gap through the stop equal to the 95th-percentile overnight gap ({g95 * 100:.2f}%)",
                         heat_pct=open_heat_pct + risk_amt / capital * 100, max_heat_pct=max_heat_pct)
    plan.notes.append("never average down below the stop")
    plan.scenarios = _scenarios(analysis, price, atr, trigger, stop, resists, supports, setup_stats, tgt1, tgt2)
    return plan


def trail_level(daily: pd.DataFrame, hz: Horizon) -> float:
    if hz == "Positional":
        a22 = ind.atr(daily, 22).iloc[-1]
        return float(daily["high"].iloc[-22:].max() - 3 * a22)
    if hz == "Swing":
        st = ind.supertrend(daily)
        lo20 = float(daily["low"].iloc[-20:].min())
        v = st["supertrend"].iloc[-1]
        return max(lo20, float(v)) if st["supertrend_dir"].iloc[-1] == 1 else lo20
    from backend.data.resample import resample_ohlcv

    w = resample_ohlcv(daily, "1wk", "UTC")
    return float(ind.sma(w["close"], 40).iloc[-1])


def _scenarios(analysis, price, atr, trigger, stop, resists, supports, stats: SetupStats | None, tgt1=None, tgt2=None) -> list[Scenario]:
    if stats and stats.trades > 0:
        p_bull, p_bear = stats.hit_rate, stats.stop_rate
        p_base = max(0.0, 1 - p_bull - p_bear)
        src, n = stats.source, stats.trades
    else:
        p_bull = p_bear = p_base = None
        src, n = "pending backtest (run the Backtest tab)", None
    up_trig = trigger if trigger else (resists[0].high if resists else price + atr)
    dn_trig = stop if stop else (supports[0].low if supports else price - 2 * atr)
    up_t = [v for v in (tgt1, tgt2) if v] or [z.mid for z in resists[:2]] or [price + 3 * atr]
    dn_t = [z.mid for z in supports if z.mid < dn_trig][:2] or [dn_trig - 2 * atr]
    rng_lo = supports[0].low if supports else price - 2 * atr
    rng_hi = resists[0].high if resists else price + 2 * atr
    return [
        Scenario(name="Bull", probability=p_bull, sample_size=n, probability_source=src,
                 trigger=f"daily close above {up_trig:.2f}", trigger_level=round(up_trig, 2),
                 path="breakout, possible throwback to the breakout level, then trend continuation",
                 targets=[round(x, 2) for x in up_t], action="T1 on the trigger, T2 on a holding throwback, T3 above the post-entry high; book at targets"),
        Scenario(name="Base", probability=p_base, sample_size=n, probability_source=src,
                 trigger=f"price holds between {rng_lo:.2f} and {rng_hi:.2f}", trigger_level=round(rng_hi, 2),
                 path="range-bound consolidation between the nearest support and resistance zones",
                 targets=[round(rng_lo, 2), round(rng_hi, 2)], action="no new tranches; keep orders working; time stop applies"),
        Scenario(name="Bear", probability=p_bear, sample_size=n, probability_source=src,
                 trigger=f"daily close below {dn_trig:.2f}", trigger_level=round(dn_trig, 2),
                 path="support fails and price heads to the next support zones",
                 targets=[round(x, 2) for x in dn_t], action="exit all tranches at the stop; cancel pending entries"),
    ]


def _calendar(analysis, today: date, horizon_bars: int) -> list[CalendarItem]:
    end = today + timedelta(days=int(horizon_bars * 1.45))
    items: list[CalendarItem] = []
    if analysis.next_results_date:
        d = date.fromisoformat(analysis.next_results_date)
        items.append(CalendarItem(date=str(d), event="quarterly results (Yahoo earnings calendar)", in_horizon=d <= end))
    if analysis.currency == "INR":
        fno = analysis.india.fno if analysis.india and analysis.india.fno else None
        exp = date.fromisoformat(fno.future_expiry) if fno and fno.future_expiry else nse_monthly_expiry(today)
        if exp < today:
            exp = nse_monthly_expiry(today + timedelta(days=28))
        items.append(CalendarItem(date=str(exp), event="F&O monthly expiry" + (" (from F&O bhavcopy)" if fno else " (last Tuesday rule)"),
                                  in_horizon=exp <= end))
        for m in (3, 9):
            y = today.year + (1 if (today.month, today.day) > (m, 28) else 0)
            reb = date(y, m, 28)
            last_fri = nse_monthly_expiry(reb)  # approx: last trading days of March/September
            items.append(CalendarItem(date=str(last_fri), event="Nifty index semi-annual rebalancing (effective end of month, approx.)",
                                      in_horizon=last_fri <= end))
    return sorted(items, key=lambda i: i.date)


# ------------------------------------------------------------------------------------------------ live tracker


class TrancheStatus(BaseModel):
    name: str
    taken: bool
    quantity: int
    entry: float | None
    pnl: float | None
    pnl_pct: float | None


class TrackerAlert(BaseModel):
    kind: Literal["entry_zone", "target", "stop", "score_band"]
    message: str


class TrackerState(BaseModel):
    price: float
    tranches: list[TrancheStatus]
    open_quantity: int
    unrealised_pnl: float
    distance_to_stop_pct: float | None
    distance_to_targets_pct: list[float | None]
    next_rule: str
    alerts: list[TrackerAlert]


def track(plan: Plan, taken: dict[str, float], price: float, score_now: float | None = None, score_prev: float | None = None) -> TrackerState:
    """`taken` maps tranche name → actual fill price for tranches the user marked as taken."""
    rows, alerts = [], []
    pnl_total, qty_open = 0.0, 0
    for t in plan.entries:
        if t.name in taken:
            e = taken[t.name]
            pnl = (price - e) * t.quantity
            rows.append(TrancheStatus(name=t.name, taken=True, quantity=t.quantity, entry=e, pnl=pnl, pnl_pct=(price / e - 1) * 100))
            pnl_total += pnl
            qty_open += t.quantity
        else:
            rows.append(TrancheStatus(name=t.name, taken=False, quantity=t.quantity, entry=None, pnl=None, pnl_pct=None))
            if t.zone_low <= price <= t.zone_high:
                alerts.append(TrackerAlert(kind="entry_zone", message=f"price {price:.2f} is inside the {t.name} zone {t.zone_low:.2f}–{t.zone_high:.2f}"))
    stop = plan.stop
    if stop is not None and price <= stop and qty_open:
        alerts.append(TrackerAlert(kind="stop", message=f"price {price:.2f} hit the stop {stop:.2f}: exit all tranches"))
    for x in plan.exits[:2]:
        if x.price and price >= x.price and qty_open:
            alerts.append(TrackerAlert(kind="target", message=f"{x.name} {x.price:.2f} reached: book {x.weight:.0%}"))
    if score_now is not None and score_prev is not None:
        from .score import verdict_for

        if verdict_for(score_now) != verdict_for(score_prev):
            alerts.append(TrackerAlert(kind="score_band", message=f"score moved from {verdict_for(score_prev)} to {verdict_for(score_now)}"))
    if not qty_open:
        pending = [t for t in plan.entries if t.name not in taken]
        nxt = f"waiting for {pending[0].name}: {pending[0].condition}" if pending else "no tranches"
    elif any(a.kind == "stop" for a in alerts):
        nxt = "stop hit: exit"
    else:
        t1 = plan.exits[0].price
        nxt = f"hold; next: Target 1 at {t1:.2f} (then stop to breakeven)" if t1 and price < t1 else "trail the runner"
    return TrackerState(price=price, tranches=rows, open_quantity=qty_open, unrealised_pnl=pnl_total,
                        distance_to_stop_pct=(price / stop - 1) * 100 if stop else None,
                        distance_to_targets_pct=[(x.price / price - 1) * 100 if x.price else None for x in plan.exits[:2]],
                        next_rule=nxt, alerts=alerts)
