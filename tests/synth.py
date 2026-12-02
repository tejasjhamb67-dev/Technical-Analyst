"""Synthetic OHLCV builders for tests."""

import numpy as np
import pandas as pd


def from_closes(closes, spread=0.5, vol=1000.0, start="2020-01-01"):
    c = np.asarray(closes, float)
    idx = pd.date_range(start, periods=len(c), freq="B", tz="UTC")
    o = np.concatenate([[c[0]], c[:-1]])
    return pd.DataFrame({"open": o, "high": np.maximum(o, c) + spread, "low": np.minimum(o, c) - spread, "close": c,
                         "volume": vol}, index=idx)


def from_bars(bars, start="2020-01-01"):
    """bars: list of (open, high, low, close[, volume])."""
    rows = [b if len(b) == 5 else (*b, 1000.0) for b in bars]
    idx = pd.date_range(start, periods=len(rows), freq="B", tz="UTC")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx)


def zigzag_path(points, steps=20):
    """Piecewise-linear closes through the given turning points."""
    out = []
    for a, b in zip(points, points[1:], strict=False):
        out.extend(np.linspace(a, b, steps, endpoint=False))
    out.append(points[-1])
    return np.array(out)
