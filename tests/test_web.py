"""Hosted web app: sector universe, bulk quotes and the page/endpoint wiring (offline)."""

import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
CSV = ROOT / "tests" / "fixtures" / "web" / "ind_niftytotalmarket_list.csv"


@pytest.fixture(scope="module")
def built():
    from scripts.build_universe import build

    return build(CSV.read_text(encoding="utf-8"), "fixture")


def test_universe_covers_every_constituent_with_a_known_sector(built):
    from scripts.build_universe import SECTORS

    assert built["count"] == 752 == len(built["stocks"])
    assert {x["sec"] for x in built["stocks"]} <= set(SECTORS)
    assert built["sectors"] == [s for s in SECTORS if s in {x["sec"] for x in built["stocks"]}]
    sec = {x["s"]: x["sec"] for x in built["stocks"]}
    assert sec["SBIN"] == "Banks – PSU" and sec["HDFCBANK"] == "Banks – Private" and sec["BAJFINANCE"] == "NBFC & Housing Finance"
    assert sec["HDFCLIFE"] == "Insurance" and sec["CDSL"] == "Capital Markets" and sec["MARUTI"] == "Automobile"
    assert sec["BOSCHLTD"] == "Auto Components" and sec["TCS"] == "IT & Tech" and sec["RELIANCE"] == "Oil, Gas & Fuels"


def test_committed_universe_matches_the_fixture_csv(built):
    committed = json.loads((ROOT / "web" / "universe.json").read_text(encoding="utf-8"))
    assert committed["stocks"] == built["stocks"] and committed["sectors"] == built["sectors"]


def _fake_download(tickers):
    idx = pd.to_datetime(["2026-11-30", "2026-12-01", "2026-12-02"])
    frames = {t: pd.DataFrame({"Open": [1, 1, 1], "High": [1, 1, 1], "Low": [1, 1, 1], "Close": [100.0, 110.0, 99.0],
                               "Adj Close": [1, 1, 1], "Volume": [10, 20, 30]}, index=idx) for t in tickers if t != "GONE.NS"}
    return pd.concat(frames, axis=1)


def test_sector_quotes_compute_change_from_previous_close():
    from backend.services.quotes import sector_quotes

    out = sector_quotes(["tcs", "INFY", "GONE", "TCS"], fetch=_fake_download)
    assert set(out["quotes"]) == {"TCS", "INFY"} and out["missing"] == ["GONE"]
    q = out["quotes"]["TCS"]
    assert q["price"] == 99.0 and q["prev_close"] == 110.0 and q["change_pct"] == -10.0 and q["bar_date"] == "2026-12-02"
    assert out["source"] == "yfinance" and out["delayed"] is True


@pytest.fixture(scope="module")
def client():
    from api.index import app

    return TestClient(app)


def test_page_inlines_assets_and_drops_the_ticker_strip(client):
    html = client.get("/").text
    assert '<script id="universe" type="application/json">' in html and "<!--JS-->" not in html and "<!--CSS-->" not in html
    assert 'id="sym"' not in html and 'class="strip' not in html
    assert "--navy: #0a2540" in html and "tabular-nums" in html
    assert client.get("/?s=RELIANCE").text == html


def test_universe_and_quotes_endpoints(client, monkeypatch):
    import backend.services.quotes as qmod

    assert client.get("/?api=universe").json()["count"] == 752
    monkeypatch.setattr(qmod, "_download", _fake_download)
    qmod._CACHE.clear()
    body = client.get("/?api=quotes&symbols=TCS,INFY").json()
    assert body["quotes"]["INFY"]["change_pct"] == -10.0


def test_market_endpoint_reports_nse_status(client):
    assert client.get("/?api=market").json()["XNSE"] in ("open", "closed")
