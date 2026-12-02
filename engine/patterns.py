"""Rule-based chart-pattern detectors with explicit geometric tolerances (SPEC 4.4).

Every detector works on ATR-ZigZag swing points (pattern scale k = 1.5 by default) or on raw bars, and
returns `Pattern`s evaluated by one shared lifecycle:

- **forming**: the pattern is complete but price has not closed beyond the breakout level.
- **confirmed**: a close beyond the breakout level. `volume_confirmed` means breakout-bar volume ≥ 1.5× its
  50-bar average.
- **target hit**: price reached the measured target after the breakout.
- **failed**: invalidated before the breakout, or (Bulkowski's definition) price moved less than 5% beyond the
  breakout before closing back through the breakout level.

Each pattern carries Bulkowski reliability info from `engine/data/bulkowski.json`.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from functools import lru_cache
from importlib import resources
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel

from . import indicators as ind
from .overlay import Overlay, Point, ts
from .structure import Swing, zigzag

Status = Literal["forming", "confirmed", "failed", "target hit"]
Dir = Literal["bullish", "bearish", "neutral"]

MAX_WAIT = 60  # bars after completion to wait for a breakout before a forming pattern is dropped
FAIL_PCT = 0.05  # Bulkowski: a breakout that fails to move 5% before reversing has failed
VOL_MULT = 1.5


@lru_cache
def bulkowski() -> dict:
    """Bulkowski statistics with performance_rank (by average move) and failure_rank (by failure rate) computed
    within the table, separately for upward (bullish) and downward (bearish) breakouts."""
    raw = json.loads(resources.files("engine").joinpath("data/bulkowski.json").read_text())
    table = {k: v for k, v in raw.items() if not k.startswith("_")}
    for side in ("bullish", "bearish"):
        rows = [(k, v[side]) for k, v in table.items() if side in v]
        n = len(rows)
        for rank, (_, st) in enumerate(sorted(rows, key=lambda r: -r[1]["avg_move_pct"]), 1):
            st["performance_rank"], st["performance_rank_of"] = rank, n
        for rank, (_, st) in enumerate(sorted(rows, key=lambda r: r[1]["failure_rate_pct"]), 1):
            st["failure_rank"], st["failure_rank_of"] = rank, n
    for v in table.values():
        for st in v.values():
            st["source"] = raw["_meta"]["source"]
            st["approximate"] = raw["_meta"]["approximate"]
    return table


class KeyPoint(BaseModel):
    index: int
    time: int
    price: float
    label: str


class Pattern(BaseModel):
    name: str
    key: str  # key into bulkowski.json
    direction: Dir
    status: Status
    start_index: int
    end_index: int
    points: list[KeyPoint]
    breakout_level: float  # level at the end of the pattern (or at the breakout bar)
    breakout_index: int | None = None
    breakout_time: int | None = None
    volume_confirmed: bool | None = None
    target: float
    invalidation: float
    height: float
    lines: list[list[KeyPoint]] = []  # neckline / boundary lines to draw
    reliability: dict = {}
    explain: str = ""


# ------------------------------------------------------------------------------------------------ lifecycle


class _Ctx:
    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.o, self.h, self.l, self.c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self.v = df["volume"].to_numpy(float)
        self.atr = ind.atr(df, 14).bfill().to_numpy()
        self.vol50 = df["volume"].shift(1).rolling(50, min_periods=10).mean().to_numpy()
        self.n = len(df)
        self.t = [ts(x) for x in df.index]

    def kp(self, i: int, price: float, label: str) -> KeyPoint:
        return KeyPoint(index=int(i), time=self.t[int(i)], price=float(price), label=label)


def _lifecycle(x: _Ctx, end: int, direction: Dir, up_line: Callable[[int], float] | None, down_line: Callable[[int], float] | None,
               up_target: Callable[[float], float] | None, down_target: Callable[[float], float] | None,
               invalid_up: float | None, invalid_down: float | None) -> dict | None:
    """Scan bars after `end` for a breakout and classify the status. For directional patterns only the matching
    line/target/invalidation is used; neutral patterns take the direction of the first breakout."""
    status: Status = "forming"
    b_idx = None
    d = direction
    for b in range(end + 1, x.n):
        if d in ("bullish", "neutral") and up_line is not None and x.c[b] > up_line(b):
            b_idx, d = b, "bullish"
            break
        if d in ("bearish", "neutral") and down_line is not None and x.c[b] < down_line(b):
            b_idx, d = b, "bearish"
            break
        if d == "bullish" and invalid_up is not None and x.c[b] < invalid_up:
            return {"status": "failed", "direction": d, "breakout_index": None, "level": up_line(b) if up_line else 0.0,
                    "why": "closed below the invalidation level before breaking out"}
        if d == "bearish" and invalid_down is not None and x.c[b] > invalid_down:
            return {"status": "failed", "direction": d, "breakout_index": None, "level": down_line(b) if down_line else 0.0,
                    "why": "closed above the invalidation level before breaking down"}
    if b_idx is None:
        if x.n - 1 - end > MAX_WAIT:
            return None  # stale: never broke out
        line = up_line if d == "bullish" else down_line if d == "bearish" else (up_line or down_line)
        return {"status": status, "direction": d, "breakout_index": None, "level": line(x.n - 1) if line else 0.0,
                "why": "awaiting a close beyond the breakout level"}
    level = up_line(b_idx) if d == "bullish" else down_line(b_idx)
    target = (up_target or (lambda lv: lv))(level) if d == "bullish" else (down_target or (lambda lv: lv))(level)
    status, why = "confirmed", "closed beyond the breakout level"
    best = level
    for j in range(b_idx, x.n):
        if d == "bullish":
            best = max(best, x.h[j])
            if x.h[j] >= target:
                status, why = "target hit", f"reached target {target:.2f}"
                break
            if j > b_idx and x.c[j] < level and best < level * (1 + FAIL_PCT):
                status, why = "failed", "reversed below the breakout before moving 5% beyond it"
                break
        else:
            best = min(best, x.l[j])
            if x.l[j] <= target:
                status, why = "target hit", f"reached target {target:.2f}"
                break
            if j > b_idx and x.c[j] > level and best > level * (1 - FAIL_PCT):
                status, why = "failed", "reversed above the breakdown before moving 5% beyond it"
                break
    vol_ok = bool(x.vol50[b_idx] == x.vol50[b_idx] and x.v[b_idx] >= VOL_MULT * x.vol50[b_idx])
    return {"status": status, "direction": d, "breakout_index": b_idx, "level": level, "target": target, "volume": vol_ok, "why": why}


def _make(x: _Ctx, name: str, key: str, direction: Dir, start: int, end: int, points: list[KeyPoint], height: float,
          up_line=None, down_line=None, up_target=None, down_target=None, invalid_up=None, invalid_down=None,
          lines: list[list[KeyPoint]] | None = None, note: str = "") -> Pattern | None:
    lc = _lifecycle(x, end, direction, up_line, down_line, up_target, down_target, invalid_up, invalid_down)
    if lc is None:
        return None
    d = lc["direction"]
    level = lc["level"]
    if "target" in lc:
        target = lc["target"]
    elif d == "bullish" and up_target:
        target = up_target(level)
    elif d == "bearish" and down_target:
        target = down_target(level)
    else:  # neutral and still forming: report the upside projection
        target = up_target(level) if up_target else level
    invalidation = invalid_up if d == "bullish" else invalid_down if d == "bearish" else (invalid_up or invalid_down or level)
    b = lc.get("breakout_index")
    rel = bulkowski().get(key, {})
    bk = rel.get(d) or next(iter(rel.values()), {})
    return Pattern(name=name, key=key, direction=d, status=lc["status"],
                   start_index=start, end_index=end, points=points, breakout_level=float(level), breakout_index=b,
                   breakout_time=x.t[b] if b is not None else None, volume_confirmed=lc.get("volume"),
                   target=float(target), invalidation=float(invalidation if invalidation is not None else level),
                   height=float(height), lines=lines or [], reliability=bk,
                   explain=f"{name}: {note}. Status {lc['status']} — {lc['why']}.")


def _line(i1: int, p1: float, i2: int, p2: float) -> Callable[[int], float]:
    slope = (p2 - p1) / (i2 - i1) if i2 != i1 else 0.0
    return lambda i: p1 + slope * (i - i1)


def _close(a: float, b: float, tol: float) -> bool:
    return abs(a - b) <= tol


# ------------------------------------------------------------------------------------------------ swing patterns


def double_triple(x: _Ctx, sw: list[Swing], pct: float = 0.03) -> list[Pattern]:
    out: list[Pattern] = []
    for kind in ("H", "L"):
        top = kind == "H"
        for j in range(len(sw)):
            # triple first (needs five alternating swings ending at sw[j])
            for count in (3, 2):
                span = 2 * count - 1
                if j - span + 1 < 0:
                    continue
                seq = sw[j - span + 1: j + 1]
                if seq[0].kind != kind:
                    continue
                peaks, valleys = seq[0::2], seq[1::2]
                ref = max(p.price for p in peaks) if top else min(p.price for p in peaks)
                if not all(_close(p.price, ref, pct * ref) for p in peaks):
                    continue
                a = x.atr[seq[-1].index]
                trough = min(v.price for v in valleys) if top else max(v.price for v in valleys)
                depth = (min(p.price for p in peaks) - trough) if top else (trough - max(p.price for p in peaks))
                if depth < 3 * a or seq[-1].index - seq[0].index < 10:
                    continue
                name = ("triple" if count == 3 else "double") + (" top" if top else " bottom")
                key = name.replace(" ", "_")
                pts = [x.kp(p.index, p.price, f"{'T' if top else 'B'}{i + 1}") for i, p in enumerate(peaks)] + \
                      [x.kp(v.index, v.price, "valley" if top else "peak") for v in valleys]
                lvl = trough
                end = seq[-1].index
                if top:
                    p = _make(x, name, key, "bearish", seq[0].index, end, pts, depth, down_line=lambda i, lv=lvl: lv,
                              down_target=lambda lv, h=depth: lv - h, invalid_down=ref + 0.5 * a,
                              lines=[[x.kp(seq[0].index, lvl, "confirmation"), x.kp(end, lvl, "")]],
                              note=f"{count} highs within {pct:.0%} near {ref:.2f}, confirmation line {lvl:.2f}")
                else:
                    p = _make(x, name, key, "bullish", seq[0].index, end, pts, depth, up_line=lambda i, lv=lvl: lv,
                              up_target=lambda lv, h=depth: lv + h, invalid_up=ref - 0.5 * a,
                              lines=[[x.kp(seq[0].index, lvl, "confirmation"), x.kp(end, lvl, "")]],
                              note=f"{count} lows within {pct:.0%} near {ref:.2f}, confirmation line {lvl:.2f}")
                if p:
                    out.append(p)
                break  # prefer the triple when both match
    return out


def head_shoulders(x: _Ctx, sw: list[Swing], shoulder_pct: float = 0.05) -> list[Pattern]:
    """Top: H(LS) L H(head) L H(RS); inverse mirrors it. The neckline passes through the two reactions. A
    pattern is 'complex' when another swing on either side also matches the shoulder level."""
    out: list[Pattern] = []
    for j in range(4, len(sw)):
        seq = sw[j - 4: j + 1]
        top = seq[0].kind == "H"
        ls, r1, head, r2, rs = seq
        a = x.atr[rs.index]
        if top:
            ok = head.price > max(ls.price, rs.price) + 0.5 * a and _close(ls.price, rs.price, shoulder_pct * head.price)
        else:
            ok = head.price < min(ls.price, rs.price) - 0.5 * a and _close(ls.price, rs.price, shoulder_pct * head.price)
        if not ok:
            continue
        neck = _line(r1.index, r1.price, r2.index, r2.price)
        height = abs(head.price - neck(head.index))
        if height < 2 * a:
            continue
        # neckline must stay below both shoulders (top) / above them (inverse)
        if top and (neck(ls.index) >= ls.price or neck(rs.index) >= rs.price):
            continue
        if not top and (neck(ls.index) <= ls.price or neck(rs.index) <= rs.price):
            continue
        extra = [s for s in sw[max(0, j - 8): j + 3] if s.kind == ls.kind and s not in (ls, head, rs)
                 and _close(s.price, (ls.price + rs.price) / 2, shoulder_pct * head.price)
                 and ls.index - 40 <= s.index <= rs.index + 40]
        complex_ = bool(extra)
        base = "head & shoulders top" if top else "inverse head & shoulders"
        name = ("complex " if complex_ else "") + base
        key = "head_and_shoulders_top" if top else "head_and_shoulders_bottom"
        pts = [x.kp(ls.index, ls.price, "LS"), x.kp(r1.index, r1.price, "N1"), x.kp(head.index, head.price, "H"),
               x.kp(r2.index, r2.price, "N2"), x.kp(rs.index, rs.price, "RS")]
        nl = [[x.kp(ls.index, neck(ls.index), "neckline"), x.kp(min(x.n - 1, rs.index + 20), neck(min(x.n - 1, rs.index + 20)), "")]]
        if top:
            p = _make(x, name, key, "bearish", ls.index, rs.index, pts, height, down_line=neck,
                      down_target=lambda lv, h=height: lv - h, invalid_down=rs.price + 0.25 * a, lines=nl,
                      note=f"head {head.price:.2f} above shoulders {ls.price:.2f}/{rs.price:.2f}; neckline {neck(rs.index):.2f}")
        else:
            p = _make(x, name, key, "bullish", ls.index, rs.index, pts, height, up_line=neck,
                      up_target=lambda lv, h=height: lv + h, invalid_up=rs.price - 0.25 * a, lines=nl,
                      note=f"head {head.price:.2f} below shoulders {ls.price:.2f}/{rs.price:.2f}; neckline {neck(rs.index):.2f}")
        if p:
            out.append(p)
    return out


def _fit(points: list[Swing]) -> tuple[float, float, float]:
    xs = np.array([p.index for p in points], float)
    ys = np.array([p.price for p in points], float)
    if len(points) == 2:
        slope = (ys[1] - ys[0]) / (xs[1] - xs[0])
        icpt = ys[0] - slope * xs[0]
        return slope, icpt, 0.0
    slope, icpt = np.polyfit(xs, ys, 1)
    resid = ys - (icpt + slope * xs)
    return float(slope), float(icpt), float(np.max(np.abs(resid)))


def boundary_patterns(x: _Ctx, sw: list[Swing], min_bars: int = 15, max_bars: int = 250) -> list[Pattern]:
    """Triangles, rectangles, wedges and broadening formations from 4–7 alternating swings whose highs and lows
    each lie within 0.5×ATR of a fitted boundary line."""
    out: list[Pattern] = []
    used_ends: set[int] = set()
    for j in range(len(sw) - 1, 2, -1):
        for m in (7, 6, 5, 4):
            if j - m + 1 < 0:
                continue
            seq = sw[j - m + 1: j + 1]
            s, e = seq[0].index, seq[-1].index
            width = e - s
            if not (min_bars <= width <= max_bars):
                continue
            highs = [p for p in seq if p.kind == "H"]
            lows = [p for p in seq if p.kind == "L"]
            if len(highs) < 2 or len(lows) < 2:
                continue
            a = float(np.median(x.atr[s: e + 1]))
            su, iu, ru = _fit(highs)
            sl, il, rl = _fit(lows)
            if max(ru, rl) > 0.5 * a:
                continue
            up_s, up_e = iu + su * s, iu + su * e
            lo_s, lo_e = il + sl * s, il + sl * e
            if up_e <= lo_e or up_s <= lo_s:
                continue
            # closes must mostly stay inside the boundaries
            ii = np.arange(s, e + 1)
            inside = (x.c[ii] <= iu + su * ii + 0.25 * a) & (x.c[ii] >= il + sl * ii - 0.25 * a)
            if inside.mean() < 0.9:
                continue
            flat = 1.0 * a  # total drift over the pattern below which a boundary counts as flat
            du, dl = su * width, sl * width
            up_flat, lo_flat = abs(du) <= flat, abs(dl) <= flat
            h0, h1 = up_s - lo_s, up_e - lo_e
            converging, diverging = h1 < 0.8 * h0, h1 > 1.2 * h0
            name = key = None
            direction: Dir = "neutral"
            if up_flat and lo_flat:
                name, key = "rectangle", "rectangle"
            elif up_flat and dl > 0 and converging:
                name, key, direction = "ascending triangle", "ascending_triangle", "bullish"
            elif lo_flat and du < 0 and converging:
                name, key, direction = "descending triangle", "descending_triangle", "bearish"
            elif du < 0 < dl and converging:
                name, key = "symmetrical triangle", "symmetrical_triangle"
            elif du > 0 and dl > 0 and converging and dl > du:
                name, key, direction = "rising wedge", "rising_wedge", "bearish"
            elif du < 0 and dl < 0 and converging and du < dl:
                name, key, direction = "falling wedge", "falling_wedge", "bullish"
            elif du > 0 > dl and diverging:
                name, key = "broadening formation", "broadening"
            if name is None or e in used_ends:
                continue
            upper = (lambda i, su=su, iu=iu: iu + su * i)
            lower = (lambda i, sl=sl, il=il: il + sl * i)
            height = h0
            if "wedge" in key:
                # Bulkowski: wedges tend to retrace to their start
                up_t = (lambda lv, p=lo_s if key == "falling_wedge" else up_s, h=h0: max(p, lv + 0.5 * h))
                dn_t = (lambda lv, p=lo_s, h=h0: min(p, lv - 0.5 * h))
            else:
                up_t = (lambda lv, h=height: lv + h)
                dn_t = (lambda lv, h=height: lv - h)
            pts = [x.kp(p.index, p.price, p.kind) for p in seq]
            lines = [[x.kp(s, upper(s), "upper"), x.kp(e, upper(e), "")], [x.kp(s, lower(s), "lower"), x.kp(e, lower(e), "")]]
            p = _make(x, name, key, direction, s, e, pts, height,
                      up_line=upper if direction in ("bullish", "neutral") else None,
                      down_line=lower if direction in ("bearish", "neutral") else None,
                      up_target=up_t, down_target=dn_t,
                      invalid_up=lower(e) - 0.25 * a, invalid_down=upper(e) + 0.25 * a, lines=lines,
                      note=f"{len(highs)} highs on a line drifting {du:+.2f}, {len(lows)} lows on a line drifting {dl:+.2f} over {width} bars")
            if p:
                out.append(p)
                used_ends.add(e)
                break
    return out


def flags_pennants(x: _Ctx, max_cons: int = 20, min_cons: int = 5, pole_bars: int = 15, pole_atr: float = 4.0) -> list[Pattern]:
    """A flag/pennant is a short consolidation (5–20 bars) after a pole: a move of at least 4×ATR within 15 bars.
    Flag = parallel channel sloping against the pole (or flat); pennant = converging. Target = breakout ± pole."""
    out: list[Pattern] = []
    n = x.n
    last_end = -1
    for e in range(min_cons + pole_bars, n):
        for L in range(min_cons, max_cons + 1):
            s = e - L + 1
            ps = s - pole_bars
            if ps < 0 or s <= last_end:
                continue
            pole_lo, pole_hi = x.l[ps: s].min(), x.h[ps: s].max()
            ilo, ihi = ps + int(np.argmin(x.l[ps: s])), ps + int(np.argmax(x.h[ps: s]))
            a = x.atr[s]
            up_pole = ihi > ilo and pole_hi - pole_lo >= pole_atr * a and ihi >= s - 3
            dn_pole = ilo > ihi and pole_hi - pole_lo >= pole_atr * a and ilo >= s - 3
            if not (up_pole or dn_pole):
                continue
            ii = np.arange(s, e + 1)
            su, iu = np.polyfit(ii, x.h[s: e + 1], 1)
            sl, il = np.polyfit(ii, x.l[s: e + 1], 1)
            h0, h1 = (iu + su * s) - (il + sl * s), (iu + su * e) - (il + sl * e)
            pole = pole_hi - pole_lo
            if h0 <= 0 or h0 > 0.5 * pole:  # consolidation must be tight relative to the pole
                continue
            # the consolidation may not extend the pole (no new extreme) nor retrace more than half of it
            if up_pole and (x.l[s: e + 1].min() < pole_hi - 0.5 * pole or x.h[s: e + 1].max() > pole_hi + 0.25 * a):
                continue
            if dn_pole and x.l[s: e + 1].min() < pole_lo - 0.25 * a:
                continue
            if dn_pole and x.h[s: e + 1].max() > pole_lo + 0.5 * pole:
                continue
            # the consolidation ends where price leaves it: the next bar must close outside the channel
            if e + 1 < n and (il + sl * (e + 1)) <= x.c[e + 1] <= (iu + su * (e + 1)):
                continue
            parallel = abs(h1 - h0) <= 0.3 * h0
            converging = h1 < 0.6 * h0
            counter = (su <= 0.1 * a / L and sl <= 0.1 * a / L) if up_pole else (su >= -0.1 * a / L and sl >= -0.1 * a / L)
            if parallel and counter:
                kind = "flag"
            elif converging:
                kind = "pennant"
            else:
                continue
            bull = up_pole
            name = f"{'bull' if bull else 'bear'} {kind}"
            key = f"{kind}_{'bull' if bull else 'bear'}"
            upper = (lambda i, su=su, iu=iu: iu + su * i)
            lower = (lambda i, sl=sl, il=il: il + sl * i)
            pts = [x.kp(ilo if bull else ihi, pole_lo if bull else pole_hi, "pole start"),
                   x.kp(ihi if bull else ilo, pole_hi if bull else pole_lo, "pole end")]
            lines = [[x.kp(s, upper(s), "upper"), x.kp(e, upper(e), "")], [x.kp(s, lower(s), "lower"), x.kp(e, lower(e), "")]]
            p = _make(x, name, key, "bullish" if bull else "bearish", ps, e, pts, pole,
                      up_line=upper if bull else None, down_line=None if bull else lower,
                      up_target=lambda lv, h=pole: lv + h, down_target=lambda lv, h=pole: lv - h,
                      invalid_up=lower(e) - 0.25 * a if bull else None, invalid_down=None if bull else upper(e) + 0.25 * a,
                      lines=lines, note=f"pole {pole:.2f} ({pole / a:.1f}×ATR) then {L}-bar {kind}")
            if p:
                out.append(p)
                last_end = e
            break
    return out


def rounding_bottom(x: _Ctx, min_bars: int = 40, max_bars: int = 250, step: int = 5) -> list[Pattern]:
    out: list[Pattern] = []
    n = x.n
    for L in range(max_bars, min_bars - 1, -step * 4):
        for e in range(n - 1, max(L, n - 120), -step):
            s = e - L + 1
            if s < 0:
                continue
            y = x.c[s: e + 1]
            t = np.linspace(-1, 1, L)
            coef = np.polyfit(t, y, 2)
            fit = np.polyval(coef, t)
            ss = ((y - y.mean()) ** 2).sum()
            r2 = 1 - ((y - fit) ** 2).sum() / ss if ss else 0
            vertex = -coef[1] / (2 * coef[0]) if coef[0] else 9
            left, right, low = y[:5].mean(), y[-5:].mean(), y.min()
            depth = min(left, right) - low
            if coef[0] <= 0 or r2 < 0.7 or not (-0.5 <= vertex <= 0.5) or depth < 4 * x.atr[e] or abs(left - right) > 0.1 * left:
                continue
            rim = float(x.h[s: s + 10].max())
            imin = s + int(np.argmin(y))
            pts = [x.kp(s, x.c[s], "left rim"), x.kp(imin, x.c[imin], "bottom"), x.kp(e, x.c[e], "right")]
            p = _make(x, "rounding bottom", "rounding_bottom", "bullish", s, e, pts, depth,
                      up_line=lambda i, r=rim: r, up_target=lambda lv, h=depth: lv + h, invalid_up=float(low) - 0.25 * x.atr[e],
                      lines=[[x.kp(s, rim, "rim"), x.kp(e, rim, "")]],
                      note=f"{L}-bar bowl, quadratic fit R²={r2:.2f}, depth {depth:.2f}")
            if p:
                return [p]
    return out


def cup_with_handle(x: _Ctx, bars_per_week: float = 5.0) -> list[Pattern]:
    """O'Neil: cup 7–65 weeks, depth 12–33% from the left rim, right rim within 5% of the left rim, handle 1–4 weeks
    whose low stays in the upper half of the cup on volume lighter than the cup's average."""
    out: list[Pattern] = []
    n = x.n
    wk = bars_per_week
    cmin, cmax = int(7 * wk), int(65 * wk)
    hmin, hmax = max(3, int(1 * wk)), int(4 * wk)
    for h_len in range(hmin, hmax + 1):
        rr = n - 1 - h_len  # right-rim bar candidates: the handle runs from rr to the latest bar (or earlier)
        for rr in range(n - 1 - h_len, max(cmin, n - 1 - h_len - 60), -1):
            he = rr + h_len
            if he >= n:
                continue
            right_rim = x.h[rr]
            if right_rim < x.h[rr: he + 1].max():
                continue
            lo_start = max(0, rr - cmax)
            window = x.h[lo_start: rr - cmin + 1]
            if not len(window):
                continue
            lr = lo_start + int(np.argmax(window))
            left_rim = x.h[lr]
            if abs(right_rim - left_rim) > 0.05 * left_rim:
                continue
            bottom_i = lr + int(np.argmin(x.l[lr: rr + 1]))
            bottom = x.l[bottom_i]
            depth = (left_rim - bottom) / left_rim
            if not (0.12 <= depth <= 0.33) or not (lr + 0.2 * (rr - lr) <= bottom_i <= lr + 0.8 * (rr - lr)):
                continue
            h_low = x.l[rr: he + 1].min()
            mid = bottom + (left_rim - bottom) / 2
            if h_low <= mid or (right_rim - h_low) / right_rim > 0.15:
                continue
            if x.v[rr: he + 1].mean() >= x.v[lr: rr + 1].mean():
                continue
            pivot = float(x.h[rr: he + 1].max())
            dpt = left_rim - bottom
            pts = [x.kp(lr, left_rim, "left rim"), x.kp(bottom_i, bottom, "cup bottom"), x.kp(rr, right_rim, "right rim"),
                   x.kp(rr + int(np.argmin(x.l[rr: he + 1])), h_low, "handle low")]
            p = _make(x, "cup with handle", "cup_with_handle", "bullish", lr, he, pts, dpt,
                      up_line=lambda i, pv=pivot: pv, up_target=lambda lv, h=dpt: lv + h, invalid_up=float(h_low),
                      lines=[[x.kp(rr, pivot, "pivot"), x.kp(he, pivot, "")]],
                      note=f"cup {(rr - lr) / wk:.0f} weeks deep {depth:.0%}, handle {h_len} bars in the upper half on lighter volume")
            if p:
                return [p]
    return out


