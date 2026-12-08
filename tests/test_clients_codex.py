# Adapted from a sister project by the same owner (the ChatGPT desktop and Codex cases).
"""ChatGPT desktop and Codex CLI registration in the shared ``config.toml``."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from clients_profile import Profile, profile  # noqa: F401 - fixture

from dos_win_mcp import clients
from dos_win_mcp.clients import client_config, locations
from dos_win_mcp.clients.common import ATTACH_ARGS, ClientError, bridge_entry, toml_loads

TOML = (
    b'# Saved UI choices\r\nmodel = "local-model" # keep me\r\n'
    b'[mcp_servers.other]\r\ncommand = "other"\r\n'
)
# The shape the ChatGPT desktop app left on a Windows 10 test VM, 2026-12-08 (0.2.0 entry included).
VM_TOML = b"""notify = ["x"]
[marketplaces.openai-bundled]
source_type = "local"
source = '\\\\?\\C:\\Users\\Public\\.codex\\.tmp\\bundled-marketplaces\\openai-bundled'

[plugins."browser@openai-bundled"]
enabled = true

[mcp_servers.node_repl]
args = []
command = 'C:\\Users\\Public\\AppData\\Local\\OpenAI\\Codex\\runtimes\\cua_node\\x\\bin\\node_repl.exe'

