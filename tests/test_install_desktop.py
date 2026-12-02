import json

from scripts.install_claude_desktop import NAME, install


def test_install_keeps_other_servers(tmp_path):
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}))
    install(cfg)
    out = json.loads(cfg.read_text())
    assert out["theme"] == "dark" and out["mcpServers"]["other"] == {"command": "x"}
    e = out["mcpServers"][NAME]
    assert e["args"] == ["-m", "mcp_server.server"] and e["command"].endswith(("python", "python.exe")) and e["env"]["PYTHONPATH"]
    assert list(tmp_path.glob("claude_desktop_config.json.bak-*")), "existing config must be backed up"


def test_install_fresh(tmp_path):
    cfg = tmp_path / "sub" / "claude_desktop_config.json"
    install(cfg)
    assert NAME in json.loads(cfg.read_text())["mcpServers"]