def bump_and_run(x: _Ctx, lookback: int = 160) -> list[Pattern]:
    """Bump-and-run reversal (top): a lead-in trend line over the first ~60% of the window, then a bump that
    rises at least 2× the lead-in's maximum deviation above it on a steeper slope; triggered by a close below
    the lead-in line. Bottom mirrors it. Target: the lead-in line's value at the start of the bump."""
    out: list[Pattern] = []
    n = x.n
    if n < lookback:
        return out
    s = n - lookback
    lead = int(lookback * 0.6)
    ii = np.arange(s, s + lead)
    slope, icpt = np.polyfit(ii, x.c[s: s + lead], 1)
    line = (lambda i, sl=slope, ic=icpt: ic + sl * i)
    dev = np.abs(x.c[s: s + lead] - line(ii)).max()
    bump = np.arange(s + lead, n)
    for top in (True, False):
        diff = (x.h[bump] - line(bump)) if top else (line(bump) - x.l[bump])
        k = int(np.argmax(diff))
        if diff[k] < 2 * dev or diff[k] < 3 * x.atr[n - 1]:
            continue
        peak = int(bump[k])
        bslope = (x.c[peak] - x.c[s + lead]) / max(1, peak - s - lead)
        if (top and bslope < 1.5 * max(slope, 1e-9)) or (not top and bslope > 1.5 * min(slope, -1e-9)):
            continue
        start_val = float(line(s + lead))
        pts = [x.kp(s, line(s), "lead-in"), x.kp(s + lead, start_val, "bump start"), x.kp(peak, x.h[peak] if top else x.l[peak], "bump")]
        lines = [[x.kp(s, line(s), "lead-in line"), x.kp(n - 1, line(n - 1), "")]]
        if top:
            p = _make(x, "bump-and-run reversal top", "bump_and_run_top", "bearish", s, peak, pts, float(diff[k]),
                      down_line=line, down_target=lambda lv, v=start_val: min(v, lv - 0.01), invalid_down=float(x.h[peak]), lines=lines,
                      note=f"bump {diff[k]:.2f} above the lead-in line ({diff[k] / max(dev, 1e-9):.1f}× its lead-in deviation)")
        else:
            p = _make(x, "bump-and-run reversal bottom", "bump_and_run_bottom", "bullish", s, peak, pts, float(diff[k]),
                      up_line=line, up_target=lambda lv, v=start_val: max(v, lv + 0.01), invalid_up=float(x.l[peak]), lines=lines,
                      note=f"bump {diff[k]:.2f} below the lead-in line")
        if p:
            out.append(p)
    return out


