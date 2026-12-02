from datetime import UTC, datetime

import pandas as pd
import pytest

from backend.data import calendar as mcal
from backend.data.cache import ParquetCache
from backend.data.providers.base import ProviderError
from backend.data.providers.yfinance_provider import YFinanceProvider, normalize
from backend.data.resample import resample_ohlcv
from backend.data.resolver import candidates, resolve
from backend.data.router import DataRouter
from tests.replay import fixture_fetch, fixture_search, replay_provider

# ---------------- resolver ----------------


@pytest.mark.parametrize(
    "query,symbol,exchange",
    [
        ("reliance", "RELIANCE.NS", "NSE"),
        ("RELIANCE", "RELIANCE.NS", "NSE"),
        ("500325", "RELIANCE.BO", "BSE"),
        ("RELIANCE.BO", "RELIANCE.BO", "BSE"),
        ("AAPL", "AAPL", "NASDAQ"),
        ("^NSEI", "^NSEI", "INDEX"),
        ("tcs", "TCS.NS", "NSE"),
        ("infosys", "INFY.NS", "NSE"),
    ],
)
def test_resolve(query, symbol, exchange):
    inst = resolve(query)
    assert inst.symbol == symbol and inst.exchange == exchange


def test_resolve_metadata():
    rel = resolve("RELIANCE")
    assert rel.currency == "INR" and rel.timezone == "Asia/Kolkata" and rel.calendar == "XNSE"
    assert rel.benchmark == "^NSEI" and rel.sector_index == "^CNXENERGY" and rel.bse_code == "500325"
    aapl = resolve("AAPL")
    assert aapl.benchmark == "^GSPC" and aapl.currency == "USD" and aapl.calendar == "NYSE"
    assert resolve("^INDIAVIX").kind == "index"


def test_resolve_falls_back_to_search():
    inst = resolve("zzzz-unknown-co", search=lambda q: [{"symbol": "ZOMATO.NS", "longname": "Zomato Ltd"}])
    assert inst.symbol == "ZOMATO.NS" and inst.exchange == "NSE"


def test_resolve_unknown_raises():
    with pytest.raises(LookupError):
        resolve("qqqqqq-nothing", search=lambda q: [])


def test_candidates_autocomplete():
    syms = [i.symbol for i in candidates("HDFC")]
    assert "HDFCBANK.NS" in syms and "HDFCLIFE.NS" in syms


# ---------------- yfinance provider on recorded fixtures ----------------


def test_daily_history_normalized():
    h = replay_provider().history("RELIANCE.NS", "1d")
    df = h.df
    assert list(df.columns[:5]) == ["open", "high", "low", "close", "volume"]
    assert str(df.index.tz) == "UTC" and df.index.is_monotonic_increasing
    assert len(df) > 5000 and h.source == "yfinance" and h.delayed and h.adjusted
    assert (df["high"] >= df[["open", "close"]].max(axis=1) - 1e-6).all()


def test_adjusted_vs_as_traded():
    p = replay_provider()
    adj = p.history("RELIANCE.NS", "1d", adjusted=True).df
    raw = p.history("RELIANCE.NS", "1d", adjusted=False).df
    # latest bar identical, older bars lowered by dividend adjustment
    assert adj["close"].iloc[-1] == pytest.approx(raw["close"].iloc[-1], rel=1e-9)
    assert adj["close"].iloc[100] < raw["close"].iloc[100]


@pytest.mark.parametrize("symbol", ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "^NSEI", "^INDIAVIX", "AAPL"])
def test_required_fixtures_load(symbol):
    assert len(replay_provider().history(symbol, "1d").df) > 1000


def test_weekly_resample_nse():
    p = replay_provider()
    d = p.history("TCS.NS", "1d").df
    w = p.history("TCS.NS", "1wk")
    assert w.resampled_from == "1d"
    assert w.df.index.isin(d.index).all()  # labelled with the first trading day of each week
    last_week = w.df.iloc[-1]
    wk_start = w.df.index[-1]
    tail = d[d.index >= wk_start]
    assert last_week["high"] == pytest.approx(tail["high"].max())
    assert last_week["volume"] == pytest.approx(tail["volume"].sum())


def test_monthly_resample():
    p = replay_provider()
    m = p.history("AAPL", "1mo").df
    d = p.history("AAPL", "1d").df
    assert m.index.isin(d.index).all()
    assert m.index[1:].tz_convert("America/New_York").day.max() <= 7