[windows]
sandbox = "elevated"
[mcp_servers.dos-win-mcp]
command = 'C:\\Users\\Public\\AppData\\Local\\dos-win-mcp\\venv\\Scripts\\dos-win-mcp.exe'
args = ["attach"]
"""


def entries(path: Path) -> dict[str, Any]:
    servers: dict[str, Any] = toml_loads(path.read_bytes().decode("utf-8-sig")).get("mcp_servers", {})
    return servers


def row(client_id: str) -> dict[str, Any]:
    return next(c for c in clients.list_clients()["clients"] if c["id"] == client_id)


def ok(result: dict[str, Any]) -> dict[str, Any]:
    assert result["ok"], result
    return result


def test_chatgpt_desktop_keeps_the_toml_and_uninstall_removes_us(profile: Profile) -> None:
    profile.chatgpt = True
    config = profile.codex_config
    config.write_bytes(TOML)
    status = row("chatgpt-desktop")
    assert status["installed"] and not status["registered"] and not status["connected"]
    assert not row("codex-cli")["installed"]

    assert "Settings > MCP servers" in ok(clients.connect("chatgpt-desktop"))["message"]
    saved = config.read_bytes()
    assert all(line in saved for line in TOML.splitlines())
    assert client_config.backup_path(config).read_bytes() == TOML
    assert entries(config)["dos-win-mcp"] == bridge_entry()
    assert entries(config)["other"] == {"command": "other"}
    assert not ok(clients.connect("chatgpt-desktop"))["restart_needed"]
    assert config.read_bytes() == saved
    assert row("chatgpt-desktop")["registered"]

    assert clients.uninstall()["ok"]
    assert toml_loads(config.read_text(encoding="utf-8")) == toml_loads(TOML.decode())
    assert not row("chatgpt-desktop")["registered"]
    assert profile.files_holding_registration() == []


@pytest.mark.parametrize("cli_first", [False, True])
def test_the_shared_entry_survives_either_disconnect(profile: Profile, cli_first: bool) -> None:
    profile.chatgpt = True
    profile.program("codex")
    config = profile.codex_config
    first, second = ("codex-cli", "chatgpt-desktop") if cli_first else ("chatgpt-desktop", "codex-cli")
    ok(clients.connect(first))
    written = config.read_bytes()
    assert entries(config)["dos-win-mcp"] == bridge_entry()
    assert row(second)["registered"] and "same Codex settings" in row(second)["detail"]
    assert not ok(clients.connect(second))["restart_needed"]
    assert config.read_bytes() == written

    result = ok(clients.disconnect(first))
    assert "stays" in result["message"] and not result["restart_needed"]
    assert config.read_bytes() == written
    assert row(second)["registered"]
    assert ok(clients.disconnect(second))["restart_needed"]
    assert "dos-win-mcp" not in entries(config)
    assert profile.files_holding_registration() == []


def test_an_earlier_install_is_updated_in_place(profile: Profile) -> None:
    profile.chatgpt = True
    config = profile.codex_config
    config.write_bytes(VM_TOML)
    status = row("chatgpt-desktop")
    assert not status["registered"] and "earlier" in status["detail"]
    ok(clients.connect("chatgpt-desktop"))
    text = config.read_bytes()
    assert entries(config)["dos-win-mcp"] == bridge_entry()
    # Everything else is byte for byte as it was.
    head = VM_TOML.split(b"[mcp_servers.dos-win-mcp]")[0]
    assert text.startswith(head)
    assert ok(clients.disconnect("chatgpt-desktop"))["restart_needed"]
    assert config.read_bytes() == head  # the app's own settings, untouched


def test_uninstall_cleans_claimed_paths_after_codex_home_changes(
    profile: Profile, monkeypatch: pytest.MonkeyPatch
) -> None:
    profile.chatgpt = True
    ok(clients.connect("chatgpt-desktop"))
    codex = profile.codex_config
    assert "dos-win-mcp" in codex.read_text(encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(profile.root / "different codex"))
    profile.chatgpt = False  # detection is not needed by the cleanup hook
    assert clients.uninstall()["ok"]
    assert "dos-win-mcp" not in codex.read_text(encoding="utf-8")
    assert not (profile.root / "different codex").exists()


@pytest.mark.parametrize(
    ("payload", "error", "message"),
    [
        (b"mcp_servers = 12", "unreadable_config", "Correct the TOML"),
        (b'mcp_servers.dos-win-mcp = { command = "other" }', "conflict", "different server"),
        (b'mcp_servers.dos-win-mcp = { url = "https://example.test/mcp" }', "conflict",
         "different server"),
        (b"[mcp_servers.dos-win-mcp]\ncommand = \"ssh\"\nargs = [\"user@windows-host\", \"dos-win-mcp attach\"]\n",
         "conflict", "different server"),
    ],
)
def test_malformed_and_conflicting_settings_are_kept(
    profile: Profile, payload: bytes, error: str, message: str
) -> None:
    profile.chatgpt = True
    file = profile.codex_config
    file.write_bytes(payload)
    status = row("chatgpt-desktop")
    assert status["installed"] and not status["registered"] and message in status["detail"]
    assert "[mcp_servers.dos-win-mcp]" in status["manual_snippet"]
    result = clients.connect("chatgpt-desktop")
    assert not result["ok"] and result["error"] == error and message in result["message"]
    assert file.read_bytes() == payload
    assert not list(file.parent.glob("*.bak"))


def test_administrator_allowlist_is_honoured(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    profile.chatgpt = True
    requirements = profile.root / "requirements.toml"
    requirements.write_bytes(b"[mcp_servers.other]\n")
    monkeypatch.setattr(locations, "codex_requirements", lambda: requirements)
    assert "administrator" in row("chatgpt-desktop")["detail"]
    result = clients.connect("chatgpt-desktop")
    assert not result["ok"] and result["error"] == "policy"
    assert not profile.codex_config.exists()

    command = json.dumps(bridge_entry()["command"])
    rules = ", ".join(f"{{ match = 'exact', value = {json.dumps(a)} }}" for a in ATTACH_ARGS)
    requirements.write_text(
        f"[mcp_servers.dos-win-mcp.identity]\ncommand = {{ executable = {command}, args = [{rules}] }}\n"
    )
    assert "detail" in row("chatgpt-desktop") and not row("chatgpt-desktop")["detail"]
    ok(clients.connect("chatgpt-desktop"))
    assert not client_config.backup_path(requirements).exists()


def test_a_managed_file_is_never_edited(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    profile.chatgpt = True
    monkeypatch.setattr(locations, "codex_requirements", lambda: profile.codex_config)
    profile.codex_config.write_bytes(TOML)
    result = clients.connect("chatgpt-desktop")
    assert not result["ok"] and result["error"] == "policy"
    assert profile.codex_config.read_bytes() == TOML


def test_retry_keeps_a_file_edited_concurrently(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    profile.chatgpt = True
    config = profile.codex_config
    config.write_bytes(TOML)
    changed = TOML + b'[ui]\ncolor = "blue"\n'
    original_stage = client_config._stage

    def stage(path: Path, content: bytes) -> Path:
        if path == config:
            path.write_bytes(changed)
        return original_stage(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(client_config, "_stage", stage)
        result = clients.connect("chatgpt-desktop")
        assert not result["ok"] and "changed while registering" in result["message"]
    assert config.read_bytes() == changed
    ok(clients.connect("chatgpt-desktop"))
    assert toml_loads(config.read_text())["ui"] == {"color": "blue"}


def test_windows_replacement_recovers_the_displaced_concurrent_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config.toml"
    config.write_bytes(b"old")
    temporary = tmp_path / "pending"
    temporary.write_bytes(b"ours")

    def replace(path: Path, source: Path, backup: Path) -> None:
        if source == temporary:
            path.write_bytes(b"concurrent")
        path.replace(backup)
        source.replace(path)

    monkeypatch.setattr(client_config, "_replace_windows", replace)
    with pytest.raises(ClientError, match="changed while registering"):
        client_config._windows_update(config, temporary, b"old", b"ours", True)
    assert config.read_bytes() == b"concurrent"
    assert not list(tmp_path.glob("*.bak"))
    assert not temporary.exists()


@pytest.mark.parametrize("backup", [True, False])
def test_windows_replacement_keeps_a_backup_only_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, backup: bool
) -> None:
    config = tmp_path / "config.toml"
    config.write_bytes(b"old")
    temporary = tmp_path / "pending"
    temporary.write_bytes(b"ours")

    def replace(path: Path, source: Path, saved: Path) -> None:
        path.replace(saved)
        source.replace(path)

    monkeypatch.setattr(client_config, "_replace_windows", replace)
    client_config._windows_update(config, temporary, b"old", b"ours", backup)
    assert config.read_bytes() == b"ours"
    assert client_config.backup_path(config).exists() == backup
    assert len(list(tmp_path.iterdir())) == (2 if backup else 1)


def test_a_locked_config_is_reported_and_not_claimed(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:
    profile.chatgpt = True
    config = profile.codex_config
    config.write_bytes(TOML)
    original_stage = client_config._stage

    def stage(path: Path, content: bytes) -> Path:
        if path == config:
            raise PermissionError
        return original_stage(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(client_config, "_stage", stage)
        result = clients.connect("chatgpt-desktop")
        assert not result["ok"] and "Close the client and check file access" in result["message"]
    assert config.read_bytes() == TOML
    ledger = profile.state / "client-registrations.json"
    assert json.loads(ledger.read_text()) == []


def test_profile_config_alone_does_not_detect_the_apps(profile: Profile) -> None:
    profile.codex_config.write_bytes(TOML)
    for client_id in ("chatgpt-desktop", "codex-cli"):
        assert not row(client_id)["installed"]
        result = clients.connect(client_id)
        assert not result["ok"] and result["error"] == "not_installed"
    assert profile.codex_config.read_bytes() == TOML


@pytest.mark.parametrize(
    "policy",
    [
        "[mcp_servers]",
        "[mcp_servers.dos-win-mcp]\ncommand = 'not_an_identity'",
        "[mcp_servers.dos-win-mcp.identity]\ncommand = 'different-executable'",
        "[mcp_servers.dos-win-mcp.identity]\ncommand = {executable = COMMAND, args = []}",
        "[mcp_servers.dos-win-mcp.identity]\nurl = {match = 'prefix', value = 'http://127.0.0.1/'}",
    ],
)
def test_codex_policy_fails_closed_without_editing_either_file(
    profile: Profile, monkeypatch: pytest.MonkeyPatch, policy: str
) -> None:
    profile.chatgpt = True
    requirements = profile.root / "requirements.toml"
    data = (policy.replace("COMMAND", json.dumps(bridge_entry()["command"])) + "\n").encode()
    requirements.write_bytes(data)
    monkeypatch.setattr(locations, "codex_requirements", lambda: requirements)
    status = row("chatgpt-desktop")
    assert not status["registered"] and "administrator" in status["detail"]
    assert clients.connect("chatgpt-desktop")["error"] == "policy"
    assert requirements.read_bytes() == data
    assert not profile.codex_config.exists()


def test_chatgpt_check_runs_windows_powershell_without_the_pwsh_module_path(monkeypatch):
    """From a PowerShell 7 terminal, Windows PowerShell cannot load Appx with pwsh's PSModulePath."""
    seen: dict[str, Any] = {}

    class Done:
        returncode = 0
        stdout = "26.1111.2228.0\n"

    def fake_run(args, **kwargs):
        seen["args"], seen["env"] = args, kwargs.get("env")
        return Done()

    monkeypatch.setattr(locations.sys, "platform", "win32")
    monkeypatch.setenv("PSModulePath", r"C:\Program Files\PowerShell\7\Modules")
    monkeypatch.setenv("DWM_KEEP_ME", "1")
    monkeypatch.setattr(locations.subprocess, "run", fake_run)

    assert locations.chatgpt_installed() is True
    assert seen["args"][0].replace("\\", "/").lower().endswith("windowspowershell/v1.0/powershell.exe")
    assert not any(key.upper() == "PSMODULEPATH" for key in seen["env"])
    assert seen["env"]["DWM_KEEP_ME"] == "1"
