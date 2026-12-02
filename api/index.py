"""Hosted web app (Vercel). / is the Markets home (sector navigator); /?s=RELIANCE is the stock page, which re-polls
/api/snapshot every 30 s. The page is web/index.html with web/app.css, web/app.js and web/universe.json inlined, because
the host rewrites every path to this function (only the query string survives), so there are no separate asset URLs.

/api/brief?symbol=X returns a plain-text summary (used by the Claude `technicals` skill). Analysis only, no orders.
Uses the slim core dependencies; the price cache lives in memory (no pyarrow) and files go to /tmp.
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("CACHE_DIR", "/tmp/ta-cache")
os.environ.setdefault("REPORTS_DIR", "/tmp/ta-reports")

try:
    from fastapi import FastAPI, Query, Request  # noqa: E402
    from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
    from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse  # noqa: E402

    from backend.data.providers.yfinance_provider import YFinanceProvider  # noqa: E402
    from backend.services.snapshot import live_snapshot  # noqa: E402
    from backend.services.workspace import Workspace  # noqa: E402
    IMPORT_ERROR = None
except Exception:  # surface start-up failures at /api/health instead of an opaque 500
    import traceback

    from fastapi import FastAPI, Query, Request  # noqa: E402
    from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse  # noqa: E402

    IMPORT_ERROR = traceback.format_exc()

app = FastAPI(title="Live Technicals")
if IMPORT_ERROR is None:
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET"], allow_headers=["*"])


def build_page() -> str:
    web = ROOT / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    css = (web / "app.css").read_text(encoding="utf-8")
    js = (web / "app.js").read_text(encoding="utf-8")
    uni = (web / "universe.json").read_text(encoding="utf-8").replace("</", "<\\/")
    return (html.replace("<!--CSS-->", f"<style>\n{css}</style>")
                .replace("<!--UNIVERSE-->", f'<script id="universe" type="application/json">{uni}</script>')
                .replace("<!--JS-->", f"<script>\n{js}</script>"))


try:
    PAGE = build_page()
except OSError as e:
    PAGE = f"<p>page file missing: {e}</p>"


@lru_cache
def ws() -> Workspace:
    return Workspace(yf=YFinanceProvider(cache=None))


@app.get("/", response_class=HTMLResponse)
def page() -> str:
    return PAGE


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok" if IMPORT_ERROR is None else "error", "python": sys.version, "import_error": IMPORT_ERROR}


@app.get("/api/snapshot")
def snap(symbol: str = Query(..., min_length=1), interval: str = "5m", bars: int = 180, horizon: str | None = None,
         capital: float | None = None, risk_pct: float | None = None):
    try:
        return live_snapshot(ws(), symbol, interval, bars, horizon, capital, risk_pct)
    except LookupError as e:
        return JSONResponse(status_code=404, content={"error": f"symbol not found: {e}"})


@app.get("/api/universe")
def universe():
    return JSONResponse(content=__import__("json").loads((ROOT / "web" / "universe.json").read_text(encoding="utf-8")))


@app.get("/api/quotes")
def quotes(symbols: str = Query(..., min_length=1)):
    """Last daily close and change for up to 150 bare NSE symbols (comma-separated), for the sector tables."""
    from backend.services.quotes import sector_quotes

    try:
        return sector_quotes(symbols.split(","))
    except Exception as e:  # the provider failing should not break the page
        return JSONResponse(status_code=502, content={"error": f"quotes unavailable: {e}"})


@app.get("/api/market")
def market():
    from datetime import UTC, datetime

    from backend.data import calendar as mcal

    return {"XNSE": mcal.market_status("XNSE"), "as_of": datetime.now(UTC).isoformat(timespec="seconds"),
            "source": "XNSE exchange calendar (pandas-market-calendars)"}


def _f(v, d=2):
    return "—" if v is None else f"{v:,.{d}f}"


@app.get("/api/brief", response_class=PlainTextResponse)
def brief(symbol: str = Query(..., min_length=1), horizon: str | None = None, capital: float | None = None,
          risk_pct: float | None = None) -> str:
    try:
        s = live_snapshot(ws(), symbol, "1d", 20, horizon, capital, risk_pct)
    except LookupError:
        return f"Symbol not found: {symbol}. Try RELIANCE.NS, RELIANCE.BO or AAPL."
    a = s.get("analysis")
    if not a:
        return f"{s['symbol']}: analysis unavailable ({s['errors']})"
    sc, p = a["score"], a["plan"]
    lines = [f"{s['name']} ({s['symbol']}) {s['exchange']} price {_f(a['price'])} ({_f(a['change_pct'])}%) as of {a['bar_time']} "
             f"source {a['source']}{' delayed' if a['delayed'] else ''}",
             f"VERDICT {sc['verdict']} score {sc['total']:+.1f}/100 confidence {sc['confidence']} ({'; '.join(sc['confidence_reasons'])})",
             "EVIDENCE: " + " | ".join(sc["top_evidence"]),
             "BREAKDOWN: " + " | ".join(f"{c['name']} w{c['weight']:g} sub {c['sub_score']:+.2f} pts {c['contribution']:+.1f}: {c['explain']}" for c in sc["components"]),
             "RESISTANCE: " + " | ".join(f"{_f(z['low'])}-{_f(z['high'])} ({z['distance_pct']:+.1f}%) {', '.join(z['tools'][:3])}" for z in a["levels"]["resistance"]),
             "SUPPORT: " + " | ".join(f"{_f(z['low'])}-{_f(z['high'])} ({z['distance_pct']:+.1f}%) {', '.join(z['tools'][:3])}" for z in a["levels"]["support"]),
             "PATTERNS: " + (" | ".join(f"{x['name']} {x['status']} breakout {_f(x['breakout'])} target {_f(x['target'])} invalid {_f(x['invalidation'])}" for x in a["patterns"]) or "none active"),
             f"PLAN {p['horizon']}: {p['status']}" + (f" — {'; '.join(p['no_trade_reasons'])}" if p["status"] != "trade" else
                 " | " + " | ".join(f"{e['name']} {e['weight']:.0%} {_f(e['zone_low'])}-{_f(e['zone_high'])} qty {e['quantity']} ({e['condition']})" for e in p["entries"])
                 + f" | stop {_f(p['stop'])} | " + " | ".join(f"{x['name']} {_f(x['price'])}" for x in p["exits"])),
             "SCENARIOS: " + " | ".join(f"{x['name']}: {x['trigger']} -> {', '.join(_f(t) for t in x['targets'])}" for x in p["scenarios"])]
    rg, rs, ind = a.get("regime"), (a.get("relative_strength") or {}).get("benchmark"), a.get("india")
    if rg:
        lines.append(f"REGIME {rg['label']}: {'; '.join(rg['reasons'])}")
    if rs:
        lines.append(f"RS vs {rs['against']}: {rs['rrg_quadrant']}, 12m {rs['relative_pct'].get('12m')}%")
    if ind and ind.get("fno"):
        f = ind["fno"]
        lines.append(f"F&O {f['quadrant']} PCR {_f(f['pcr_oi'])} max call {f['max_call_oi_strike']} max put {f['max_put_oi_strike']}")
    if ind and ind.get("delivery"):
        lines.append(f"DELIVERY {ind['delivery']['latest_pct']:.1f}% (20d {ind['delivery']['avg_20d']:.1f}%, {ind['delivery']['trend']})")
    lines.append(f"NEXT RESULTS {a.get('next_results_date')}")
    lines.append("SOURCES " + "; ".join(f"{k}: {v}" for k, v in a["sources"].items()))
    return "\n".join(lines)


@app.get("/{full_path:path}", include_in_schema=False)
def fallback(full_path: str, request: Request):
    """Anything unmatched: API-looking paths report what the server saw (debugging the host's routing); everything
    else gets the page, so /?s=TCS and /TCS-style links both work."""
    if "api/" in full_path:
        return JSONResponse(status_code=404, content={"error": "unknown endpoint", "seen_path": request.url.path,
                                                      "root_path": request.scope.get("root_path")})
    return HTMLResponse(PAGE)


class _StripPrefix:
    """Hosts can hand the app a rewritten or prefixed path (e.g. /api/index/api/health). Normalise to the part from
    `/api/` onward, and map the bare function path to `/`."""

    def __init__(self, app):
        self.inner = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path", "/")
            headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
            for h in ("x-vercel-original-path", "x-forwarded-uri", "x-original-uri", "x-matched-path"):
                if h in headers and headers[h].startswith("/") and headers[h] != path and not headers[h].startswith("/api/index"):
                    path = headers[h].split("?")[0]
                    break
            # Query routing survives any rewrite: /?api=brief&symbol=TCS -> /api/brief
            from urllib.parse import parse_qs

            api = parse_qs(scope.get("query_string", b"").decode()).get("api", [None])[0]
            if api and api.replace("_", "").isalnum():
                path = f"/api/{api}"
            i = path.find("/api/", 1)
            if path.rstrip("/") in ("/api/index", "/api/index.py"):
                path = "/"
            elif i > 0:
                path = path[i:]
            scope = {**scope, "path": path, "raw_path": path.encode()}
        await self.inner(scope, receive, send)


# Registered as middleware (not a wrapper object): hosts that locate the FastAPI instance directly still run it.
app.add_middleware(_StripPrefix)
