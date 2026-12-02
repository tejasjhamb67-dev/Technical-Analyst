"""Milestone 9: REST API, WebSocket streaming, live candle builder, Upstox/Kite/AV/Twelve Data providers."""

import asyncio
import gzip
import json
from datetime import UTC, datetime, timedelta

import httpx
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.data.models import Quote
from backend.data.providers.alphavantage import AlphaVantageProvider
from backend.data.providers.base import ProviderError
from backend.data.providers.budget import Budget, BudgetExceeded
from backend.data.providers.kite import KiteProvider
from backend.data.providers.twelvedata import TwelveDataProvider
from backend.data.providers.upstox import TokenStore, UpstoxProvider, decode_feed
from backend.data.router import DataRouter
from backend.live.candles import CandleBuilder
from backend.live.hub import Hub
from backend.services.workspace import Workspace
from backend.settings import Settings
from backend.store import Store
from tests.replay import NSE_FIXTURES, nse_archives, nse_last_date, replay_provider


@pytest.fixture(scope="module")
def ws(tmp_path_factory):
    cache = tmp_path_factory.mktemp("cache")
    earn = json.loads((NSE_FIXTURES / "earnings_dates.json").read_text())
    (cache / "earnings").mkdir()
    for sym, dates in earn.items():
        (cache / "earnings" / f"{sym}.json").write_text(json.dumps(dates))
    yf = replay_provider()
    w = Workspace(settings=Settings(cache_dir=cache, _env_file=None), yf=yf, nse=nse_archives(), store=Store(":memory:"),
                  extra_providers=[yf], today=nse_last_date())
    w.nse.fii_dii = lambda: None  # blocked in the sandbox; parser tested in test_context
    return w


@pytest.fixture(scope="module")
def client(ws):
    main._state.clear()
    main.app.dependency_overrides[main.get_workspace] = lambda: ws
    main._state["ws"] = ws
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()
    main._state.clear()


# ---------------- REST ----------------


def test_health_status(client):
    assert client.get("/api/health").json()["status"] == "ok"
    st = client.get("/api/status").json()
    assert st["providers"][0]["name"] == "yfinance" and st["upstox"]["configured"] is False


def test_search_resolve(client):
    hits = client.get("/api/search", params={"q": "reli"}).json()
    assert hits[0]["symbol"] == "RELIANCE.NS"
    r = client.get("/api/resolve/500325").json()
    assert r["symbol"] == "RELIANCE.BO" and r["market"] in ("open", "closed")
    assert client.get("/api/resolve/qqqqzz-none").status_code == 404


@pytest.mark.parametrize("interval", ["1d", "1wk", "1mo", "5m", "15m"])
def test_history(client, interval):
    r = client.get("/api/history/RELIANCE.NS", params={"interval": interval, "limit": 300}).json()
    assert r["source"] == "yfinance" and r["as_of"] and len(r["candles"]) <= 300
    c = r["candles"][-1]
    assert set(c) == {"time", "open", "high", "low", "close", "volume"} and c["high"] >= c["low"]
    assert client.get("/api/history/RELIANCE.NS", params={"interval": "7m"}).status_code == 422


def test_quote(client):
    q = client.get("/api/quote/RELIANCE.NS").json()
    assert q["price"] > 0 and q["source"] == "yfinance" and q["status"] in ("delayed", "closed")


def test_indicators_with_params(client):
    r = client.get("/api/indicators/TCS.NS", params={"columns": "rsi,sma10", "params": json.dumps({"rsi": 7, "sma": [10]})}).json()
    assert set(r["series"]) == {"rsi", "sma10"} and r["series"]["rsi"][-1][1] is not None
    assert client.get("/api/indicators/TCS.NS", params={"params": "{bad"}).status_code == 422


def test_analysis_and_plan(client):
    r = client.get("/api/analysis/RELIANCE.NS", params={"capital": 500000, "risk_pct": 0.5}).json()
    assert -100 <= r["score"]["total"] <= 100 and len(r["score"]["components"]) == 7
    assert r["plan"]["status"] in ("trade", "no trade") and r["sources"]["prices"].startswith("yfinance @")
    assert r["sources"]["delivery %"].startswith("NSE bhavcopy") and r["sources"]["FII/DII"] == "unavailable"
    assert r["overlays"] and r["levels"]["support"] and r["instrument"]["symbol"] == "RELIANCE.NS"
    p = client.post("/api/plan/RELIANCE.NS", json={"capital": 2_000_000, "risk_pct": 1.5, "horizon": "Swing", "taken": {"T1": 1300.0}}).json()
    assert p["plan"]["horizon"] == "Swing"
    assert client.post("/api/plan/RELIANCE.NS", json={"risk_pct": 5}).status_code == 422
    assert client.get("/api/analysis/RELIANCE.NS", params={"risk_pct": 3}).status_code == 422