def test_intraday_15m_resampled_from_5m_anchored_to_open():
    h = replay_provider().history("RELIANCE.NS", "15m")
    assert h.resampled_from is None or h.resampled_from == "5m"
    local = h.df.index.tz_convert("Asia/Kolkata")
    assert ((local.minute - 15) % 15 == 0).all()
    assert local.time.min().strftime("%H:%M") == "09:15"


def test_resample_function_30m():
    five = normalize(fixture_fetch("RELIANCE.NS", "5m"))
    thirty = resample_ohlcv(five, "30m", "Asia/Kolkata", "09:15")
    local = thirty.index.tz_convert("Asia/Kolkata")
    assert set(local.minute) <= {15, 45}
    first_day = five[five.index.tz_convert("Asia/Kolkata").date == local[0].date()]
    assert thirty["volume"].iloc[0] == pytest.approx(first_day["volume"].iloc[:6].sum())


def test_quote_from_fixtures():
    q = replay_provider().quote("RELIANCE.NS")
    assert q.price > 0 and q.prev_close and q.source == "yfinance" and q.delayed
    assert q.change == pytest.approx(q.price - q.prev_close)


def test_degraded_bse_series_reported():
    # Yahoo returns a near-empty BSE series for RELIANCE.BO (recorded as-is); the provider must still respond
    h = replay_provider().history("RELIANCE.BO", "1d")
    assert len(h.df) >= 1


def test_missing_data_raises_provider_error():
    with pytest.raises((ProviderError, FileNotFoundError)):
        YFinanceProvider(fetch=lambda *a, **k: pd.DataFrame(), retries=1).history("AAPL", "1d")


def test_retry_then_success():
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("boom")
        return fixture_fetch(*a, **k)

    p = YFinanceProvider(fetch=flaky, search_fn=fixture_search, retries=3)
    assert len(p.history("AAPL", "1d").df) > 100 and calls["n"] == 3


def test_cache_roundtrip(tmp_path):
    calls = {"n": 0}

    def counting(*a, **k):
        calls["n"] += 1
        return fixture_fetch(*a, **k)

    p = YFinanceProvider(fetch=counting, cache=ParquetCache(tmp_path), retries=1)
    a = p.history("TCS.NS", "1d").df
    b = p.history("TCS.NS", "1d")
    assert calls["n"] == 1 and "served from cache" in b.notes
    pd.testing.assert_frame_equal(a, b.df, check_freq=False)


# ---------------- router ----------------


class _Broken(YFinanceProvider):
    name = "broken"

    def history(self, *a, **k):
        raise ProviderError("down")


def test_router_falls_back_and_logs_source():
    r = DataRouter([_Broken(fetch=fixture_fetch), replay_provider()])
    h = r.history("AAPL", "1d")
    assert h.source == "yfinance" and any("broken" in n for n in h.notes)
    assert r.last_source["history:AAPL:1d"] == "yfinance"


def test_router_resolve_uses_search_fixture():
    assert DataRouter([replay_provider()]).resolve("reliance").symbol == "RELIANCE.NS"


# ---------------- calendar ----------------


def test_nse_calendar():
    # Republic Day (26 Jan) is an NSE holiday; 2024-01-26 was a Friday
    assert not mcal.is_trading_day("XNSE", datetime(2024, 1, 26))
    assert mcal.is_trading_day("XNSE", datetime(2024, 1, 25))
    assert mcal.market_status("XNSE", datetime(2024, 1, 25, 5, 0, tzinfo=UTC)) == "open"  # 10:30 IST
    assert mcal.market_status("XNSE", datetime(2024, 1, 25, 11, 0, tzinfo=UTC)) == "closed"  # 16:30 IST
    assert mcal.market_status("XNSE", datetime(2024, 1, 27, 5, 0, tzinfo=UTC)) == "closed"  # Saturday


def test_nyse_calendar():
    assert mcal.market_status("NYSE", datetime(2024, 7, 3, 15, 0, tzinfo=UTC)) == "open"
    assert mcal.market_status("NYSE", datetime(2024, 7, 4, 15, 0, tzinfo=UTC)) == "closed"  # Independence Day
    nxt = mcal.next_open("NYSE", datetime(2024, 7, 4, 15, 0, tzinfo=UTC))
    assert nxt.date().isoformat() == "2024-07-05"


@pytest.mark.live
def test_live_yfinance_quote():
    q = YFinanceProvider().quote("RELIANCE.NS")
    assert q.price > 0
