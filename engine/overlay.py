"""Common chart-overlay schema. Every engine module returns typed results plus `Overlay`s that the frontend
renders generically (lines, zones, markers, labels)."""

from __future__ import annotations

from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

Role = Literal["support", "resistance", "bull", "bear", "neutral", "info", "stop", "entry", "target"]


class Point(BaseModel):
    time: int  # unix seconds (UTC)
    value: float


class Overlay(BaseModel):
    id: str
    group: str  # module that produced it: structure, levels, trendlines, fibonacci, candles, divergence, ...
    kind: Literal["line", "hline", "zone", "marker", "label", "polyline", "box", "cone"]
    label: str = ""
    role: Role = "neutral"
    style: Literal["solid", "dashed", "dotted"] = "solid"
    points: list[Point] = Field(default_factory=list)  # line/polyline/marker anchors
    price: float | None = None  # hline / zone low
    price2: float | None = None  # zone high
    time_from: int | None = None
    time_to: int | None = None
    shape: str | None = None  # marker shape: arrowUp, arrowDown, circle, square
    explain: str = ""  # why it was drawn (click-through)
    meta: dict = Field(default_factory=dict)


def ts(t) -> int:
    return int(pd.Timestamp(t).timestamp())
