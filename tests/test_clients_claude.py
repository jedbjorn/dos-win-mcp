# Adapted from the desktop-app and registration tests of a sister project by the same owner.
"""Claude Desktop and Claude Code registration, in a stand-in profile."""

from __future__ import annotations

import http.server
import json
import threading
import time
from pathlib import Path
from typing import Any

from clients_profile import FAKE_CLI, Profile, profile, read_json  # noqa: F401 - fixture

from dos_win_mcp import clients
from dos_win_mcp.clients import client_config, common
from dos_win_mcp.clients.common import ATTACH_ARGS, bridge_entry
from dos_win_mcp.clients.locations import DESKTOP_CONFIG
from dos_win_mcp.clients.presence import from_service

DESKTOP = {"coworkUserFilesPath": "C:\\Users\\a\\Documents", "preferences": {"x": [1, "é"]}}


def write_config(folder: Path, data: dict[str, Any]) -> bytes:
    content = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    (folder / DESKTOP_CONFIG).write_bytes(content)
    return content


def row(client_id: str, presence=None) -> dict[str, Any]:
    result = clients.list_clients(presence)
    assert result["ok"]
    return next(client for client in result["clients"] if client["id"] == client_id)


def test_connect_and_disconnect_keep_every_other_entry(profile: Profile) -> None:
    store = profile.store_folder()
    original = {**DESKTOP, "mcpServers": {"other": {"command": "other.exe", "args": []}}}
    before = write_config(store, original)

    status = row("claude-desktop")
    assert status["installed"] and not status["registered"] and not status["connected"]
    assert status["restart_hint"] == "Quit Claude fully (File > Exit) and open it again."
    result = clients.connect("claude-desktop")
    assert result["ok"] and result["restart_needed"] and result["client"]["registered"]
    assert "Quit Claude fully" in result["message"]

    data = read_json(store / DESKTOP_CONFIG)
    entry = data["mcpServers"].pop("dos-win-mcp")
    assert entry == bridge_entry()
    assert entry["args"] == ["-I", "-B", "-m", "dos_win_mcp", "attach"]
    assert data == original and list(data) == list(original)  # every other key, in order
    # The backup holds the file as it was before Connect, without our entry.
    assert client_config.backup_path(store / DESKTOP_CONFIG).read_bytes() == before

    again = clients.connect("claude-desktop")
    assert again["ok"] and not again["restart_needed"]

    result = clients.disconnect("claude-desktop")
    assert result["ok"] and result["restart_needed"] and not result["client"]["registered"]
    assert read_json(store / DESKTOP_CONFIG) == original


def test_disconnect_leaves_no_copy_of_the_registration(profile: Profile) -> None:
    """The sister project's defect: its .bak files still held the registration after Unregister."""
    store = profile.store_folder()
    write_config(store, DESKTOP)
    assert clients.connect("claude-desktop")["ok"]
    assert clients.connect("claude-desktop")["ok"]  # a second write must not keep a copy either
    assert profile.files_holding_registration()
    assert clients.disconnect("claude-desktop")["ok"]
    assert profile.files_holding_registration() == []
    assert not list(store.glob("*.bak")) and not list(store.glob("*recovery*"))


def test_both_claude_folders_and_uninstall(profile: Profile) -> None:
    assert not row("claude-desktop")["installed"]
    result = clients.connect("claude-desktop")
    assert not result["ok"] and result["error"] == "not_installed"

    classic = profile.classic_folder()  # the classic installer's folder only, no file yet
    assert row("claude-desktop")["installed"]
    assert clients.connect("claude-desktop")["ok"]
    assert list(read_json(classic / DESKTOP_CONFIG)["mcpServers"]) == ["dos-win-mcp"]
    assert not (profile.path("LOCALAPPDATA") / "Claude-Data").exists()

    store = profile.store_folder()  # now both: Connect writes the one still missing
    write_config(store, DESKTOP)
    assert not row("claude-desktop")["registered"]
    assert clients.connect("claude-desktop")["ok"]
    assert (
        read_json(store / DESKTOP_CONFIG)["mcpServers"]["dos-win-mcp"]
        == read_json(classic / DESKTOP_CONFIG)["mcpServers"]["dos-win-mcp"]
    )
    assert row("claude-desktop")["registered"]

    report = clients.uninstall()  # what the uninstaller runs
    assert report == {"ok": True, "issues": [], "report": None}
    assert read_json(store / DESKTOP_CONFIG) == DESKTOP
    assert read_json(classic / DESKTOP_CONFIG) == {}
    assert profile.files_holding_registration() == []