def test_backtest_endpoint_feeds_scenarios(client, ws):
    r = client.get("/api/backtest/TCS.NS", params={"years": 5, "walk_forward": False}).json()
    m = r["backtest"]["metrics"]
    assert m["years"] > 4.5 and r["source"].startswith("yfinance")
    assert ws.setup_stats("TCS.NS") is not None


def test_drawings_roundtrip(client):
    d = [{"type": "trendline", "points": [[1, 2.0], [3, 4.0]]}]
    assert client.put("/api/drawings/AAPL", json=d).json()["saved"] == 1
    assert client.get("/api/drawings/AAPL").json() == d


def test_us_analysis(client):
    r = client.get("/api/analysis/AAPL").json()
    assert r["currency"] == "USD" and r["india"] is None and r["relative_strength"]["benchmark"]["against"] == "^GSPC"


def test_auth_pages_without_keys(client):
    assert "UPSTOX_API_KEY" in client.get("/auth/upstox").text
    assert client.get("/auth/upstox/login", follow_redirects=False).status_code == 400
    assert "failed" in client.get("/auth/upstox/callback", params={"error": "denied"}).text


# ---------------- WebSocket ----------------


def test_websocket_stream(ws):
    base = datetime(2026, 12, 2, 7, 0, tzinfo=UTC)  # 12:30 IST, after the last recorded 1m/5m bar (seeded candles)

    async def fake_stream(symbol):
        for k, px in enumerate([1370.0, 1371.5, 1369.0, 1372.0]):
            yield Quote(symbol=symbol, price=px, time=base + timedelta(minutes=k * 2), source="test", delayed=True, as_of=base)
            await asyncio.sleep(0.01)
        while True:
            await asyncio.sleep(1)

    main._state.clear()
    main._state["ws"] = ws
    main._state["hub"] = Hub(ws, stream_factory=fake_stream)
    with TestClient(main.app) as c, c.websocket_connect("/ws/stream/RELIANCE.NS?intervals=1m,5m") as sock:
        hello = sock.receive_json()
        assert hello["type"] == "hello" and hello["intervals"] == ["1m", "5m"]
        msgs = [sock.receive_json() for _ in range(18)]
    kinds = {m["type"] for m in msgs}
    assert {"tick", "candle", "light"} <= kinds
    closed = [m for m in msgs if m["type"] == "candle" and m["closed"]]
    assert closed and closed[0]["candle"]["interval"] == "1m"
    light = next(m for m in msgs if m["type"] == "light")
    assert light["zones"] and "distance_atr" in light["zones"][0]
    main._state.clear()


# ---------------- candle builder ----------------


def test_candle_builder_buckets_and_rollover():
    b = CandleBuilder(["1m", "5m", "1d"], "Asia/Kolkata", "09:15")
    t0 = datetime(2026, 12, 1, 3, 47, 10, tzinfo=UTC)  # 09:17:10 IST
    up = b.on_tick(t0, 100, qty=10)
    five = next(c for c, _ in up if c.interval == "5m")
    assert pd.Timestamp(five.start, unit="s", tz="UTC").tz_convert("Asia/Kolkata").strftime("%H:%M") == "09:15"
    b.on_tick(t0 + timedelta(seconds=20), 102, qty=5)
    up = b.on_tick(t0 + timedelta(minutes=1), 99, qty=1)
    closed = [c for c, cl in up if cl]
    assert len(closed) == 1 and closed[0].interval == "1m" and closed[0].high == 102 and closed[0].volume == 15
    day = b.current["1d"]
    assert day.open == 100 and day.high == 102 and day.low == 99 and day.volume == 16
    up = b.on_tick(t0 + timedelta(minutes=3), 101, qty=1)  # 09:20:10 -> new 5m bucket
    assert any(c.interval == "5m" and cl for c, cl in up)