def island_reversals(x: _Ctx, max_island: int = 15, lookback: int = 250) -> list[Pattern]:
    """Island top: a gap up, 1–15 bars, then a gap down whose range does not overlap the island. Bottom mirrors it."""
    out: list[Pattern] = []
    n = x.n
    for g1 in range(max(1, n - lookback), n):
        up = x.l[g1] > x.h[g1 - 1]
        dn = x.h[g1] < x.l[g1 - 1]
        if not (up or dn):
            continue
        for g2 in range(g1 + 1, min(n, g1 + max_island + 1)):
            isl_hi, isl_lo = x.h[g1: g2].max(), x.l[g1: g2].min()
            if up and x.h[g2] < isl_lo and isl_lo > x.h[g1 - 1]:
                a = x.atr[g2]
                pts = [x.kp(g1, x.l[g1], "gap up"), x.kp(g2, x.h[g2], "gap down")]
                lv = float(isl_lo)
                p = _make(x, "island top", "island_reversal_top", "bearish", g1 - 1, g2 - 1, pts, float(isl_hi - x.h[g1 - 1]),
                          down_line=lambda i, v=lv: v, down_target=lambda v, base=float(x.h[g1 - 1]) - (isl_hi - x.h[g1 - 1]), a=a: min(base, v - a),
                          invalid_down=float(isl_hi), lines=[[x.kp(g1, isl_lo, "island"), x.kp(g2, isl_lo, "")]],
                          note=f"{g2 - g1}-bar island isolated by gaps")
                if p:
                    out.append(p)
                break
            if dn and x.l[g2] > isl_hi and isl_hi < x.l[g1 - 1]:
                a = x.atr[g2]
                pts = [x.kp(g1, x.h[g1], "gap down"), x.kp(g2, x.l[g2], "gap up")]
                lv = float(isl_hi)
                p = _make(x, "island bottom", "island_reversal_bottom", "bullish", g1 - 1, g2 - 1, pts, float(x.l[g1 - 1] - isl_lo),
                          up_line=lambda i, v=lv: v, up_target=lambda v, base=float(x.l[g1 - 1]) + (x.l[g1 - 1] - isl_lo), a=a: max(base, v + a),
                          invalid_up=float(isl_lo), lines=[[x.kp(g1, isl_hi, "island"), x.kp(g2, isl_hi, "")]],
                          note=f"{g2 - g1}-bar island isolated by gaps")
                if p:
                    out.append(p)
                break
            if (up and x.l[g2] <= x.h[g1 - 1]) or (dn and x.h[g2] >= x.l[g1 - 1]):
                break  # first gap filled: no island
    return out


