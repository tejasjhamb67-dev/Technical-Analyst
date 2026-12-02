"""Fibonacci retracements/extensions from the dominant swing, AB=CD projections, confluence (SPEC 4.8)."""

from __future__ import annotations

from pydantic import BaseModel

from .overlay import Overlay
from .structure import Leg, Swing

RETRACEMENTS = (0.236, 0.382, 0.5, 0.618, 0.786)
EXTENSIONS = (1.272, 1.618, 2.0, 2.618)


class FibLevel(BaseModel):
    ratio: float
    kind: str  # retracement | extension | abcd
    price: float
    confluence: list[str] = []


class FibResult(BaseModel):
    anchor_from: float | None
    anchor_to: float | None
    direction: str | None
    levels: list[FibLevel]
    abcd: list[FibLevel]
    overlays: list[Overlay] = []


def fib_levels(start: float, end: float) -> list[FibLevel]:
    """Retracements measured back from `end` towards `start`; extensions of the start→end leg beyond `end`
    measured from `start` (price = start + r × (end − start))."""
    move = end - start
    out = [FibLevel(ratio=r, kind="retracement", price=end - r * move) for r in RETRACEMENTS]
    out += [FibLevel(ratio=r, kind="extension", price=start + r * move) for r in EXTENSIONS]
    return out


def abcd(swings: list[Swing]) -> list[FibLevel]:
    """AB=CD: D = C + (B − A) using the last three alternating swings, plus the 1.272/1.618 CD variants."""
    if len(swings) < 3:
        return []
    a, b, c = swings[-3:]
    ab = b.price - a.price
    return [FibLevel(ratio=r, kind="abcd", price=c.price + r * ab) for r in (1.0, 1.272, 1.618)]


def analyze_fibonacci(dominant: Leg | None, swings: list[Swing], other_levels: dict[str, float] | None = None,
                      tol: float = 0.0) -> FibResult:
    if dominant is None:
        return FibResult(anchor_from=None, anchor_to=None, direction=None, levels=[], abcd=[])
    start, end = dominant.start.price, dominant.end_price
    levels = fib_levels(start, end)
    proj = abcd(swings)
    for lv in levels + proj:
        for name, price in (other_levels or {}).items():
            if abs(price - lv.price) <= tol:
                lv.confluence.append(name)
    ovs = []
    for lv in levels:
        ovs.append(Overlay(id=f"fib-{lv.kind}-{lv.ratio}", group="fibonacci", kind="hline", price=lv.price,
                           label=f"Fib {lv.ratio * 100:.1f}%", style="dashed",
                           role="support" if (dominant.direction == "up") == (lv.kind == "retracement") else "resistance",
                           time_from=dominant.start.time,
                           explain=f"{lv.kind} of the dominant {dominant.direction} leg {start:.2f}→{end:.2f}"
                           + (f"; confluence: {', '.join(lv.confluence)}" if lv.confluence else "")))
    return FibResult(anchor_from=start, anchor_to=end, direction=dominant.direction, levels=levels, abcd=proj, overlays=ovs)
