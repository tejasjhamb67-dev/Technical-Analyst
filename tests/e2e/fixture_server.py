"""Serve the API + built UI on recorded fixtures (no network): used for Playwright end-to-end runs and screenshots.

Usage: python -m tests.e2e.fixture_server [port]   (build the UI first: cd frontend && npm run build)
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles

from backend import main
from backend.services.workspace import Workspace
from backend.settings import Settings
from backend.store import Store
from tests.replay import NSE_FIXTURES, nse_archives, nse_last_date, replay_provider

ROOT = Path(__file__).resolve().parents[2]


def build_app():
    cache = Path(tempfile.mkdtemp(prefix="ta-e2e-"))
    (cache / "earnings").mkdir()
    for sym, dates in json.loads((NSE_FIXTURES / "earnings_dates.json").read_text()).items():
        (cache / "earnings" / f"{sym}.json").write_text(json.dumps(dates))
    yf = replay_provider()
    ws = Workspace(settings=Settings(cache_dir=cache, _env_file=None), yf=yf, nse=nse_archives(), store=Store(":memory:"),
                   extra_providers=[yf], today=nse_last_date())
    ws.nse.fii_dii = lambda: None
    main._state.clear()
    main._state["ws"] = ws
    main.app.dependency_overrides[main.get_workspace] = lambda: ws
    dist = ROOT / "frontend" / "dist"
    if dist.exists():
        main.app.mount("/", StaticFiles(directory=dist, html=True), name="ui")
    return main.app


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    uvicorn.run(build_app(), host="127.0.0.1", port=port, log_level="warning")