# ------------------------------------------------------------------------------------------------ entry point


class PatternResult(BaseModel):
    patterns: list[Pattern]
    overlays: list[Overlay] = []


def _dedupe(ps: list[Pattern]) -> list[Pattern]:
    """Keep one pattern per (key, end bar) and drop patterns whose span is fully inside a larger one of the same key."""
    ps = sorted(ps, key=lambda p: (p.key, -(p.end_index - p.start_index)))
    out: list[Pattern] = []
    for p in ps:
        if any(q.key == p.key and q.start_index <= p.start_index and p.end_index <= q.end_index for q in out):
            continue
        out.append(p)
    return sorted(out, key=lambda p: p.end_index)


def pattern_overlays(ps: list[Pattern]) -> list[Overlay]:
    ovs: list[Overlay] = []
    for k, p in enumerate(ps):
        role = "bull" if p.direction == "bullish" else "bear" if p.direction == "bearish" else "neutral"
        base = f"pat-{k}-{p.key}"
        ovs.append(Overlay(id=base, group="patterns", kind="polyline", role=role, label=f"{p.name} ({p.status})",
                           points=[Point(time=q.time, value=q.price) for q in sorted(p.points, key=lambda q: q.index)],
                           explain=p.explain, meta={"reliability": p.reliability, "status": p.status}))
        for j, ln in enumerate(p.lines):
            ovs.append(Overlay(id=f"{base}-line{j}", group="patterns", kind="line", role=role, style="dashed", label=ln[0].label,
                               points=[Point(time=q.time, value=q.price) for q in ln], explain=p.explain))
        t_end = ps[k].points[-1].time
        ovs.append(Overlay(id=f"{base}-target", group="patterns", kind="hline", role="target", style="dotted",
                           price=p.target, time_from=t_end, label=f"{p.name} target {p.target:.2f}", explain=p.explain))
        ovs.append(Overlay(id=f"{base}-invalid", group="patterns", kind="hline", role="stop", style="dotted",
                           price=p.invalidation, time_from=t_end, label=f"{p.name} invalidation {p.invalidation:.2f}", explain=p.explain))
    return ovs


