"""FastAPI application (`uvicorn backend.main:app`): REST API, WebSocket streaming and broker login pages.
Analysis only: no endpoint places, modifies or cancels orders."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from engine.indicators import IndicatorParams

from .data.models import INTERVALS
from .data.providers.base import ProviderError
from .live.hub import Hub
from .services.workspace import Workspace

log = logging.getLogger(__name__)
app = FastAPI(title="Technical-Analysis", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_state: dict = {}


def get_workspace() -> Workspace:
    if "ws" not in _state:
        _state["ws"] = Workspace()
    return _state["ws"]


def get_hub(ws: Workspace = Depends(get_workspace)) -> Hub:
    if "hub" not in _state:
        _state["hub"] = Hub(ws)
    return _state["hub"]


@app.exception_handler(ProviderError)
async def provider_error(_req: Request, exc: ProviderError):
    return JSONResponse(status_code=503, content={"error": "data unavailable", "detail": str(exc)})


@app.exception_handler(LookupError)
async def lookup_error(_req: Request, exc: LookupError):
    return JSONResponse(status_code=404, content={"error": "symbol not found", "detail": str(exc)})


def _params(params: str | None) -> IndicatorParams | None:
    if not params:
        return None
    try:
        return IndicatorParams(**json.loads(params))
    except Exception as e:
        raise HTTPException(422, f"bad indicator params: {e}") from e


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "time": datetime.now(UTC).isoformat()}


@app.get("/api/status")
def status(ws: Workspace = Depends(get_workspace)) -> dict:
    return ws.status()


@app.get("/api/search")
def search(q: str = Query(..., min_length=1), ws: Workspace = Depends(get_workspace)) -> list[dict]:
    return ws.search(q)


@app.get("/api/resolve/{query}")
def resolve(query: str, ws: Workspace = Depends(get_workspace)) -> dict:
    inst = ws.resolve(query)
    return inst.model_dump() | {"market": ws.market_status(inst)}


@app.get("/api/quote/{symbol}")
def quote(symbol: str, ws: Workspace = Depends(get_workspace)) -> dict:
    q = ws.quote(symbol)
    inst = ws.resolve(symbol)
    status = "live" if not q.delayed else ("delayed" if ws.market_status(inst) == "open" else "closed")
    return q.model_dump(mode="json") | {"status": status}


@app.get("/api/history/{symbol}")
def history(symbol: str, interval: str = "1d", adjusted: bool = True, limit: int = Query(5000, ge=10, le=50000),
            ws: Workspace = Depends(get_workspace)) -> dict:
    if interval not in INTERVALS:
        raise HTTPException(422, f"interval must be one of {INTERVALS}")
    h = ws.history(symbol, interval, adjusted)
    df = h.df.iloc[-limit:]
    h.df = df
    return {"symbol": h.symbol, "interval": interval, "source": h.source, "as_of": h.as_of.isoformat(), "adjusted": h.adjusted,
            "delayed": h.delayed, "resampled_from": h.resampled_from, "notes": h.notes, "candles": h.records()}


@app.get("/api/indicators/{symbol}")
def indicators(symbol: str, interval: str = "1d", columns: str = "", params: str | None = None,
               ws: Workspace = Depends(get_workspace)) -> dict:
    cols = [c for c in columns.split(",") if c]
    return ws.indicator_series(symbol, interval, cols, _params(params))


@app.get("/api/analysis/{symbol}")
def analysis(symbol: str, horizon: str | None = None, capital: float | None = None, risk_pct: float | None = Query(None, ge=0.25, le=2.0),
             params: str | None = None, ws: Workspace = Depends(get_workspace)) -> dict:
    p, a = ws.plan(symbol, capital, risk_pct, horizon, _params(params))
    inst = ws.resolve(symbol)
    out = json.loads(a.model_dump_json())
    out["plan"] = json.loads(p.model_dump_json())
    out["market"] = ws.market_status(inst)
    out["instrument"] = inst.model_dump()
    if p.entries:
        out["tracker"] = ws.tracker(a.symbol, p, a.price).model_dump()
    return out


@app.post("/api/plan/{symbol}")
def plan(symbol: str, body: dict = Body(default={}), ws: Workspace = Depends(get_workspace)) -> dict:
    """Recalculate the plan for edited capital/risk/horizon; optionally record taken tranches {name: fill price}."""
    if "taken" in body:
        ws.store.put_plan_state(ws.resolve(symbol).symbol, {"taken": body["taken"]})
    risk = body.get("risk_pct")
    if risk is not None and not 0.25 <= float(risk) <= 2.0:
        raise HTTPException(422, "risk_pct must be between 0.25 and 2")
    p, a = ws.plan(symbol, body.get("capital"), risk, body.get("horizon"))
    out = {"symbol": a.symbol, "as_of": a.as_of, "source": a.source, "plan": json.loads(p.model_dump_json())}
    if p.entries:
        out["tracker"] = ws.tracker(a.symbol, p, a.price).model_dump()
    return out


@app.get("/api/backtest/{symbol}")
def backtest(symbol: str, years: int = Query(10, ge=2, le=25), walk_forward: bool = True, horizon: str = "Positional",
             ws: Workspace = Depends(get_workspace)) -> dict:
    return ws.backtest(symbol, years, walk_forward, horizon)


@app.get("/api/drawings/{symbol}")
def get_drawings(symbol: str, ws: Workspace = Depends(get_workspace)) -> list:
    return ws.store.get_drawings(symbol.upper())


@app.put("/api/drawings/{symbol}")
def put_drawings(symbol: str, drawings: list = Body(...), ws: Workspace = Depends(get_workspace)) -> dict:
    ws.store.put_drawings(symbol.upper(), drawings)
    return {"saved": len(drawings)}


@app.get("/api/report/{symbol}")
def report(symbol: str, format: str = Query("docx", pattern="^(docx|html)$"), ws: Workspace = Depends(get_workspace)):
    """Download the analysis report as Word (.docx) or HTML."""
    path = ws.report(symbol, format)
    media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if format == "docx" else "text/html"
    return FileResponse(path, media_type=media, filename=path.name if format == "docx" else None)


@app.get("/api/news/{symbol}")
def news(symbol: str, ws: Workspace = Depends(get_workspace)) -> dict:
    """Alpha Vantage news sentiment (context only, zero score weight; spends 1 of 25 daily requests)."""
    if not ws.av.api_key:
        return {"available": False, "reason": "ALPHAVANTAGE_API_KEY not set"}
    try:
        return {"available": True, "source": "Alpha Vantage NEWS_SENTIMENT", "as_of": datetime.now(UTC).isoformat()} | ws.av.news_sentiment(symbol)
    except ProviderError as e:
        return {"available": False, "reason": str(e)}


# ---------------- broker login pages ----------------

PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:560px;margin:60px auto;color:#0b1f4d}}a.b{{display:inline-block;
background:#1d4ed8;color:#fff;padding:10px 18px;border-radius:6px;text-decoration:none}}code{{background:#eef2ff;padding:2px 4px}}</style>
</head><body><h2>{title}</h2>{body}</body></html>"""


