"""``clients suspend`` and ``clients resume``: OpenCode's entry out of the way while setup runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from clients_profile import Profile, profile  # noqa: F401 - fixture
from test_clients_opencode import JSONC, config, ok, row, servers, wanted

from dos_win_mcp import clients
from dos_win_mcp.clients import cli, client_config, suspension

RECORD = "suspended-registrations.json"


def registered(profile: Profile, name: str = "opencode.jsonc", content: bytes | None = JSONC) -> Path:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, name, content)
    ok(clients.connect("opencode-desktop"))
    return path


def personalised(path: Path) -> bytes:
    """The registered file after its owner added keys and comments inside our entry."""
    text = path.read_bytes().decode()
    edited = text.replace(
        '        "type": "local",\r\n',
        '        "type": "local", // do not touch\r\n'
        '        /* mine */ "environment": { "DISPLAY_SCALE": "1" },\r\n'
        '        "timeout": { "startup": 20000 },\r\n',
    )
    assert edited != text
    path.write_bytes(edited.encode())
    return path.read_bytes()


def test_the_entry_leaves_and_comes_back_byte_for_byte(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = personalised(path)
    entry = servers(path)["dos-win-mcp"]
    assert entry == {**wanted(), "environment": {"DISPLAY_SCALE": "1"}, "timeout": {"startup": 20000}}
    ledger = (profile.state / "opencode-registrations.json").read_bytes()

    result = ok(clients.suspend())
    assert result == {"ok": True, "changed": True, "files": [str(path)], "issues": [], "message": result["message"]}
    assert "until setup has finished" in result["message"]
    assert path.read_bytes() == JSONC  # nothing of ours is left in the file, nothing of theirs is gone
    assert not row()["registered"]
    # Still our registration: the ledger and the backup Connect kept are as they were.
    assert (profile.state / "opencode-registrations.json").read_bytes() == ledger
    assert client_config.backup_path(path).read_bytes() == JSONC

    result = ok(clients.resume())
    assert result["changed"] and result["files"] == [str(path)] and "as it was" in result["message"]
    assert path.read_bytes() == before
    assert not (profile.state / RECORD).exists()
    assert row()["registered"]
    assert ok(clients.resume()) == {"ok": True, "changed": False, "files": [], "issues": [],
                                    "message": "Nothing was waiting to be put back."}
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "content",
    [
        None,  # the file Connect made: ours is its only content
        b"\xef\xbb\xbf{\r\n\t\"theme\": \"dark\"\r\n}",  # a byte order mark, tabs, no final newline
        b'{"mcp":{"servers":{"other":{"type":"remote","url":"https://example.test/mcp"}}},"theme":"caf\xc3\xa9"}',
    ],
)
def test_any_layout_comes_back_as_it_was(profile: Profile, content: bytes | None) -> None:  # noqa: F811
    path = registered(profile, "opencode.json", content)
    before = path.read_bytes()
    assert ok(clients.suspend())["changed"]
    assert b"dos-win-mcp" not in path.read_bytes()
    assert ok(clients.resume())["changed"]
    assert path.read_bytes() == before


def test_each_file_gets_its_own_entry_back(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    old = '{\n  "mcp": {\n    "servers": {\n      "dos-win-mcp": {\n        "type": "local",\n' \
          '        "command": ["C:\\\\old\\\\Scripts\\\\dos-win-mcp.exe", "attach"], // 0.2.0\n' \
          '        "disabled": true\n      }\n    }\n  }\n}\n'
    first = config(profile, "opencode.json", old.encode())
    ours = b'      "dos-win-mcp": { "type": "local", "command": ["python", "-m", "dos_win_mcp", "attach"] }, // by hand\r\n'
    second = config(profile, "opencode.jsonc", JSONC.replace(b"    },\r\n  },", ours + b"    },\r\n  },"))
    before = {first: first.read_bytes(), second: second.read_bytes()}
    assert all("dos-win-mcp" in servers(path) for path in before)

    result = ok(clients.suspend())
    assert sorted(result["files"]) == sorted(map(str, before))
    assert all(b"dos-win-mcp" not in path.read_bytes() for path in before)
    assert sorted(ok(clients.resume())["files"]) == sorted(map(str, before))
    assert {path: path.read_bytes() for path in before} == before  # also the one that was switched off


def test_without_a_registration_nothing_is_written(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    path = config(profile, "opencode.jsonc", JSONC)
    assert ok(clients.suspend()) == {"ok": True, "changed": False, "files": [], "issues": [],
                                     "message": "dos-win-mcp is not registered with OpenCode Desktop."}
    profile.opencode = []  # nor does it matter whether OpenCode is installed
    assert not ok(clients.suspend())["changed"] and not ok(clients.resume())["changed"]
    assert path.read_bytes() == JSONC and not list(profile.state.glob("*.json"))


def test_a_server_of_our_name_that_is_not_ours_stays(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    theirs = b'{"mcp": {"servers": {"dos-win-mcp": {"type": "local", "command": ["ssh", "lab", "dos-win-mcp", "attach"]}}}}'
    path = config(profile, content=theirs)
    assert not ok(clients.suspend())["changed"]
    assert path.read_bytes() == theirs and not (profile.state / RECORD).exists()


def test_a_file_edited_meanwhile_gets_the_entry_back_with_every_key(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    personalised(path)
    entry = servers(path)["dos-win-mcp"]
    ok(clients.suspend())
    edited = path.read_bytes().replace(b"provider/model", b"provider/other")
    path.write_bytes(edited)

    assert ok(clients.resume())["changed"]
    assert servers(path)["dos-win-mcp"] == entry
    assert servers(path)["other"] == {"type": "remote", "url": "https://example.test/mcp"}
    saved = path.read_bytes()
    assert b"provider/other" in saved and b"// keep me" in saved and b"/* servers I use */" in saved
    assert not (profile.state / RECORD).exists() and row()["registered"]


def test_a_file_deleted_meanwhile_is_made_again(profile: Profile) -> None:  # noqa: F811
    path = registered(profile, "opencode.json", None)
    ok(clients.suspend())
    path.unlink()
    assert ok(clients.resume())["changed"]
    assert servers(path) == {"dos-win-mcp": wanted()}


def test_connecting_meanwhile_settles_it(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    personalised(path)
    ok(clients.suspend())
    assert ok(clients.connect("opencode-desktop"))["restart_needed"]
    assert not (profile.state / RECORD).exists()
    saved = path.read_bytes()
    assert not ok(clients.resume())["changed"] and path.read_bytes() == saved
    assert servers(path)["dos-win-mcp"] == wanted()


def test_an_entry_put_back_by_hand_is_left_alone(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    ok(clients.suspend())
    theirs = {"type": "local", "command": ["ssh", "lab", "dos-win-mcp", "attach"]}
    path.write_bytes(json.dumps({"mcp": {"servers": {"dos-win-mcp": theirs}}}).encode())
    saved = path.read_bytes()
    assert ok(clients.resume()) == {"ok": True, "changed": False, "files": [], "issues": [],
                                    "message": "Nothing was waiting to be put back."}
    assert path.read_bytes() == saved and not (profile.state / RECORD).exists()


@pytest.mark.parametrize("settle", [lambda: clients.disconnect("opencode-desktop"), clients.uninstall])
def test_disconnect_and_uninstall_end_it(profile: Profile, settle: Any) -> None:  # noqa: F811
    path = registered(profile)
    ok(clients.suspend())
    assert (profile.state / RECORD).exists()
    assert settle()["ok"]
    assert not (profile.state / RECORD).exists()
    assert not ok(clients.resume())["changed"]
    assert path.read_bytes() == JSONC
    assert profile.files_holding_registration() == [] and not list(path.parent.glob("*.bak"))


def test_what_cannot_be_put_back_stays_on_record(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = path.read_bytes()
    ok(clients.suspend())
    without = path.read_bytes()
    path.write_bytes(b"{ not json")

    result = clients.resume()
    assert not result["ok"] and result["error"] == "unreadable_config" and not result["changed"]
    assert str(path) in result["message"] and result["issues"] == [result["message"]]
    assert path.read_bytes() == b"{ not json" and (profile.state / RECORD).exists()

    path.write_bytes(without)
    assert ok(clients.resume())["changed"] and path.read_bytes() == before


def test_one_unreadable_file_does_not_keep_the_other_in(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    broken = config(profile, "opencode.json", b"{ not json")
    result = clients.suspend()
    assert not result["ok"] and result["error"] == "unreadable_config"
    assert result["changed"] and result["files"] == [str(path)] and str(broken) in result["message"]
    assert path.read_bytes() == JSONC and broken.read_bytes() == b"{ not json"
    assert ok(clients.resume())["files"] == [str(path)]


def test_a_file_changed_while_suspending_keeps_its_entry(profile: Profile, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    path = registered(profile)
    changed = path.read_bytes().replace(b"provider/model", b"provider/other")
    original_stage = client_config._stage

    def stage(target: Path, content: bytes) -> Path:
        if target == path:
            target.write_bytes(changed)
        return original_stage(target, content)

    with monkeypatch.context() as patch:
        patch.setattr(client_config, "_stage", stage)
        result = clients.suspend()
    assert not result["ok"] and not result["changed"] and "changed while registering" in result["message"]
    assert path.read_bytes() == changed and not (profile.state / RECORD).exists()


def test_suspending_again_keeps_what_is_already_out(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = personalised(path)
    ok(clients.suspend())
    record = (profile.state / RECORD).read_bytes()
    assert not ok(clients.suspend())["changed"]  # a second setup, after one that died
    assert (profile.state / RECORD).read_bytes() == record
    ok(clients.resume())
    assert path.read_bytes() == before


def test_a_file_registered_under_another_folder_setting_is_found(
    profile: Profile, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    profile.opencode = ["2.4.2"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(profile.root / "xdg"))
    ok(clients.connect("opencode-desktop"))
    written = profile.root / "xdg" / "opencode" / "opencode.json"
    before = written.read_bytes()
    monkeypatch.delenv("XDG_CONFIG_HOME")  # setup's environment need not be OpenCode's
    assert ok(clients.suspend())["files"] == [str(written)]
    assert ok(clients.resume())["files"] == [str(written)] and written.read_bytes() == before


def test_the_record_holds_what_left_the_file_not_the_file(profile: Profile) -> None:  # noqa: F811
    secret = b'{\n  "provider": { "example": { "options": { "apiKey": "sk-not-ours-to-copy" } } }\n}\n'
    path = registered(profile, "opencode.json", secret)
    ok(clients.suspend())
    record = (profile.state / RECORD).read_text(encoding="utf-8")
    assert "sk-not-ours-to-copy" not in record and "apiKey" not in record
    saved = json.loads(record)
    assert saved["version"] == 1 and [item["path"] for item in saved["files"]] == [str(path)]
    assert saved["files"][0]["entry"] == wanted() and '"dos-win-mcp"' in saved["files"][0]["removed"]


@pytest.mark.parametrize("content", [b"not json", b'{"version": 2, "files": []}', b'{"version": 1, "files": [{"path": "x"}]}'])
def test_a_record_that_cannot_be_read_is_reported_not_guessed(profile: Profile, content: bytes) -> None:  # noqa: F811
    path = registered(profile)
    before = path.read_bytes()
    profile.state.mkdir(exist_ok=True)
    (profile.state / RECORD).write_bytes(content)
    for step in (clients.suspend, clients.resume):
        result = step()
        assert not result["ok"] and not result["changed"] and RECORD in result["message"]
    assert path.read_bytes() == before and (profile.state / RECORD).read_bytes() == content
    ok(clients.connect("opencode-desktop"))  # what the message says to do
    assert not (profile.state / RECORD).exists()


def test_the_difference_is_exact_whatever_repeats_around_it() -> None:
    cases = [("aXa", "aa"), ("aaa", "aa"), ("abcabc", "abc"), ("x", ""), ("{\n}\n", "{}\n"), ("é[1]é", "éé")]
    for before, after in cases:
        record = suspension.Suspended.taken(Path("/x"), before.encode(), after.encode(), {})
        assert record.restored(after.encode()) == before.encode()
        assert record.restored(after.encode() + b" ") is None and record.restored(None) is None


def test_the_command_line_prints_one_object_and_the_exit_code_follows_ok(
    profile: Profile, capsys: pytest.CaptureFixture[str]  # noqa: F811
) -> None:
    path = registered(profile)
    before = path.read_bytes()
    capsys.readouterr()
    assert cli.main(["suspend", "--json"]) == 0
    reply = json.loads(capsys.readouterr().out)
    assert list(reply) == ["ok", "changed", "files", "issues", "message"] and reply["changed"] is True
    assert cli.main(["resume"]) == 0
    assert capsys.readouterr().out.strip() == "Put dos-win-mcp back in OpenCode Desktop's settings as it was."
    assert path.read_bytes() == before

    config(profile, "opencode.json", b"{ not json")
    assert cli.main(["suspend", "--json"]) == 1
    reply = json.loads(capsys.readouterr().out)
    assert list(reply) == ["ok", "error", "changed", "files", "issues", "message"]
    assert reply["error"] == "unreadable_config" and reply["changed"] is True
    assert cli.main(["resume", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["files"] == [str(path)]
    with pytest.raises(SystemExit) as stopped:  # no client to name: setup runs it bare
        cli.main(["suspend", "opencode-desktop", "--json"])
    assert stopped.value.code == 1 and json.loads(capsys.readouterr().out)["error"] == "usage"


@pytest.mark.parametrize("leave", [lambda: clients.disconnect("opencode-desktop"), clients.uninstall])
def test_a_file_connect_made_is_not_left_empty_by_setup(profile: Profile, leave: Any) -> None:  # noqa: F811
    path = registered(profile, "opencode.json", None)
    before = path.read_bytes()
    ok(clients.suspend())
    assert json.loads(path.read_text()) == {}  # only for as long as setup runs
    ok(clients.resume())
    assert path.read_bytes() == before  # an upgrade ends where it started

    ok(clients.suspend())
    assert leave()["ok"]  # the uninstaller, or a person, after the entry was already out
    assert not path.exists() and not list(profile.state.glob("opencode*")) and not (profile.state / RECORD).exists()
    assert profile.files_holding_registration() == []


def test_a_codemode_key_the_person_added_survives_connect_upgrade_and_setup(profile: Profile) -> None:  # noqa: F811
    """``"codemode": false`` has OpenCode offer our tools directly. We never write it and never drop it."""
    profile.opencode = ["2.4.2"]
    current = {**wanted(), "codemode": False}
    path = config(profile, content=json.dumps({"mcp": {"servers": {"dos-win-mcp": current}}}, indent=2).encode())
    before = path.read_bytes()
    assert row()["registered"]  # the key does not make the entry someone else's, or out of date
    assert not ok(clients.connect("opencode-desktop"))["restart_needed"] and path.read_bytes() == before
    ok(clients.suspend())
    assert "codemode" not in path.read_text()
    ok(clients.resume())
    assert path.read_bytes() == before

    # An entry from an earlier install, with the key: Connect moves it to this install and keeps the key.
    older = {"type": "local", "command": ["C:\\old\\venv\\Scripts\\dos-win-mcp.exe", "attach"], "codemode": False}
    path.write_text(json.dumps({"mcp": {"servers": {"dos-win-mcp": older}}}, indent=2))
    assert not row()["registered"]
    assert ok(clients.connect("opencode-desktop"))["restart_needed"]
    assert servers(path)["dos-win-mcp"] == current
    # And when the file was edited while setup had the entry out, it goes back as a value, key included.
    ok(clients.suspend())
    path.write_text('{\n  "theme": "dark"\n}\n')
    ok(clients.resume())
    assert servers(path)["dos-win-mcp"] == current