def detect_patterns(df: pd.DataFrame, k: float = 1.5, lookback: int = 400, bars_per_week: float = 5.0,
                    include_inactive: bool = False) -> PatternResult:
    """Detect all patterns that complete within the last `lookback` bars. By default only patterns that are
    forming or confirmed (not failed / target hit) are returned; `include_inactive` returns the full history."""
    d = df.iloc[-(lookback + 300):] if len(df) > lookback + 300 else df
    offset = len(df) - len(d)
    x = _Ctx(d)
    sw = zigzag(d, k)
    found = (double_triple(x, sw) + head_shoulders(x, sw) + boundary_patterns(x, sw) + flags_pennants(x)
             + rounding_bottom(x) + cup_with_handle(x, bars_per_week) + bump_and_run(x) + island_reversals(x))
    cutoff = len(d) - lookback
    found = [p for p in found if p.end_index >= cutoff]
    if not include_inactive:
        found = [p for p in found if p.status in ("forming", "confirmed")]
    found = _dedupe(found)
    if offset:
        for p in found:
            p.start_index += offset
            p.end_index += offset
            if p.breakout_index is not None:
                p.breakout_index += offset
            for q in p.points + [pt for ln in p.lines for pt in ln]:
                q.index += offset
    return PatternResult(patterns=found, overlays=pattern_overlays(found))