@app.get("/auth/upstox", response_class=HTMLResponse)
def upstox_page(ws: Workspace = Depends(get_workspace)) -> str:
    info = ws.upstox.tokens.info()
    if not ws.upstox.api_key:
        body = "<p>Set <code>UPSTOX_API_KEY</code>, <code>UPSTOX_API_SECRET</code> and <code>UPSTOX_REDIRECT_URI</code> in <code>.env</code>, then restart.</p>"
    elif info.get("logged_in"):
        body = f"<p>Logged in as <b>{info.get('user')}</b>. Token valid until {info.get('expires_at')} (UTC).</p><p><a class=b href='/auth/upstox/login'>Log in again</a></p>"
    else:
        body = "<p>Upstox gives free real-time NSE/BSE data. Log in once per day.</p><p><a class=b href='/auth/upstox/login'>Log in with Upstox</a></p>"
    return PAGE.format(title="Upstox login", body=body)


@app.get("/auth/upstox/login")
def upstox_login(ws: Workspace = Depends(get_workspace)):
    if not ws.upstox.api_key:
        raise HTTPException(400, "UPSTOX_API_KEY is not configured")
    return RedirectResponse(ws.upstox.login_url())


@app.get("/auth/upstox/callback", response_class=HTMLResponse)
def upstox_callback(code: str | None = None, error: str | None = None, ws: Workspace = Depends(get_workspace)) -> str:
    if error or not code:
        return PAGE.format(title="Upstox login failed", body=f"<p>{error or 'no authorisation code received'}</p>")
    try:
        user = ws.upstox.exchange_code(code).get("user")
    except ProviderError as e:
        return PAGE.format(title="Upstox login failed", body=f"<p>{e}</p>")
    return PAGE.format(title="Upstox connected", body=f"<p>Logged in as <b>{user}</b>. Live NSE/BSE ticks are now enabled. You can close this tab.</p>")


@app.get("/auth/kite/login")
def kite_login(ws: Workspace = Depends(get_workspace)):
    if not ws.kite.api_key:
        raise HTTPException(400, "KITE_API_KEY is not configured")
    return RedirectResponse(ws.kite.login_url())


@app.get("/auth/kite/callback", response_class=HTMLResponse)
def kite_callback(request_token: str | None = None, ws: Workspace = Depends(get_workspace)) -> str:
    if not request_token:
        return PAGE.format(title="Kite login failed", body="<p>no request token</p>")
    try:
        user = ws.kite.exchange_request_token(request_token).get("user")
    except ProviderError as e:
        return PAGE.format(title="Kite login failed", body=f"<p>{e}</p>")
    return PAGE.format(title="Kite connected", body=f"<p>Logged in as <b>{user}</b>.</p>")


# ---------------- streaming ----------------


@app.websocket("/ws/stream/{symbol}")
async def stream(websocket: WebSocket, symbol: str, intervals: str = "1m,5m,1d"):
    await websocket.accept()
    ws: Workspace = get_workspace()
    hub = get_hub(ws)
    ivs = [i for i in intervals.split(",") if i in ("1m", "5m", "15m", "30m", "1h", "1d")] or ["1m"]
    try:
        inst = ws.resolve(symbol)
    except LookupError:
        await websocket.send_json({"type": "error", "detail": f"unknown symbol {symbol}"})
        await websocket.close()
        return
    await websocket.send_json({"type": "hello", "symbol": inst.symbol, "intervals": ivs, "market": ws.market_status(inst),
                               "live": inst.currency == "INR" and ws.upstox.available()})
    await hub.subscribe(inst.symbol, websocket, ivs)
    try:
        while True:
            await websocket.receive_text()  # keep-alive / client pings
    except WebSocketDisconnect:
        pass
    finally:
        await hub.unsubscribe(inst.symbol, websocket)
