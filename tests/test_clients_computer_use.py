"""The agent apps' built-in computer use, and the ``clients`` command line."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from clients_profile import Profile, profile  # noqa: F401 - fixture

from dos_win_mcp import clients
from dos_win_mcp.clients import builtin_computer_use, cli, locations
from dos_win_mcp.clients.common import toml_loads

# The plugin tables the ChatGPT desktop app wrote on a Windows 10 test VM, 2026-12-08.
CODEX = b"""# mine
model = "x"
[marketplaces.openai-bundled]
source_type = "local"
source = 'C:\\x\\openai-bundled'

[plugins."browser@openai-bundled"]
enabled = true

[plugins."unified-computer-use@openai-bundled"]
enabled = true

[plugins."computer-use@openai-bundled"]
enabled = true

[mcp_servers.other]
command = "other"
"""


def use(client_id: str, action: str) -> dict[str, Any]:
    result = clients.computer_use(client_id, action)
    assert set(result) >= {"ok", "state", "needs_admin", "manual_steps"}
    return result


def plugins(path: Path) -> dict[str, Any]:
    found: dict[str, Any] = toml_loads(path.read_text(encoding="utf-8"))["plugins"]
    return found


def test_claude_desktop_is_read_and_never_written(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    profile.store_folder()
    policies: dict[str, dict[str, Any] | None] = {"HKEY_LOCAL_MACHINE": None, "HKEY_CURRENT_USER": None}
    monkeypatch.setattr(builtin_computer_use, "_policy_values", lambda root: policies[root])

    assert use("claude-desktop", "status") == {
        "ok": True, "state": "unknown", "needs_admin": False, "manual_steps": [], "message": ""}
    off = use("claude-desktop", "off")
    assert not off["ok"] and off["needs_admin"] and off["error"] == "needs_admin"
    assert any("Settings > Capabilities" in step for step in off["manual_steps"])
    assert any("computerUseEnabled /t REG_DWORD /d 0" in step for step in off["manual_steps"])
    assert not use("claude-desktop", "on")["needs_admin"]

    policies["HKEY_LOCAL_MACHINE"] = {"computerUseEnabled": 0}
    assert use("claude-desktop", "status")["state"] == "off"
    assert use("claude-desktop", "off")["ok"]
    on = use("claude-desktop", "on")
    assert not on["ok"] and on["needs_admin"] and "reg delete" in on["manual_steps"][0]
    rows = {c["id"]: c for c in clients.list_clients()["clients"]}
    assert rows["claude-desktop"]["computer_use"] == "off"

    # While the machine key holds any value, the per-user one is not read.
    policies["HKEY_LOCAL_MACHINE"] = {"forceLoginOrgUUID": "x"}
    policies["HKEY_CURRENT_USER"] = {"computerUseEnabled": 0}
    assert use("claude-desktop", "status")["state"] == "unknown"
    policies["HKEY_LOCAL_MACHINE"] = {}
    assert use("claude-desktop", "status")["state"] == "off"
    policies["HKEY_CURRENT_USER"] = {"computerUseEnabled": "false"}
    assert use("claude-desktop", "status")["state"] == "off"


def test_codex_plugins_are_switched_and_the_rest_kept(profile: Profile) -> None:
    config = profile.codex_config
    config.write_bytes(CODEX)
    assert use("chatgpt-desktop", "status")["state"] == "on"

    off = use("chatgpt-desktop", "off")
    assert off["ok"] and off["state"] == "off" and not off["needs_admin"]
    assert any("Quit ChatGPT" in step for step in off["manual_steps"])
    assert config.read_bytes() == CODEX.replace(
        b'computer-use@openai-bundled"]\nenabled = true', b'computer-use@openai-bundled"]\nenabled = false')
    assert plugins(config)["browser@openai-bundled"] == {"enabled": True}
    assert use("chatgpt-desktop", "status")["state"] == "off"
    assert use("codex-cli", "status")["state"] == "off"  # the same settings file
    assert use("chatgpt-desktop", "off")["ok"]
    # The guarded writer kept the file as it was before the change, as for every other write.
    assert [p.name for p in config.parent.glob("*.bak")] == ["config.toml.dos-win-mcp.bak"]
    assert (config.parent / "config.toml.dos-win-mcp.bak").read_bytes() == CODEX

    assert use("chatgpt-desktop", "on")["state"] == "on"
    assert config.read_bytes() == CODEX


def test_codex_plugins_found_in_the_bundled_cache(profile: Profile) -> None:
    config = profile.codex_config
    head = b'[marketplaces.openai-bundled]\nsource_type = "local"\nsource = "x"\n'
    config.write_bytes(head)
    cache = profile.path("CODEX_HOME") / "plugins" / "cache"
    for market, name in (("openai-bundled", "computer-use"), ("openai-bundled", "browser"),
                         ("openai-curated-remote", "computer-use-remote")):
        (cache / market / name / "1.0.0").mkdir(parents=True)
    assert use("chatgpt-desktop", "status")["state"] == "unknown"  # not set either way
    assert use("chatgpt-desktop", "off")["ok"]
    # Only the local marketplace's plugin; a remote one is not ours to set.
    assert plugins(config) == {"computer-use@openai-bundled": {"enabled": False}}
    assert config.read_bytes().startswith(head)


def test_codex_without_the_plugin_returns_the_steps(profile: Profile) -> None:
    config = profile.codex_config
    config.write_bytes(b'model = "x"\n')
    result = use("chatgpt-desktop", "off")
    assert not result["ok"] and result["error"] == "manual_only"
    assert "Any App" in result["manual_steps"][0]
    assert config.read_bytes() == b'model = "x"\n'


def test_codex_administrator_policy_wins(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    requirements = profile.root / "requirements.toml"
    requirements.write_bytes(b"[features]\ncomputer_use = false\n")
    monkeypatch.setattr(locations, "codex_requirements", lambda: requirements)
    profile.codex_config.write_bytes(CODEX)
    assert use("chatgpt-desktop", "status")["state"] == "off"
    assert use("chatgpt-desktop", "off")["ok"]
    on = use("chatgpt-desktop", "on")
    assert not on["ok"] and on["needs_admin"]
    assert profile.codex_config.read_bytes() == CODEX


def test_claude_code_and_other_clients(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    assert use("claude-code", "status")["state"] == "off"
    assert use("claude-code", "off")["ok"]
    assert use("claude-code", "on")["error"] == "not_supported"
    assert use("other", "status") == {
        "ok": True, "state": "unknown", "needs_admin": False, "manual_steps": [], "message": ""}
    assert use("other", "off")["error"] == "manual_only"
    assert use("nope", "status")["error"] == "unknown_client"
    assert use("claude-desktop", "maybe")["error"] == "invalid_action"


def test_cli_prints_exactly_one_json_object(profile: Profile, capsys: pytest.CaptureFixture[str]) -> None:
    profile.store_folder()
    assert cli.main(["list", "--json"]) == 0
    listed = json.loads(capsys.readouterr().out)
    assert [c["id"] for c in listed["clients"]] == list(clients.CLIENT_IDS)

    assert cli.main(["connect", "claude-desktop", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["client"]["registered"]
    assert cli.main(["connect", "nope", "--json"]) == 1
    failed = json.loads(capsys.readouterr().out)
    assert failed["ok"] is False and failed["error"] == "unknown_client" and failed["message"]
    assert cli.main(["computer-use", "claude-code", "status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["state"] == "off"
    assert cli.main(["disconnect", "claude-desktop", "--json"]) == 0
    capsys.readouterr()
    assert cli.main(["uninstall", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "issues": [], "report": None}
