"""Milestone 11: MCP server tools (called in-process on the fixture workspace) and stdio handshake."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

import mcp_server.server as srv
from tests.test_api import ws  # noqa: F401  (module fixture)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def fixture_workspace(ws, tmp_path, monkeypatch):  # noqa: F811
    ws.settings.reports_dir = tmp_path
    monkeypatch.setattr(srv, "workspace", lambda: ws)


def call(name: str, **args):
    res = asyncio.run(srv.mcp.call_tool(name, args))
    # FastMCP returns (content, structured) in recent versions, a content list in older ones
    content = res[0] if isinstance(res, tuple) else res
    return json.loads(content[0].text)


def test_tools_registered():
    names = {t.name for t in asyncio.run(srv.mcp.list_tools())}
    assert names == {"live_snapshot", "resolve_symbol", "get_quote", "get_history", "analyze_stock", "get_levels", "get_patterns", "backtest_setup",
                     "open_chart", "export_report"}
    assert not any("order" in n for n in names)


def test_resolve_quote_history():
    assert call("resolve_symbol", query="500325")["symbol"] == "RELIANCE.BO"
    q = call("get_quote", symbol="RELIANCE.NS")
    assert q["price"] > 0 and q["source"] == "yfinance"
    h = call("get_history", symbol="TCS.NS", interval="1wk", period="1y")
    assert h["bars"] == 252 or h["bars"] <= 260 and h["candles"][-1]["close"] > 0


def test_analyze_levels_patterns():
    a = call("analyze_stock", symbol="RELIANCE.NS", horizon="Positional", capital=500000, risk_pct=0.5)
    assert "overlays" not in a and -100 <= a["score"]["total"] <= 100 and a["plan"]["horizon"] == "Positional"
    assert a["sources"]["prices"].startswith("yfinance")
    assert len(json.dumps(a)) < 25_000, "compact summary must stay small enough for a chat"
    assert a["levels"]["support"] and len(a["score"]["components"]) == 7 and a["india"]["fno"]["quadrant"]
    full = call("analyze_stock", symbol="RELIANCE.NS", detail=True)
    assert "all_zones" in full["levels"]
    lv = call("get_levels", symbol="RELIANCE.NS")
    assert lv["support"] and lv["resistance"][0]["tools"]
    pt = call("get_patterns", symbol="RELIANCE.NS")
    assert "patterns" in pt and "divergences" in pt


def test_backtest_chart_report():
    bt = call("backtest_setup", symbol="TCS.NS", years=5)
    assert bt["metrics"]["trades"] >= 0 and "windows" in bt["walk_forward"]
    oc = call("open_chart", symbol="nifty 50")
    assert oc["url"].endswith("?symbol=%5ENSEI&interval=1d")
    rp = call("export_report", symbol="TCS.NS", format="html")
    assert Path(rp["path"]).exists()


def test_stdio_handshake():
    """The server starts over stdio and answers initialize + tools/list (no network needed)."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "mcp_server.server"], cwd=str(ROOT))
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            return [t.name for t in (await s.list_tools()).tools]

    assert "analyze_stock" in asyncio.run(asyncio.wait_for(go(), 60))


def test_live_snapshot_and_annotations():
    snap = call("live_snapshot", symbol="reliance", interval="5m", bars=120)
    assert snap["symbol"] == "RELIANCE.NS" and len(snap["candles"]) == 120 and snap["quote"]["price"] > 0
    assert snap["analysis"]["score"]["verdict"] and snap["analysis"]["plan"]["status"] in ("trade", "no trade")
    assert not snap["errors"] and len(json.dumps(snap)) < 40_000
    tools = {t.name: t for t in asyncio.run(srv.mcp.list_tools())}
    assert tools["live_snapshot"].annotations.readOnlyHint is True
    assert tools["export_report"].annotations.readOnlyHint is False
