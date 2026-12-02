"""Milestone 12: DOCX/HTML report export."""

import zipfile

from docx import Document

from backend.report import chart_png, sections
from tests.test_api import client, ws  # noqa: F401  (module fixtures)


def test_report_docx_and_html(ws, tmp_path):  # noqa: F811
    ws.settings.reports_dir = tmp_path
    p = ws.report("RELIANCE.NS", "docx")
    assert p.exists() and p.suffix == ".docx" and zipfile.is_zipfile(p)
    doc = Document(p)
    text = "\n".join(par.text for par in doc.paragraphs)
    for heading in ("Verdict", "Support and resistance", "Patterns and signals", "Investment plan", "Scenarios", "Data sources and timestamps"):
        assert heading in text
    assert "RELIANCE.NS" in text and doc.inline_shapes, "cover + chart snapshot expected"
    assert any("yfinance" in c.text for t in doc.tables for row in t.rows for c in row.cells), "sources table must list the data source"
    h = ws.report("RELIANCE.NS", "html")
    body = h.read_text()
    assert body.startswith("<!doctype html>") and "data:image/png;base64," in body and "Data sources and timestamps" in body


def test_chart_png_and_sections(ws):  # noqa: F811
    plan, a = ws.plan("TCS.NS")
    png = chart_png(ws.daily_for(a), a, plan)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 20_000
    secs = dict(sections(a, plan, None))
    assert "Backtest" in secs and secs["Verdict"][0][1].startswith(a.score.verdict.title())


def test_report_endpoint(client, ws, tmp_path):  # noqa: F811
    ws.settings.reports_dir = tmp_path
    r = client.get("/api/report/TCS.NS", params={"format": "docx"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert client.get("/api/report/TCS.NS", params={"format": "pdf"}).status_code == 422
    h = client.get("/api/report/TCS.NS", params={"format": "html"})
    assert h.status_code == 200 and "text/html" in h.headers["content-type"]
