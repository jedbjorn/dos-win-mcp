"""OpenCode Desktop registration in ``opencode.json`` / ``opencode.jsonc``, in a stand-in profile."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from clients_profile import Profile, profile  # noqa: F401 - fixture

from dos_win_mcp import clients
from dos_win_mcp.clients import client_config, common, jsonc, locations, opencode
from dos_win_mcp.clients.common import bridge_entry

# What a person might keep: comments, a trailing comma, Windows line endings, another server.
JSONC = (
    b"// My OpenCode settings\r\n"
    b"{\r\n"
    b'  "$schema": "https://opencode.ai/config.json",\r\n'
    b'  "model": "provider/model", // keep me\r\n'
    b"  /* servers I use */\r\n"
    b'  "mcp": {\r\n'
    b'    "servers": {\r\n'
    b'      "other": { "type": "remote", "url": "https://example.test/mcp" }, // also kept\r\n'
    b"    },\r\n"
    b"  },\r\n"
    b"}\r\n"
)


def row(presence=None) -> dict[str, Any]:
    result = clients.list_clients(presence)
    assert result["ok"]
    return next(client for client in result["clients"] if client["id"] == "opencode-desktop")


def ok(result: dict[str, Any]) -> dict[str, Any]:
    assert result["ok"], result
    return result


def changed(result: dict[str, Any]) -> bool:
    """Whether Connect or Disconnect changed a file, by what it says. OpenCode needs no restart either way."""
    assert result["restart_needed"] is False and result["client"]["needs_restart"] is False
    return result["message"].startswith(("Registered dos-win-mcp with", "Removed dos-win-mcp from"))


def servers(path: Path) -> dict[str, Any]:
    found: dict[str, Any] = jsonc.loads(path.read_bytes().decode("utf-8-sig"))["mcp"]["servers"]
    return found


def wanted() -> dict[str, Any]:
    entry = bridge_entry()
    return {"type": "local", "command": [entry["command"], *entry["args"]]}


def config(profile: Profile, name: str = "opencode.json", content: bytes | None = None) -> Path:  # noqa: F811
    path = profile.opencode_dir / name
    if content is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return path


def test_connect_and_disconnect_leave_every_other_character(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, "opencode.jsonc", JSONC)
    status = row()
    assert status["installed"] and not status["registered"] and not status["connected"]
    assert status["computer_use"] == "off" and "/reload" in status["restart_hint"]

    result = ok(clients.connect("opencode-desktop"))
    assert changed(result) and result["client"]["registered"] and "/reload" in result["message"]
    saved = path.read_bytes()
    assert servers(path)["dos-win-mcp"] == wanted()
    assert wanted()["command"][1:] == ["-I", "-B", "-m", "dos_win_mcp", "attach"]
    assert servers(path)["other"] == {"type": "remote", "url": "https://example.test/mcp"}
    # Every line the person wrote is still there, in order, and ours follows their last server.
    kept = [line for line in saved.split(b"\r\n") if line in JSONC.split(b"\r\n")]
    assert kept == JSONC.split(b"\r\n") and b"\n" not in saved.replace(b"\r\n", b"")
    assert client_config.backup_path(path).read_bytes() == JSONC
    assert not config(profile, "opencode.json").exists()  # the file that exists is the one edited

    assert not changed(ok(clients.connect("opencode-desktop")))
    assert path.read_bytes() == saved

    result = ok(clients.disconnect("opencode-desktop"))
    assert changed(result) and not result["client"]["registered"]
    assert path.read_bytes() == JSONC
    assert profile.files_holding_registration() == []
    assert not list(path.parent.glob("*.bak"))
    assert not changed(ok(clients.disconnect("opencode-desktop")))


def test_the_reply_does_not_ask_for_a_restart_its_own_row_says_is_not_needed(profile: Profile) -> None:  # noqa: F811
    """``restart_needed`` beside ``"needs_restart": false`` was a contradiction: OpenCode loads the change itself."""
    profile.opencode = ["2.4.2"]
    path = config(profile)
    for step, did in ((clients.connect, True), (clients.connect, False), (clients.disconnect, True),
                      (clients.disconnect, False)):
        before = path.read_bytes() if path.exists() else None
        result = ok(step("opencode-desktop"))
        assert ((path.read_bytes() if path.exists() else None) != before) is did
        assert result["restart_needed"] is False and result["client"]["needs_restart"] is False
        assert "restart" not in result["message"].lower() and "/reload" in result["client"]["restart_hint"]
    # The field still follows the change for every app that does need one.
    assert all(spec.needs_restart for name, spec in clients._CLIENTS.items() if name != "opencode-desktop")


def test_without_a_config_file_the_one_opencode_would_write_is_made(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.0.0"]
    path = config(profile)
    ok(clients.connect("opencode-desktop"))
    # Byte for byte what "opencode mcp add --global" writes, with a final newline.
    assert path.read_text(encoding="utf-8") == json.dumps({"mcp": {"servers": {"dos-win-mcp": wanted()}}}, indent=2) + "\n"
    assert not client_config.backup_path(path).exists()  # there was nothing to keep
    assert row()["registered"]

    assert clients.uninstall()["ok"]
    assert not path.exists()  # we made it, and nothing else is in it
    assert not row()["registered"]
    assert profile.files_holding_registration() == [] and not list(profile.state.glob("opencode*"))


def test_the_file_that_holds_our_entry_is_the_one_updated(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.1.0"]
    first = config(profile, "opencode.json", b'{\n  "theme": "dark"\n}\n')
    second = config(profile, "opencode.jsonc", JSONC)
    ok(clients.connect("opencode-desktop"))  # no entry yet: the first file, as "opencode mcp add" picks
    assert servers(first)["dos-win-mcp"] == wanted() and second.read_bytes() == JSONC
    ok(clients.disconnect("opencode-desktop"))
    assert first.read_bytes() == b'{\n  "theme": "dark"\n}\n'

    old = b'{"mcp": {"servers": {"dos-win-mcp": {"type": "local", "command": ["dos-win-mcp.exe", "attach"]}}}}'
    second.write_bytes(old)
    assert "earlier" in row()["detail"]
    ok(clients.connect("opencode-desktop"))
    assert servers(second)["dos-win-mcp"] == wanted()
    assert first.read_bytes() == b'{\n  "theme": "dark"\n}\n'
    assert row()["registered"]
    ok(clients.disconnect("opencode-desktop"))
    assert jsonc.loads(second.read_text()) == {} and profile.files_holding_registration() == []


def test_an_earlier_entry_is_updated_and_its_other_keys_and_comments_stay(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    text = (
        "{\n"
        '  "mcp": {\n'
        '    "servers": {\n'
        '      "dos-win-mcp": {\n'
        '        "type": "local",\n'
        "        // the 0.2.0 venv\n"
        '        "command": ["C:\\\\old\\\\venv\\\\Scripts\\\\dos-win-mcp.exe", "attach", "--port", "9000"],\n'
        '        "disabled": true,\n'
        '        "environment": { "KEEP": "1" }, // mine\n'
        '        "timeout": { "startup": 20000 }\n'
        "      }\n"
        "    }\n"
        "  }\n"
        "}\n"
    )
    path = config(profile, content=text.encode())
    status = row()
    assert not status["registered"] and "Turned off" in status["detail"]
    ok(clients.connect("opencode-desktop"))
    entry = servers(path)["dos-win-mcp"]
    assert entry == {**wanted(), "environment": {"KEEP": "1"}, "timeout": {"startup": 20000}}
    saved = path.read_text()
    for kept in ("// the 0.2.0 venv", '"environment": { "KEEP": "1" }, // mine', '"timeout": { "startup": 20000 }'):
        assert kept in saved
    assert "9000" not in saved and "disabled" not in saved  # the service's port, and switched on
    assert row()["registered"] and not row()["detail"]


def test_the_cli_port_reaches_the_registered_entry(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile)
    common.set_port(9100)
    ok(clients.connect("opencode-desktop"))
    assert servers(path)["dos-win-mcp"]["command"][-2:] == ["--port", "9100"]
    common.set_port(None)
    status = row()
    assert not status["registered"] and "earlier" in status["detail"]
    ok(clients.connect("opencode-desktop"))
    assert servers(path)["dos-win-mcp"] == wanted()


@pytest.mark.parametrize(
    "entry",
    [
        {"type": "local", "command": ["other.exe"]},
        {"type": "remote", "url": "http://127.0.0.1:8765/mcp"},
        {"type": "local", "command": ["ssh", "user@windows-host", "dos-win-mcp attach"]},
        {"type": "remote", "command": ["dos-win-mcp.exe", "attach"]},
        "dos-win-mcp attach",
    ],
)
def test_an_entry_that_is_not_ours_is_never_touched(profile: Profile, entry: Any) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    payload = json.dumps({"mcp": {"servers": {"dos-win-mcp": entry}}}).encode()
    path = config(profile, "opencode.jsonc", payload)
    status = row()
    assert status["installed"] and not status["registered"] and "different server" in status["detail"]
    assert json.loads(status["manual_snippet"]) == {"mcp": {"servers": {"dos-win-mcp": wanted()}}}
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "conflict" and "then retry" in result["message"]
    result = ok(clients.disconnect("opencode-desktop"))
    assert "was kept" in result["message"] and not changed(result)
    assert clients.uninstall()["ok"]
    assert path.read_bytes() == payload
    assert not list(path.parent.glob("*.bak")) and not config(profile).exists()


@pytest.mark.parametrize(
    "payload",
    [
        b"{ not json",
        b"[]",
        b'{"mcp": 12}',
        b'{"mcp": {"servers": ["dos-win-mcp"]}}',
        b'{"mcp": {}, "mcp": {}}',
        b"// only a comment\n",
        b'{"mcp": {"servers": {}}} trailing',
        b"\xff\xfe{\x00}\x00",
    ],
)
def test_a_file_that_cannot_be_read_is_left_alone(profile: Profile, payload: bytes) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, content=payload)
    status = row()
    assert status["installed"] and not status["registered"]
    assert "Could not read MCP settings" in status["detail"] and '"type": "local"' in status["manual_snippet"]
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "unreadable_config"
    assert not clients.uninstall()["ok"]  # reported, not skipped
    assert path.read_bytes() == payload and not list(path.parent.glob("*.bak"))


@pytest.mark.parametrize("versions", [["2.0.0"], ["2.4.2"], ["3.1.0"], ["12.0.0"], ["v2.1"], [""], ["1.2.0", "2.0.0"]])
def test_major_version_two_and_later_is_supported(profile: Profile, versions: list[str]) -> None:  # noqa: F811
    profile.opencode = versions
    assert row()["installed"] and not row()["detail"]
    ok(clients.connect("opencode-desktop"))
    assert row()["registered"]


@pytest.mark.parametrize("versions", [["1.14.3"], ["0.15.2"], ["0.9.0", "1.9.9"]])
def test_an_older_major_version_is_listed_but_not_connected(profile: Profile, versions: list[str]) -> None:  # noqa: F811
    profile.opencode = versions
    # A version 1 file keeps servers directly under "mcp"; it is not read and not written.
    payload = b'{"mcp": {"dos-win-mcp": {"type": "local", "command": ["x"], "enabled": true}}}'
    path = config(profile, content=payload)
    status = row()
    assert status["installed"] and not status["registered"] and not status["manual_snippet"]
    assert f"OpenCode Desktop {versions[-1]} is installed" in status["detail"]
    assert "OpenCode Desktop 2 and later" in status["detail"] and "Update OpenCode" in status["detail"]
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "not_supported" and result["message"] == status["detail"]
    assert path.read_bytes() == payload and not list(path.parent.glob("*.bak"))


def test_without_the_app_nothing_is_written(profile: Profile) -> None:  # noqa: F811
    path = config(profile, content=JSONC)  # the CLI's settings alone do not make the desktop app installed
    assert not row()["installed"]
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "not_installed"
    assert '"type": "local"' in result["client"]["manual_snippet"]
    assert path.read_bytes() == JSONC
    assert clients.uninstall()["ok"] and ok(clients.disconnect("opencode-desktop"))
    assert path.read_bytes() == JSONC and sorted(p.name for p in path.parent.iterdir()) == ["opencode.json"]
    assert not (profile.state / "opencode-registrations.json").exists()  # no record of nothing


def test_uninstall_cleans_the_file_it_wrote_after_the_folder_setting_changes(
    profile: Profile, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    profile.opencode = ["2.4.2"]
    custom = profile.root / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(custom))
    ok(clients.connect("opencode-desktop"))
    written = custom / "opencode" / "opencode.json"
    assert "dos-win-mcp" in servers(written)

    monkeypatch.setenv("OPENCODE_CONFIG_DIR", str(profile.root / "elsewhere"))
    assert locations.opencode_config_dir() == profile.root / "elsewhere"
    assert not row()["registered"]
    profile.opencode = []  # detection is not needed by the cleanup
    assert clients.uninstall()["ok"]
    assert not written.exists()
    assert not (profile.root / "elsewhere").exists()
    assert not (profile.state / "opencode-registrations.json").exists()
    assert not (profile.state / "client-registrations.json").exists() or json.loads(
        (profile.state / "client-registrations.json").read_text()) == []


def test_a_file_changed_meanwhile_is_kept_and_not_claimed(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, "opencode.jsonc", JSONC)
    changed = JSONC.replace(b"provider/model", b"provider/other")
    original_stage = client_config._stage

    def stage(target: Path, content: bytes) -> Path:
        if target == path:
            target.write_bytes(changed)
        return original_stage(target, content)

    with monkeypatch.context() as patch:
        patch.setattr(client_config, "_stage", stage)
        result = clients.connect("opencode-desktop")
        assert not result["ok"] and "changed while registering" in result["message"]
    assert path.read_bytes() == changed
    assert not (profile.state / "opencode-registrations.json").exists()
    ok(clients.connect("opencode-desktop"))
    assert b"provider/other" in path.read_bytes() and row()["registered"]


def test_connected_follows_the_name_opencode_gives(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    now = time.time()
    assert row(lambda: {"opencode": now})["connected"]
    assert not row(lambda: {"opencode": now - 301})["connected"]
    assert not row(lambda: {"claude-ai": now, "codex": now})["connected"]
    others = clients.list_clients(lambda: {"opencode": now})["clients"]
    assert [client["id"] for client in others if client["connected"]] == ["opencode-desktop"]


def test_it_has_no_computer_use_to_switch(profile: Profile) -> None:  # noqa: F811
    for action in ("status", "off"):
        result = clients.computer_use("opencode-desktop", action)
        assert result["ok"] and result["state"] == "off" and not result["manual_steps"]
    result = clients.computer_use("opencode-desktop", "on")
    assert not result["ok"] and result["error"] == "not_supported" and result["state"] == "off"
    assert not profile.opencode_dir.exists()


def test_the_cli_lists_it(profile: Profile, capsys: pytest.CaptureFixture[str]) -> None:  # noqa: F811
    from dos_win_mcp.clients import cli

    profile.opencode = ["2.4.2"]
    assert "opencode-desktop" in clients.CLIENT_IDS and "opencode-cli" not in clients.CLIENT_IDS
    assert cli.main(["list"]) == 0
    assert "opencode-desktop installed" in capsys.readouterr().out
    assert cli.main(["connect", "opencode-desktop", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["client"]["registered"]


# --- Finding the app ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "publisher", "found"),
    [
        ("OpenCode 2.4.2", "OpenCode", True),
        ("OpenCode Beta 3.0.0", "OpenCode", True),
        ("OpenCode", "opencode", True),
        ("OpenCodeX 2.0.0", "OpenCode", False),
        ("My OpenCode 2.0.0", "OpenCode", False),
        ("OpenCode 2.0.0", "Someone Else", False),
        ("OpenCode 2.0.0", None, False),
        (None, "OpenCode", False),
    ],
)
def test_the_app_is_known_by_its_name_and_publisher_not_its_version(name: Any, publisher: Any, found: bool) -> None:
    assert locations.is_opencode_desktop(name, publisher) is found


class FakeRegistry:
    """Enough of ``winreg`` for the uninstall entries: hive -> view -> key name -> values."""

    HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE = 1, 2
    KEY_READ, KEY_WOW64_64KEY, KEY_WOW64_32KEY = 0x20019, 0x100, 0x200

    def __init__(self, keys: dict[tuple[int, int], dict[str, dict[str, Any]]]) -> None:
        self.keys = keys

    class Key:
        def __init__(self, content: dict[str, Any]) -> None:
            self.content = content

        def __enter__(self) -> FakeRegistry.Key:
            return self

        def __exit__(self, *exc: object) -> None:
            return None

    def OpenKey(self, parent: Any, name: str, reserved: int = 0, access: int = 0) -> FakeRegistry.Key:
        if isinstance(parent, FakeRegistry.Key):
            return FakeRegistry.Key(parent.content[name])
        assert name == locations.UNINSTALL_KEY
        view = access & (self.KEY_WOW64_64KEY | self.KEY_WOW64_32KEY)
        if (parent, view) not in self.keys:
            raise FileNotFoundError(name)
        return FakeRegistry.Key(self.keys[(parent, view)])

    def QueryInfoKey(self, key: FakeRegistry.Key) -> tuple[int, int, int]:
        return len(key.content), 0, 0

    def EnumKey(self, key: FakeRegistry.Key, index: int) -> str:
        return list(key.content)[index]

    def QueryValueEx(self, key: FakeRegistry.Key, name: str) -> tuple[Any, int]:
        if name not in key.content:
            raise FileNotFoundError(name)
        return key.content[name], 1


def test_installs_for_this_user_and_for_all_users_are_read_from_the_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    mine = {
        "some-guid": {"DisplayName": "OpenCode 2.4.2", "Publisher": "OpenCode", "DisplayVersion": "2.4.2"},
        "Other": {"DisplayName": "Other app", "Publisher": "OpenCode", "DisplayVersion": "9.9.9"},
        "NoName": {},
    }
    everyone = {"some-guid": {"DisplayName": "OpenCode 1.3.0", "Publisher": "OpenCode", "DisplayVersion": "1.3.0"}}
    unversioned = {"x": {"DisplayName": "OpenCode", "Publisher": "OpenCode"}}
    fake = FakeRegistry({
        (FakeRegistry.HKEY_CURRENT_USER, FakeRegistry.KEY_WOW64_64KEY): mine,
        (FakeRegistry.HKEY_CURRENT_USER, FakeRegistry.KEY_WOW64_32KEY): mine,  # HKCU has one view
        (FakeRegistry.HKEY_LOCAL_MACHINE, FakeRegistry.KEY_WOW64_64KEY): everyone,
        (FakeRegistry.HKEY_LOCAL_MACHINE, FakeRegistry.KEY_WOW64_32KEY): unversioned,
    })
    monkeypatch.setattr(locations.sys, "platform", "win32")
    monkeypatch.setattr(locations, "import_module", lambda name: fake)
    assert sorted(locations.opencode_desktop_versions()) == ["", "1.3.0", "2.4.2"]
    monkeypatch.setattr(locations.sys, "platform", "linux")
    assert locations.opencode_desktop_versions() == []


def test_the_newest_install_decides(monkeypatch: pytest.MonkeyPatch) -> None:
    for versions, refused in ((["1.3.0", "2.4.2"], False), (["1.3.0"], True), ([""], False), ([], False)):
        monkeypatch.setattr(locations, "opencode_desktop_versions", lambda found=versions: found)
        assert bool(opencode.too_old()) is refused


# --- The JSONC editor ---------------------------------------------------------------------

PATH = ["mcp", "servers", "dos-win-mcp"]
ENTRY = {"type": "local", "command": ["python.exe", "-m", "dos_win_mcp", "attach"]}
LAYOUTS = [
    "",
    "{}",
    "{\n}\n",
    '{ "a": 1 }',
    '{\n  "a": 1\n}\n',
    '{\n  "a": 1,\n}\n',
    '{\n\t"a": 1, // note\n\t"mcp": {\n\t\t// mine\n\t\t"servers": {\n\t\t\t"x": {"type": "remote", "url": "u"}, /* keep */\n\t\t},\n\t},\n}\n',
    '// head\r\n{\r\n    "mcp": { "servers": {} } // tail\r\n}\r\n',
    '{"mcp":{"servers":{"x":{}}}}',
    '{\n  "mcp": {\n    "servers": {\n      "x": {} // last\n    }\n  }\n}',
    '{\n  "mcp": {\n    "servers": {\n      "x": {} /* a */ , // b\n    }\n  },\n  "z": [1, 2.5, -3e2, true, null, "q\\"\\u00e9 // not a comment"]\n}\n',
]


@pytest.mark.parametrize("text", LAYOUTS)
def test_an_edit_changes_only_our_key_in_any_layout(text: str) -> None:
    before = jsonc.loads(text) or {}
    added = jsonc.set_value(text, PATH, ENTRY)
    data = jsonc.loads(added)
    assert data["mcp"]["servers"].pop("dos-win-mcp") == ENTRY
    assert client_config._pruned(data) == client_config._pruned(before)
    if text.strip():
        assert added.count("//") == text.count("//") and added.count("/*") == text.count("/*")
        assert ("\r\n" in added) == ("\r\n" in text) and ("\t" in added) == ("\t" in text)
    removed = jsonc.remove(added, PATH)
    assert jsonc.loads(removed) == {**before, "mcp": {**before.get("mcp", {}), "servers": before.get("mcp", {}).get("servers", {})}}
    if "\n" in text and "mcp" in before:
        assert removed == text  # a file laid out over lines comes back exactly
    assert jsonc.remove(removed, PATH) == removed


def test_an_emptied_object_goes_unless_it_holds_a_comment() -> None:
    assert jsonc.remove_if_empty('{"mcp": {"servers": {}}}', ["mcp", "servers"]) == '{"mcp": {}}'
    kept = '{"mcp": {"servers": { /* later */ }}}'
    assert jsonc.remove_if_empty(kept, ["mcp", "servers"]) == kept
    assert jsonc.remove_if_empty('{"mcp": {"servers": {"x": 1}}}', ["mcp", "servers"]) == '{"mcp": {"servers": {"x": 1}}}'
    assert jsonc.remove_if_empty("{}", ["mcp"]) == "{}"


@pytest.mark.parametrize(
    "text",
    ['{"a": 1', '{"a" 1}', "{'a': 1}", '{"a": 1} x', '{"a": 1, "a": 2}', '{"a": /* open', '{"a": "x\ny"}', "{a: 1}",
     '{"a": 01}', '{"a": [1 2]}', "[" * 500],
)
def test_text_that_is_not_jsonc_is_refused_not_guessed(text: str) -> None:
    with pytest.raises(jsonc.JsoncError):
        jsonc.parse(text)


def test_setting_through_something_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(jsonc.JsoncError):
        jsonc.set_value('{"mcp": []}', PATH, ENTRY)
    with pytest.raises(jsonc.JsoncError):
        jsonc.set_value("[]", PATH, ENTRY)
    with pytest.raises(jsonc.JsoncError):
        jsonc.set_value("// nothing yet\n", PATH, ENTRY)


# --- Read as OpenCode reads it ------------------------------------------------------------
# OpenCode's reader ends a line, and so a // comment, at a lone carriage return too. Reading it
# otherwise hides what follows the comment, and an edit then lands beside the person's settings.

BARE_CR = '{\n  // my servers\r  "mcp": {"servers": {"github": {"type": "remote", "url": "https://example.test/mcp"}}},\n  "theme": "dark"\n}\n'


def test_a_comment_ends_at_a_lone_carriage_return() -> None:
    assert jsonc.loads(BARE_CR) == {
        "mcp": {"servers": {"github": {"type": "remote", "url": "https://example.test/mcp"}}}, "theme": "dark"}
    added = jsonc.set_value(BARE_CR, PATH, ENTRY)
    assert added.count('"mcp"') == 1 and added.count('"servers"') == 1  # ours joined theirs: no second "mcp"
    assert jsonc.loads(added)["mcp"]["servers"] == {
        "github": {"type": "remote", "url": "https://example.test/mcp"}, "dos-win-mcp": ENTRY}
    assert jsonc.loads(jsonc.remove(added, PATH)) == jsonc.loads(BARE_CR)
    assert jsonc.loads('// a\r{"b": 1} // c\r') == {"b": 1}
    assert jsonc.loads("// only a comment\r// and another\r") is None
    with pytest.raises(jsonc.JsoncError, match="line 3"):  # lines are counted the same way
        jsonc.parse('{\r  "a": 1,\r  b\r}')


def test_connect_keeps_the_servers_that_follow_a_comment_ended_by_a_carriage_return(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, content=BARE_CR.encode())
    ok(clients.connect("opencode-desktop"))
    assert servers(path) == {"github": {"type": "remote", "url": "https://example.test/mcp"}, "dos-win-mcp": wanted()}
    assert path.read_bytes().count(b'"mcp"') == 1
    ok(clients.disconnect("opencode-desktop"))
    assert jsonc.loads(path.read_text()) == jsonc.loads(BARE_CR)


def test_a_server_of_our_name_after_such_a_comment_is_still_a_conflict(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    payload = b'{"mcp": {"servers": { // mine\r "dos-win-mcp": {"type": "remote", "url": "https://example.test/mcp"}}}}'
    path = config(profile, content=payload)
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "conflict"
    assert path.read_bytes() == payload


def test_a_file_with_carriage_returns_only_keeps_them() -> None:
    text = '{\r  "theme": "dark", // mine\r  "mcp": {\r    "servers": {\r      "x": {}\r    }\r  }\r}\r'
    added = jsonc.set_value(text, PATH, ENTRY)
    assert "\n" not in added and jsonc.loads(added)["mcp"]["servers"]["dos-win-mcp"] == ENTRY
    assert '\r      "dos-win-mcp": {\r        "type": "local",\r' in added
    assert jsonc.remove(added, PATH) == text


@pytest.mark.parametrize(
    "text",
    ['{"a": 1\u0663}', '{"a": \u0661}', '{"a": 1.\u0665}', '{"a": 1e\u0669}',  # digits of another script
     '{"a": "x\ry"}',  # a string does not cross a line
     '{"a":\u00a01}', '{"a":\x0c1}', '{"a":\u20281}', '\ufeff{"a": 1}'],  # white space is a space, a tab or a line end
)
def test_only_the_digits_and_white_space_json_has_are_read_as_such(text: str) -> None:
    with pytest.raises(jsonc.JsoncError):
        jsonc.parse(text)


def test_a_comment_between_a_value_and_its_comma_stays_when_the_value_goes() -> None:
    text = '{\n  "mcp": {\n    "servers": {\n      "dos-win-mcp": {"type": "local"} /* note */ ,\n      "x": {}\n    }\n  }\n}\n'
    removed = jsonc.remove(text, PATH)
    assert "/* note */" in removed and jsonc.loads(removed) == {"mcp": {"servers": {"x": {}}}}
    text = '{"a": {"disabled": true // why\n, "b": 1}}'
    removed = jsonc.remove(text, ["a", "disabled"])
    assert "// why\n" in removed and jsonc.loads(removed) == {"a": {"b": 1}}
    # Without a comment there, the comma still goes with the value, across any white space.
    assert jsonc.remove('{"a": 1 \n , "b": 2}', ["a"]) == '{"b": 2}'


def test_a_value_moves_to_another_text_in_the_characters_it_was_written_in() -> None:
    written = '{\r\n    "type": "local", // mine\r\n    /* two\r\n       lines */ "command": ["x", "attach"]\r\n  }'
    text = '{\r\n "mcp": {"servers": {\r\n  "dos-win-mcp": ' + written + '\r\n }}\r\n}\r\n'
    assert jsonc.source(text, PATH) == (written, "  ")
    assert jsonc.source(text, ["mcp", "servers", "other"]) is None and jsonc.source("", PATH) is None
    assert jsonc.source("[1]", PATH) is None and jsonc.source('{"mcp": 1}', PATH) is None

    # Into a file indented with tabs and ended with line feeds: each line moves, the comments come along.
    target = jsonc.set_value('{\n\t"mcp": {\n\t\t"servers": {\n\t\t\t"x": {}\n\t\t}\n\t}\n}\n', PATH, ENTRY)
    moved = jsonc.with_source(target, PATH, written, "  ")
    assert jsonc.loads(moved)["mcp"]["servers"] == {"x": {}, "dos-win-mcp": {"type": "local", "command": ["x", "attach"]}}
    assert ('\t\t\t"dos-win-mcp": {\n\t\t\t  "type": "local", // mine\n'
            '\t\t\t  /* two\n\t\t\t     lines */ "command": ["x", "attach"]\n\t\t\t}\n') in moved
    # Back where it came from it is what it was, to the character.
    assert jsonc.with_source(jsonc.set_value(jsonc.remove(text, PATH), PATH, ENTRY), PATH, written, "  ") == text
    with pytest.raises(jsonc.JsoncError):
        jsonc.with_source("{}", PATH, written, "")


def test_an_emptied_object_with_a_comment_before_its_brace_stays() -> None:
    kept = '{"mcp" /* my servers */ : {}, "theme": "dark"}'
    assert jsonc.remove_if_empty(kept, ["mcp"]) == kept
    kept = '{"mcp": // my servers\n  {}}'
    assert jsonc.remove_if_empty(kept, ["mcp"]) == kept
    assert jsonc.remove_if_empty('{"mcp" : {}, "theme": "dark"}', ["mcp"]) == '{"theme": "dark"}'


@pytest.mark.parametrize(
    "text",
    [
        '{\n  "mcp": {\n    "servers": {\n      "x": {}, // last  \n\n    }\n  }\n}\n',  # trailing spaces, a blank line
        '{\n  "mcp": {\n    "servers": {\n      "x": {}\n\n\n    }\n  }\n}\n',
        '{\r\n\t"mcp": {\r\n\t\t"servers": {\r\n\t\t\t"x": {} /* a */\t\r\n\r\n\t\t}\r\n\t}\r\n}',
    ],
)
def test_blank_lines_and_trailing_spaces_before_the_closing_brace_stay(text: str) -> None:
    added = jsonc.set_value(text, PATH, ENTRY)
    assert jsonc.loads(added)["mcp"]["servers"]["dos-win-mcp"] == ENTRY
    kept = text.replace('"x": {}', '"x": {},') if '"x": {},' not in text else text
    lines = added.replace("\r\n", "\n").split("\n")
    assert [line for line in kept.replace("\r\n", "\n").split("\n") if line in lines] == kept.replace("\r\n", "\n").split("\n")
    assert jsonc.remove(added, PATH) == text


def test_the_indentation_is_the_documents_not_a_comments() -> None:
    text = '/*\n * My notes\n */\n{\n    "mcp": {\n        "servers": {}\n    }\n}\n'
    added = jsonc.set_value(text, PATH, ENTRY)
    assert '\n            "dos-win-mcp": {\n                "type": "local",\n' in added
    assert jsonc.set_value('/*\n * notes\n */\n{}\n', ["a"], {"b": 1}) == '/*\n * notes\n */\n{\n  "a": {\n    "b": 1\n  }\n}\n'
    tabs = '{\n\t"z": [\n\t\t1\n\t]\n}\n'
    assert '\n\t"a": {\n\t\t"b": 1\n\t}\n' in jsonc.set_value(tabs, ["a"], {"b": 1})


# --- Two files, and what can go wrong around them -----------------------------------------


def test_disconnect_removes_what_it_can_when_the_other_file_cannot_be_read(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, "opencode.jsonc", JSONC)
    ok(clients.connect("opencode-desktop"))
    twice = b'{"theme": "dark", "theme": "light"}'  # OpenCode reads this; we do not edit what we cannot read
    broken = config(profile, "opencode.json", twice)

    result = clients.disconnect("opencode-desktop")
    assert not result["ok"] and result["error"] == "unreadable_config"
    assert f"Removed dos-win-mcp from {path}." in result["message"] and str(broken) in result["message"]
    assert result["client"]["manual_snippet"] == ""  # nothing to paste: this was a removal
    assert path.read_bytes() == JSONC and broken.read_bytes() == twice
    assert not list(path.parent.glob("*.bak"))
    assert not (profile.state / "opencode-registrations.json").exists()

    broken.unlink()
    assert not changed(ok(clients.disconnect("opencode-desktop")))


def test_a_second_file_that_fails_leaves_the_first_connected_and_claimed(
    profile: Profile, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    profile.opencode = ["2.4.2"]
    old = b'{\n  "mcp": {\n    "servers": {\n      "dos-win-mcp": {"type": "local", "command": ["C:\\\\old\\\\dos-win-mcp.exe", "attach"]}\n    }\n  }\n}\n'
    first, second = config(profile, "opencode.json", old), config(profile, "opencode.jsonc", old)
    write = client_config.write

    def failing(path: Path, before: bytes | None, after: bytes, *, backup: bool = True) -> None:
        if path == second:
            raise common.ClientError(f"{path} changed while registering. Close the client and retry.")
        write(path, before, after, backup=backup)

    with monkeypatch.context() as patch:
        patch.setattr(client_config, "write", failing)
        result = clients.connect("opencode-desktop")
    assert not result["ok"] and "changed while registering" in result["message"]
    assert servers(first)["dos-win-mcp"] == wanted() and second.read_bytes() == old
    claimed = json.loads((profile.state / "opencode-registrations.json").read_text())
    assert [record["path"] for record in claimed] == [str(first)]  # the file we wrote is ours to clean up
    assert not row()["registered"] and "earlier dos-win-mcp install" in row()["detail"]

    assert changed(ok(clients.connect("opencode-desktop")))
    assert servers(second)["dos-win-mcp"] == wanted() and row()["registered"]
    assert clients.uninstall()["ok"] and profile.files_holding_registration() == []


def test_a_file_with_a_byte_order_mark_keeps_it(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    marked = b"\xef\xbb\xbf" + JSONC
    path = config(profile, "opencode.jsonc", marked)
    ok(clients.connect("opencode-desktop"))
    saved = path.read_bytes()
    assert saved.startswith(b"\xef\xbb\xbf//") and saved.count(b"\xef\xbb\xbf") == 1
    assert servers(path)["dos-win-mcp"] == wanted() and row()["registered"]
    ok(clients.disconnect("opencode-desktop"))
    assert path.read_bytes() == marked


def test_an_argument_utf8_cannot_hold_is_an_error_not_a_crash(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    # An earlier entry of ours whose extra argument is half a surrogate pair: JSON allows the escape.
    payload = b'{"mcp": {"servers": {"dos-win-mcp": {"type": "local", "command": ["dos-win-mcp.exe", "attach", "\\ud800x"]}}}}'
    path = config(profile, content=payload)
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "unreadable_config" and "Could not edit" in result["message"]
    assert path.read_bytes() == payload and not list(path.parent.glob("*.bak"))
    assert not (profile.state / "opencode-registrations.json").exists()
    assert changed(ok(clients.disconnect("opencode-desktop")))  # taking it out needs no such character
    assert json.loads(path.read_text()) == {}  # their file, so it stays


def test_connect_succeeds_when_only_the_setup_record_cannot_be_deleted(
    profile: Profile, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    from dos_win_mcp.clients import suspension

    profile.opencode = ["2.4.2"]
    path = config(profile)

    def locked() -> None:
        raise common.ClientError("Could not delete the record. Delete it yourself.")

    monkeypatch.setattr(suspension, "forget", locked)
    result = ok(clients.connect("opencode-desktop"))
    assert changed(result) and result["client"]["registered"] and servers(path)["dos-win-mcp"] == wanted()
    # Disconnect drops the record before it removes anything, so there the failure changes nothing.
    result = clients.disconnect("opencode-desktop")
    assert not result["ok"] and "Could not delete the record" in result["message"]
    assert servers(path)["dos-win-mcp"] == wanted()


def test_a_registry_that_cannot_be_read_is_said_to_be_that(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    def denied() -> list[str]:
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(locations, "opencode_desktop_versions", denied)
    path = config(profile, "opencode.jsonc", JSONC)
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "check_failed"
    assert "whether OpenCode Desktop is installed" in result["message"] and "Access is denied" in result["message"]
    assert "Could not update" not in result["message"] and "Nothing was changed" in result["message"]
    assert path.read_bytes() == JSONC and not profile.state.exists()
    status = row()
    assert not status["installed"] and "Could not check OpenCode Desktop" in status["detail"]


def test_the_same_key_name_in_both_views_of_the_machine_hive_is_two_installs(monkeypatch: pytest.MonkeyPatch) -> None:
    def app(version: str) -> dict[str, dict[str, Any]]:
        return {"opencode": {"DisplayName": f"OpenCode {version}", "Publisher": "OpenCode", "DisplayVersion": version}}

    fake = FakeRegistry({
        (FakeRegistry.HKEY_CURRENT_USER, FakeRegistry.KEY_WOW64_64KEY): app("2.3.0"),
        (FakeRegistry.HKEY_CURRENT_USER, FakeRegistry.KEY_WOW64_32KEY): app("2.3.0"),  # the same key again
        (FakeRegistry.HKEY_LOCAL_MACHINE, FakeRegistry.KEY_WOW64_64KEY): app("2.0.0"),
        (FakeRegistry.HKEY_LOCAL_MACHINE, FakeRegistry.KEY_WOW64_32KEY): app("1.9.0"),
    })
    monkeypatch.setattr(locations.sys, "platform", "win32")
    monkeypatch.setattr(locations, "import_module", lambda name: fake)
    assert sorted(locations.opencode_desktop_versions()) == ["1.9.0", "2.0.0", "2.3.0"]
    del fake.keys[(FakeRegistry.HKEY_CURRENT_USER, FakeRegistry.KEY_WOW64_64KEY)]
    del fake.keys[(FakeRegistry.HKEY_CURRENT_USER, FakeRegistry.KEY_WOW64_32KEY)]
    assert sorted(locations.opencode_desktop_versions()) == ["1.9.0", "2.0.0"]
    assert opencode.too_old() is None and opencode.installed()  # the supported one counts


# --- What the tray is told ----------------------------------------------------------------


def test_the_row_says_no_restart_is_needed_and_whether_connect_can_work(profile: Profile) -> None:  # noqa: F811
    rows = {client["id"]: client for client in clients.list_clients()["clients"]}
    assert not rows["opencode-desktop"]["needs_restart"]
    assert all(client["needs_restart"] for name, client in rows.items() if name != "opencode-desktop")
    assert not any(client["can_connect"] for client in rows.values())  # nothing is installed here
    assert list(rows["other"])[-2:] == ["needs_restart", "can_connect"] == list(rows["claude-code"])[-2:]

    profile.opencode = ["2.4.2"]
    assert row()["can_connect"]
    profile.opencode = ["1.14.3"]
    old = row()
    assert old["installed"] and not old["can_connect"] and "Update OpenCode" in old["detail"]
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and not result["client"]["can_connect"]


# --- Ending where the person started ------------------------------------------------------


@pytest.mark.parametrize("leave", [lambda: clients.disconnect("opencode-desktop"), clients.uninstall])
def test_a_file_connect_made_goes_when_nothing_else_is_in_it(profile: Profile, leave: Any) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile)
    ok(clients.connect("opencode-desktop"))
    assert json.loads((profile.state / "opencode-registrations.json").read_text()) == [
        {"path": str(path), "owners": ["opencode-desktop"], "created": True}]
    assert leave()["ok"]
    assert not path.exists() and not list(path.parent.iterdir())
    assert not list(profile.state.glob("opencode*"))  # nor an empty ledger
    assert leave()["ok"] and not path.exists()


@pytest.mark.parametrize("theirs", [b"{}", b"{}\n", b"{\n}\n", b"", b"// mine\n{}\n"])
def test_a_file_the_person_had_stays_even_when_it_holds_nothing(profile: Profile, theirs: bytes) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, content=theirs)
    ok(clients.connect("opencode-desktop"))
    assert "created" not in (profile.state / "opencode-registrations.json").read_text()
    ok(clients.disconnect("opencode-desktop"))
    assert path.exists() and jsonc.loads(path.read_text()) in ({}, None)
    assert b"mine" in path.read_bytes() or b"mine" not in theirs
    assert not (profile.state / "opencode-registrations.json").exists()
    assert clients.uninstall()["ok"] and path.exists()


def test_a_file_connect_made_stays_once_the_person_puts_something_in_it(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile)
    ok(clients.connect("opencode-desktop"))
    path.write_text(path.read_text().replace('{\n  "mcp"', '{\n  "theme": "dark",\n  "mcp"', 1))
    ok(clients.disconnect("opencode-desktop"))
    assert json.loads(path.read_text()) == {"theme": "dark"}

    ok(clients.connect("opencode-desktop"))  # not made by us this time
    path.write_text(json.dumps({"mcp": {"servers": {"dos-win-mcp": wanted()}}}))
    ok(clients.disconnect("opencode-desktop"))
    assert json.loads(path.read_text()) == {}


def test_a_ledger_left_empty_by_an_earlier_build_is_cleared(profile: Profile) -> None:  # noqa: F811
    profile.state.mkdir()
    (profile.state / "opencode-registrations.json").write_text("[]\n")
    assert not changed(ok(clients.disconnect("opencode-desktop")))
    assert not (profile.state / "opencode-registrations.json").exists()
