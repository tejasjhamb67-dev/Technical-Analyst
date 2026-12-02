from pathlib import Path

import yaml
from fastapi.testclient import TestClient

from backend.main import app

ROOT = Path(__file__).resolve().parent.parent


def test_health():
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_scoring_weights_sum_to_100():
    cfg = yaml.safe_load((ROOT / "config" / "scoring.yaml").read_text())
    assert sum(cfg["weights"].values()) == 100


def test_env_example_lists_all_settings():
    from backend.settings import Settings

    text = (ROOT / ".env.example").read_text()
    for name in Settings.model_fields:
        if name in {"cache_dir", "reports_dir"}:
            continue
        assert name.upper() in text, name


def test_requirements_txt_mirrors_core_dependencies():
    import tomllib

    core = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"]
    req = [ln.strip() for ln in (ROOT / "requirements.txt").read_text().splitlines() if ln.strip() and not ln.startswith("#")]
    assert sorted(req) == sorted(core)