def test_a_file_that_cannot_be_parsed_is_left_alone(profile: Profile) -> None:
    store, classic = profile.store_folder(), profile.classic_folder()
    good = write_config(classic, DESKTOP)
    broken = b'{"mcpServers": {"other": {}},\n  // a comment\n}'
    (store / DESKTOP_CONFIG).write_bytes(broken)

    result = clients.connect("claude-desktop")
    assert not result["ok"] and result["error"] == "unreadable_config"
    assert str(store / DESKTOP_CONFIG) in result["message"]
    assert "left as it is" in result["message"]
    # Nothing is half-written.
    assert (store / DESKTOP_CONFIG).read_bytes() == broken
    assert (classic / DESKTOP_CONFIG).read_bytes() == good
    assert not list(store.glob("*.bak")) and not list(classic.glob("*.bak"))
    status = row("claude-desktop")
    assert not status["registered"] and "left as it is" in status["detail"]
    manual = json.loads(status["manual_snippet"])
    assert manual["mcpServers"]["dos-win-mcp"] == bridge_entry()


def test_an_entry_that_is_not_ours_is_never_overwritten(profile: Profile) -> None:
    store = profile.store_folder()
    remote = {"command": "ssh", "args": ["-T", "user@windows-host", "dos-win-mcp attach"]}
    before = write_config(store, {**DESKTOP, "mcpServers": {"dos-win-mcp": remote}})

    status = row("claude-desktop")
    assert not status["registered"] and "different server" in status["detail"]
    assert status["manual_snippet"]
    result = clients.connect("claude-desktop")
    assert not result["ok"] and result["error"] == "conflict"
    assert (store / DESKTOP_CONFIG).read_bytes() == before

    result = clients.disconnect("claude-desktop")
    assert result["ok"] and "was kept" in result["message"]
    assert (store / DESKTOP_CONFIG).read_bytes() == before


def test_an_earlier_install_is_updated_to_this_services_port(profile: Profile) -> None:
    store = profile.store_folder()
    legacy = {
        "command": "C:\\Users\\a\\AppData\\Local\\dos-win-mcp\\venv\\Scripts\\dos-win-mcp.exe",
        "args": ["attach", "--port", "9000"],
        "env": {"X": "1"},
    }
    write_config(store, {**DESKTOP, "mcpServers": {"dos-win-mcp": legacy}})

    status = row("claude-desktop")
    assert not status["registered"] and "earlier" in status["detail"]
    common.set_port(9000)  # dos-win-mcp clients connect --port 9000, or setup's /PORT=9000
    assert clients.connect("claude-desktop")["ok"]
    entry = read_json(store / DESKTOP_CONFIG)["mcpServers"]["dos-win-mcp"]
    assert entry == {"command": bridge_entry()["command"], "args": [*ATTACH_ARGS, "--port", "9000"],
                     "env": {"X": "1"}}
    assert row("claude-desktop")["registered"]
    common.set_port(None)  # The service is back on 8765: the entry no longer reaches it.
    assert not row("claude-desktop")["registered"]
    assert clients.connect("claude-desktop")["ok"]
    entry = read_json(store / DESKTOP_CONFIG)["mcpServers"]["dos-win-mcp"]
    assert entry["args"] == ATTACH_ARGS and row("claude-desktop")["registered"]
    assert clients.disconnect("claude-desktop")["ok"]
    assert read_json(store / DESKTOP_CONFIG) == DESKTOP


def test_the_cli_port_reaches_the_registered_entry(profile: Profile) -> None:
    from dos_win_mcp.clients import cli as clients_cli

    store = profile.store_folder()
    write_config(store, DESKTOP)
    assert clients_cli.main(["connect", "claude-desktop", "--port", "18765", "--json"]) == 0
    entry = read_json(store / DESKTOP_CONFIG)["mcpServers"]["dos-win-mcp"]
    assert entry["args"] == [*ATTACH_ARGS, "--port", "18765"]


