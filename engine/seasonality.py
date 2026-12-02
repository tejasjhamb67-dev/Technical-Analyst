"""Seasonality (SPEC 4.13): month-of-year average returns and hit rates, and price behaviour around results dates."""

from __future__ import annotations

import pandas as pd
from pydantic import BaseModel

SESSION_CLOSE = {"Asia/Kolkata": (15, 30), "America/New_York": (16, 0)}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


class MonthStat(BaseModel):
    month: str
    mean_pct: float | None
    median_pct: float | None
    hit_rate_pct: float | None
    years: int


class ResultsReaction(BaseModel):
    events: int
    avg_move_pct: float | None  # close before → close after the results day
    avg_abs_move_pct: float | None
    up_pct: float | None
    avg_pre_5d_pct: float | None
    avg_post_5d_pct: float | None
    next_date: str | None
    last_date: str | None


class SeasonalityResult(BaseModel):
    years: int
    sufficient: bool  # at least 10 years of history
    months: list[MonthStat]
    heatmap: dict[str, dict[str, float]]  # year -> month -> return %
    current_month: MonthStat | None
    results: ResultsReaction | None = None


def monthly_returns(close: pd.Series, tz: str) -> pd.Series:
    local = close.copy()
    local.index = local.index.tz_convert(tz).tz_localize(None) if local.index.tz is not None else local.index
    m = local.groupby(local.index.to_period("M")).last()
    return m.pct_change().dropna() * 100  # the last value is month-to-date


def analyze_seasonality(close: pd.Series, tz: str, results_dates: list[pd.Timestamp] | None = None,
                        now: pd.Timestamp | None = None) -> SeasonalityResult:
    r = monthly_returns(close, tz)
    complete = r.iloc[:-1] if len(r) else r  # exclude the in-progress month from the statistics
    months = []
    for i, name in enumerate(MONTHS, 1):
        s = complete[complete.index.month == i]
        months.append(MonthStat(month=name, mean_pct=float(s.mean()) if len(s) else None,
                                median_pct=float(s.median()) if len(s) else None,
                                hit_rate_pct=float((s > 0).mean() * 100) if len(s) else None, years=len(s)))
    heat: dict[str, dict[str, float]] = {}
    for p, v in r.items():
        heat.setdefault(str(p.year), {})[MONTHS[p.month - 1]] = round(float(v), 2)
    years = len({p.year for p in complete.index})
    now = now or pd.Timestamp(close.index[-1])
    cur = months[pd.Timestamp(now).tz_convert(tz).month - 1] if pd.Timestamp(now).tzinfo else months[pd.Timestamp(now).month - 1]
    res = results_reaction(close, tz, results_dates, now) if results_dates else None
    return SeasonalityResult(years=years, sufficient=years >= 10, months=months, heatmap=heat, current_month=cur, results=res)


def results_reaction(close: pd.Series, tz: str, dates: list[pd.Timestamp], now: pd.Timestamp) -> ResultsReaction:
    """For each past results date: move from the close before the announcement day to the close of the first full
    session after it (covers both pre-market and after-hours announcements), plus 5-day drift before and after."""
    local = close.copy()
    local.index = local.index.tz_convert(tz).tz_localize(None).normalize()
    local = local[~local.index.duplicated(keep="last")]
    days = local.index
    moves, pre, post = [], [], []
    now_local = pd.Timestamp(now).tz_convert(tz).tz_localize(None) if pd.Timestamp(now).tzinfo else pd.Timestamp(now)
    past = sorted(pd.Timestamp(d).tz_convert(tz).tz_localize(None) if pd.Timestamp(d).tzinfo else pd.Timestamp(d) for d in dates)
    future = [d for d in past if d > now_local]
    past = [d for d in past if d <= now_local]
    ch, cm = SESSION_CLOSE.get(tz, (16, 0))
    for d in past:
        i = days.searchsorted(d.normalize())  # first session on/after the announcement date
        if i < 6 or i + 6 >= len(days):
            continue
        before, after = local.iloc[i - 1], local.iloc[i + 1] if (d.hour, d.minute) >= (ch, cm) and days[i] == d.normalize() else local.iloc[i]
        moves.append((after / before - 1) * 100)
        pre.append((local.iloc[i - 1] / local.iloc[i - 6] - 1) * 100)
        post.append((local.iloc[i + 5] / local.iloc[i] - 1) * 100)
    s = pd.Series(moves, dtype=float)
    return ResultsReaction(events=len(s), avg_move_pct=float(s.mean()) if len(s) else None,
                           avg_abs_move_pct=float(s.abs().mean()) if len(s) else None,
                           up_pct=float((s > 0).mean() * 100) if len(s) else None,
                           avg_pre_5d_pct=float(pd.Series(pre).mean()) if pre else None,
                           avg_post_5d_pct=float(pd.Series(post).mean()) if post else None,
                           next_date=str(future[0].date()) if future else None,
                           last_date=str(past[-1].date()) if past else None)
