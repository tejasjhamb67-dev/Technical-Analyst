"""Register the technical-analysis MCP server in the Claude desktop app (macOS, Windows, Linux).

Usage: python scripts/install_claude_desktop.py   (or: make claude-desktop), then restart the Claude app.
Adds/updates one entry, "technical-analysis", in claude_desktop_config.json; every other entry is kept, and the old
file is backed up next to it first. The server name must stay "technical-analysis": the Live Technicals page calls
`host:technical-analysis`.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NAME = "technical-analysis"


def config_path() -> Path:
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if system == "Windows":
        return Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "Claude" / "claude_desktop_config.json"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude" / "claude_desktop_config.json"


def python_path() -> Path:
    venv = ROOT / ".venv" / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    if not venv.exists():
        sys.exit(f"{venv} not found: run `make setup` first")
    return venv


def entry() -> dict:
    return {"command": str(python_path()), "args": ["-m", "mcp_server.server"], "env": {"PYTHONPATH": str(ROOT)}}


def install(path: Path | None = None) -> Path:
    path = path or config_path()
    cfg = {}
    if path.exists():
        text = path.read_text(encoding="utf-8").strip()
        cfg = json.loads(text) if text else {}
        backup = path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(path, backup)
        print(f"backed up existing config to {backup}")
    cfg.setdefault("mcpServers", {})[NAME] = entry()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return path


if __name__ == "__main__":
    p = install()
    print(f"registered '{NAME}' in {p}\nRestart the Claude desktop app, then open the Live Technicals page or type /technicals <stock>.")