def test_claude_code_through_its_cli(profile: Profile) -> None:
    settings = profile.path("CLAUDE_CONFIG_DIR") / ".claude.json"
    assert not row("claude-code")["installed"]
    assert clients.connect("claude-code")["error"] == "not_installed"
    profile.program("claude", FAKE_CLI)

    assert row("claude-code")["installed"] and not row("claude-code")["registered"]
    result = clients.connect("claude-code")
    assert result["ok"] and result["restart_needed"], result
    entry = read_json(settings)["mcpServers"]["dos-win-mcp"]
    assert entry["command"] == bridge_entry()["command"] and entry["args"] == ATTACH_ARGS
    assert "other" in read_json(settings)["mcpServers"]
    assert profile.calls() == [["mcp", "add", "--scope", "user", "--transport", "stdio", "dos-win-mcp",
                                "--", bridge_entry()["command"], *ATTACH_ARGS]]
    assert clients.connect("claude-code")["ok"] and len(profile.calls()) == 1  # nothing to do

    assert clients.disconnect("claude-code")["ok"]
    assert "dos-win-mcp" not in read_json(settings)["mcpServers"]
    assert profile.calls()[-1] == ["mcp", "remove", "--scope", "user", "dos-win-mcp"]

    # Someone else's server of the same name stays.
    data = read_json(settings)
    data["mcpServers"]["dos-win-mcp"] = {"type": "http", "url": "http://example.test/mcp"}
    settings.write_text(json.dumps(data))
    result = clients.connect("claude-code")
    assert not result["ok"] and result["error"] == "conflict"
    assert "claude mcp add --scope user" in result["client"]["manual_snippet"]
    assert len(profile.calls()) == 2


def test_connected_follows_the_service_presence(profile: Profile) -> None:
    profile.store_folder()
    now = time.time()
    seen = {"local-agent-mode-dos-win-mcp": now - 10, "codex-mcp-client": now - 301}
    rows = {client["id"]: client for client in clients.list_clients(lambda: seen)["clients"]}
    assert rows["claude-desktop"]["connected"]
    assert not rows["chatgpt-desktop"]["connected"]  # seen more than 300 s ago
    assert not rows["claude-code"]["connected"]
    assert row("claude-desktop", lambda: {"claude-ai": now})["connected"]
    assert not row("claude-desktop", lambda: {"unrelated": now})["connected"]

    def broken() -> dict[str, float]:
        raise OSError("no service")

    assert not row("claude-desktop", broken)["connected"]
    assert not row("claude-desktop")["connected"]  # no presence function: no service


def test_other_has_only_text_to_paste(profile: Profile) -> None:
    other = row("other")
    assert not other["installed"] and not other["registered"] and not other["connected"]
    assert "ssh" in other["manual_snippet"] and "dos_win_mcp" in other["manual_snippet"]
    result = clients.connect("other")
    assert not result["ok"] and result["error"] == "manual_only"
    assert clients.connect("nope")["error"] == "unknown_client"


def test_presence_from_the_running_service(profile: Profile) -> None:
    seen: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server's name
            seen.append(self.headers.get("Authorization", ""))
            body = json.dumps({"ok": True, "sessions": [
                {"client": "claude-ai", "connected_at": 100.0, "last_call_at": 250.0},
                {"client": "codex-mcp-client", "connected_at": 300.0, "last_call_at": 0.0},
                {"client": None, "connected_at": 1.0},
            ]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert from_service(port) == {}  # no token file: no service of ours
        profile.state.mkdir(parents=True)
        (profile.state / f"control-{port}.token").write_text("secret\n")
        assert from_service(port) == {"claude-ai": 250.0, "codex-mcp-client": 300.0}
        assert seen == ["Bearer secret"]
    finally:
        server.shutdown()
        server.server_close()


def test_claude_through_cmd_is_not_given_a_path_cmd_would_change(profile: Profile, monkeypatch) -> None:
    """An npm install's claude.cmd runs through cmd.exe, which splits on & and expands %."""
    from dos_win_mcp.clients import claude, locations

    monkeypatch.setattr(locations, "claude_cli", lambda: "C:\\npm\\claude.cmd")
    monkeypatch.setattr(common, "python_command", lambda: "C:\\Users\\R&D %USERNAME%\\python\\pythonw.exe")

    def never(*args, **kwargs):
        raise AssertionError("cmd.exe must not be given these arguments")

    monkeypatch.setattr(claude.subprocess, "run", never)
    result = clients.connect("claude-code")
    assert not result["ok"] and result["error"] == "command_failed"
    assert "cmd.exe" in result["message"] and result["client"]["manual_snippet"]