def test_candle_builder_cumulative_volume_and_late_ticks():
    b = CandleBuilder(["1m"], "Asia/Kolkata")
    t = datetime(2026, 12, 1, 4, 0, tzinfo=UTC)
    b.on_tick(t, 10, day_volume=1000)
    b.on_tick(t + timedelta(seconds=5), 11, day_volume=1300)
    assert b.current["1m"].volume == 300
    b.on_tick(t + timedelta(minutes=2), 12, day_volume=1400)
    assert b.on_tick(t, 9, day_volume=1500) == []  # late tick for a closed bucket is ignored


# ---------------- providers with mocked HTTP ----------------


def _upstox(tmp_path, handler, logged_in=True):
    ts = TokenStore(tmp_path / "tok.json")
    if logged_in:
        ts.save("TOKEN", "U1")
    return UpstoxProvider("KEY", "SECRET", "http://127.0.0.1:8000/auth/upstox/callback", ts, tmp_path,
                          client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_upstox_flow(tmp_path):
    master = gzip.compress(json.dumps([
        {"segment": "NSE_EQ", "trading_symbol": "RELIANCE", "instrument_type": "EQ", "instrument_key": "NSE_EQ|INE002A01018"},
        {"segment": "BSE_EQ", "trading_symbol": "RELIANCE", "instrument_type": "A", "instrument_key": "BSE_EQ|INE002A01018"}]).encode())
    seen = []

    def handler(req: httpx.Request):
        seen.append(str(req.url))
        if "instruments" in req.url.path:
            return httpx.Response(200, content=master)
        if req.url.path.endswith("/authorization/token"):
            return httpx.Response(200, json={"access_token": "NEW", "user_name": "Tester"})
        assert req.headers["Authorization"].startswith("Bearer ")
        if "historical-candle" in req.url.path:
            return httpx.Response(200, json={"status": "success", "data": {"candles": [
                ["2026-12-01T00:00:00+05:30", 1378.0, 1388.0, 1367.7, 1369.1, 20591561, 0],
                ["2026-11-28T00:00:00+05:30", 1390.0, 1395.0, 1380.0, 1383.4, 18000000, 0]]}})
        if "market-quote/ltp" in req.url.path:
            return httpx.Response(200, json={"data": {"NSE_EQ:RELIANCE": {"last_price": 1371.2, "cp": 1369.1, "volume": 1000}}})
        return httpx.Response(404)

    up = _upstox(tmp_path, handler)
    assert up.available() and "client_id=KEY" in up.login_url() and "redirect_uri=" in up.login_url()
    assert up.key_for("RELIANCE.NS") == "NSE_EQ|INE002A01018" and up.key_for("^NSEI") == "NSE_INDEX|Nifty 50"
    h = up.history("RELIANCE.NS", "1d")
    assert list(h.df["close"]) == [1383.4, 1369.1] and h.source == "upstox" and not h.delayed
    assert "%7C" in next(u for u in seen if "historical-candle" in u)
    q = up.quote("RELIANCE.NS")
    assert q.price == 1371.2 and q.change == pytest.approx(2.1) and not q.delayed
    assert up.exchange_code("abc")["user"] == "Tester" and up.tokens.load() == "NEW"


def test_upstox_not_logged_in(tmp_path):
    up = _upstox(tmp_path, lambda r: httpx.Response(500), logged_in=False)
    assert not up.available()
    with pytest.raises(ProviderError):
        up._headers()


def test_upstox_feed_decode():
    from upstox_client.feeder.proto import MarketDataFeedV3_pb2 as pb

    fr = pb.FeedResponse()
    f = fr.feeds["NSE_EQ|INE002A01018"]
    f.fullFeed.marketFF.ltpc.ltp = 1371.5
    f.fullFeed.marketFF.ltpc.ltt = 1764565200000
    f.fullFeed.marketFF.ltpc.cp = 1369.1
    f.fullFeed.marketFF.vtt = 123456
    idx = fr.feeds["NSE_INDEX|Nifty 50"]
    idx.ltpc.ltp = 26100.5
    quotes = {q.symbol: q for q in decode_feed(fr.SerializeToString(), {"NSE_EQ|INE002A01018": "RELIANCE.NS", "NSE_INDEX|Nifty 50": "^NSEI"})}
    r = quotes["RELIANCE.NS"]
    assert r.price == pytest.approx(1371.5) and r.volume == 123456 and r.source == "upstox" and not r.delayed
    assert r.time == datetime.fromtimestamp(1764565200, UTC) and quotes["^NSEI"].price == pytest.approx(26100.5)


def test_kite_login_checksum_and_history(tmp_path):
    import hashlib

    def handler(req: httpx.Request):
        if req.url.path == "/session/token":
            body = dict(x.split("=") for x in req.content.decode().split("&"))
            assert body["checksum"] == hashlib.sha256(b"KreqS").hexdigest()
            return httpx.Response(200, json={"data": {"access_token": "AT", "user_id": "ZX1"}})
        if req.url.path == "/instruments":
            return httpx.Response(200, text="instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n738561,2885,RELIANCE,RELIANCE,0,,0,0.1,1,EQ,NSE,NSE\n")
        if "historical" in req.url.path:
            assert req.headers["Authorization"] == "token K:AT"
            return httpx.Response(200, json={"data": {"candles": [["2026-12-01T09:15:00+0530", 1, 2, 0.5, 1.5, 100]]}})
        return httpx.Response(404)

    k = KiteProvider("K", "S", TokenStore(tmp_path / "k.json"), tmp_path, client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert not k.available()
    k.exchange_request_token("req")
    assert k.available() and k.history("RELIANCE.NS", "5m").df["close"].iloc[-1] == 1.5


def test_budget(tmp_path):
    now = [1_000_000.0]
    b = Budget("x", per_day=3, per_minute=2, path=tmp_path / "b.json", clock=lambda: now[0])
    b.spend()
    b.spend()
    with pytest.raises(BudgetExceeded):
        b.spend()  # per-minute limit
    now[0] += 61
    b.spend()
    with pytest.raises(BudgetExceeded):
        b.spend()  # daily limit
    assert Budget("x", 3, 2, tmp_path / "b.json", clock=lambda: now[0]).remaining() == 0  # persisted
    now[0] += 86400
    assert b.remaining() == 3


def test_router_falls_back_to_alphavantage(tmp_path):
    calls = []

    def av(req: httpx.Request):
        calls.append(req.url.params["function"])
        return httpx.Response(200, json={"Time Series (Daily)": {"2026-12-01": {"1. open": "10", "2. high": "11", "3. low": "9", "4. close": "10.5", "5. volume": "100"},
                                                                 "2026-11-28": {"1. open": "9", "2. high": "10", "3. low": "8", "4. close": "9.5", "5. volume": "90"}}})

    class Down(type(replay_provider())):
        def history(self, *a, **k):
            raise ProviderError("yahoo down")

    avp = AlphaVantageProvider("KEY", Budget("av", 25, 5, tmp_path / "av.json"), client=httpx.Client(transport=httpx.MockTransport(av)))
    r = DataRouter([Down(fetch=lambda *a, **k: None), avp])
    h = r.history("AAPL", "1d")
    assert h.source == "alphavantage" and list(h.df["close"]) == [9.5, 10.5] and calls == ["TIME_SERIES_DAILY"]
    assert avp.budget.remaining() == 24
    assert AlphaVantageProvider.av_symbol(r.resolve("RELIANCE.NS")) == "RELIANCE.NSE"


def test_twelvedata_us_only(tmp_path):
    def td(req):
        return httpx.Response(200, json={"values": [{"datetime": "2026-12-01 15:55:00", "open": "1", "high": "2", "low": "0.5", "close": "1.5", "volume": "10"}]})

    t = TwelveDataProvider("K", Budget("td", 800, 8), client=httpx.Client(transport=httpx.MockTransport(td)))
    r = DataRouter([t])
    assert not t.supports(r.resolve("RELIANCE.NS"), "1d") and t.supports(r.resolve("AAPL"), "5m")
    assert t.history("AAPL", "5m").df["close"].iloc[-1] == 1.5


def test_store_shared_between_processes(tmp_path):
    """The API and the MCP server open the same store file at the same time (SQLite WAL)."""
    a, b = Store(tmp_path / "s.sqlite"), Store(tmp_path / "s.sqlite")
    a.put_drawings("X", [{"id": 1}])
    assert b.get_drawings("X") == [{"id": 1}]
    a.add_flows([{"category": "FII/FPI *", "date": "01-Dec-2026", "net": -10.0}, {"category": "DII **", "date": "01-Dec-2026", "net": 5.0}])
    f = b.flows()
    assert float(f["fii_net"].iloc[0]) == -10.0 and float(f["dii_net"].iloc[0]) == 5.0
