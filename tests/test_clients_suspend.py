"""``clients suspend`` and ``clients resume``: OpenCode's entry out of the way while setup runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from clients_profile import Profile, profile  # noqa: F401 - fixture
from test_clients_opencode import JSONC, LAYOUTS, config, ok, row, servers, wanted

from dos_win_mcp import clients
from dos_win_mcp.clients import cli, client_config, ledger, suspension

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


def test_a_file_edited_meanwhile_gets_the_entry_back_with_every_key_and_comment(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = personalised(path)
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
    # The entry is back in the characters it was written in: the comments inside it, and every other line.
    assert b'"type": "local", // do not touch\r\n' in saved and b"/* mine */" in saved
    assert saved == before.replace(b"provider/model", b"provider/other")


def test_an_entry_put_into_an_edited_file_takes_its_indentation_and_line_endings(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    personalised(path)
    entry = servers(path)["dos-win-mcp"]
    ok(clients.suspend())
    # Reformatted meanwhile: tabs, line feeds, and no servers left to copy a layout from.
    path.write_bytes(b'{\n\t"theme": "dark",\n\t"mcp": {\n\t\t"servers": {\n\t\t\t"mine": {"type": "remote", "url": "https://example.test"}\n\t\t}\n\t}\n}\n')
    assert ok(clients.resume())["changed"]
    saved = path.read_text()
    assert servers(path)["dos-win-mcp"] == entry and "\r" not in saved
    assert '\t\t\t"dos-win-mcp": {\n\t\t\t  "type": "local", // do not touch\n\t\t\t  /* mine */ "environment"' in saved
    assert saved.endswith('\t\t\t}\n\t\t}\n\t}\n}\n')


@pytest.mark.parametrize("damage", [
    lambda item: [item.pop("text"), item.pop("indent")],  # a record that never had them
    lambda item: item.update(text='{ "type": "local", "command": ["something", "else"] }'),  # not the entry
    lambda item: item.update(text='{ "type": "local" } , "more": {'),  # not one value
])
def test_characters_that_do_not_read_as_the_entry_are_not_written(profile: Profile, damage: Any) -> None:  # noqa: F811
    path = registered(profile)
    personalised(path)
    entry = servers(path)["dos-win-mcp"]
    ok(clients.suspend())
    saved = json.loads((profile.state / RECORD).read_text())
    assert saved["files"][0]["indent"] == "      " and saved["files"][0]["text"].startswith("{\r\n")
    damage(saved["files"][0])
    (profile.state / RECORD).write_text(json.dumps(saved))
    path.write_bytes(path.read_bytes().replace(b"provider/model", b"provider/other"))
    assert ok(clients.resume())["changed"]
    assert servers(path)["dos-win-mcp"] == entry  # the value, with every key, as before
    assert servers(path)["other"] == {"type": "remote", "url": "https://example.test/mcp"}
    assert b"do not touch" not in path.read_bytes() and b"// keep me" in path.read_bytes()


def test_a_file_deleted_meanwhile_is_made_again(profile: Profile) -> None:  # noqa: F811
    path = registered(profile, "opencode.json", None)
    ok(clients.suspend())
    path.unlink()
    assert ok(clients.resume())["changed"]
    assert servers(path) == {"dos-win-mcp": wanted()}


def test_connecting_meanwhile_puts_the_recorded_entry_back(profile: Profile) -> None:  # noqa: F811
    """Setup died, or could not resume, and its message sent the person to Connect."""
    path = registered(profile)
    before = personalised(path)
    ok(clients.suspend())
    result = ok(clients.connect("opencode-desktop"))
    assert result["restart_needed"] and "Registered" in result["message"]
    assert path.read_bytes() == before  # their keys and comments, not a plain entry
    assert not (profile.state / RECORD).exists()
    assert not ok(clients.resume())["changed"] and path.read_bytes() == before
    assert not ok(clients.connect("opencode-desktop"))["restart_needed"]


def test_connecting_meanwhile_brings_an_older_recorded_entry_up_to_date(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    old = ('{\n  "mcp": {\n    "servers": {\n      "dos-win-mcp": {\n        "type": "local",\n'
           '        "command": ["C:\\\\old\\\\Scripts\\\\dos-win-mcp.exe", "attach"], // 0.2.0\n'
           '        "codemode": false, // tools offered directly\n'
           '        "environment": { "DISPLAY_SCALE": "1" },\n'
           '        "disabled": true\n      }\n    }\n  }\n}\n')
    path = config(profile, content=old.encode())
    ok(clients.suspend())
    path.write_text('{\n  "theme": "dark"\n}\n')  # and the file was edited while the entry was out

    assert ok(clients.connect("opencode-desktop"))["restart_needed"]
    assert servers(path)["dos-win-mcp"] == {**wanted(), "codemode": False, "environment": {"DISPLAY_SCALE": "1"}}
    saved = path.read_text()
    assert "// 0.2.0" in saved and "// tools offered directly" in saved and '"theme": "dark"' in saved
    assert not (profile.state / RECORD).exists() and row()["registered"]


def test_connect_stops_when_a_current_file_cannot_take_its_entry_back(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = personalised(path)
    ok(clients.suspend())
    without = path.read_bytes()
    path.write_bytes(b"{ not json")
    result = clients.connect("opencode-desktop")
    assert not result["ok"] and result["error"] == "unreadable_config"
    assert path.read_bytes() == b"{ not json" and (profile.state / RECORD).exists()  # still owed
    path.write_bytes(without)
    ok(clients.connect("opencode-desktop"))
    assert path.read_bytes() == before and not (profile.state / RECORD).exists()


def test_connect_is_not_held_up_by_a_record_for_a_folder_opencode_has_left(
    profile: Profile, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    profile.opencode = ["2.4.2"]
    monkeypatch.setenv("XDG_CONFIG_HOME", str(profile.root / "xdg"))
    ok(clients.connect("opencode-desktop"))
    elsewhere = profile.root / "xdg" / "opencode" / "opencode.json"
    ok(clients.suspend())
    monkeypatch.delenv("XDG_CONFIG_HOME")
    elsewhere.write_bytes(b"{ not json")  # nothing can go back into this one

    ok(clients.connect("opencode-desktop"))
    assert servers(config(profile))["dos-win-mcp"] == wanted()
    assert elsewhere.read_bytes() == b"{ not json" and not (profile.state / RECORD).exists()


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
    before = path.read_bytes()
    ok(clients.suspend())
    record = (profile.state / RECORD).read_text(encoding="utf-8")
    assert "sk-not-ours-to-copy" not in record and "apiKey" not in record
    saved = json.loads(record)
    assert saved["version"] == 1 and [item["path"] for item in saved["files"]] == [str(path)]
    item = saved["files"][0]
    assert item["entry"] == wanted() and json.loads(item["text"]) == wanted()
    assert [cut["inserted"] for cut in item["cuts"]] == [""] and '"dos-win-mcp"' in item["cuts"][0]["removed"]
    # Exactly as many characters as left the file.
    assert len(item["cuts"][0]["removed"]) == len(before) - len(path.read_bytes())


def test_a_comment_beside_the_entry_stays_in_the_file_and_out_of_the_record(profile: Profile) -> None:  # noqa: F811
    """Ours is the last server, after one whose line ends in a comment: the comma before the comment is ours too."""
    theirs = (b'{\n  "mcp": {\n    "servers": {\n'
              b'      "gh": { "type": "remote", "url": "https://example.test/mcp" } // token: sk-in-a-comment\n'
              b"    }\n  }\n}\n")
    path = registered(profile, "opencode.json", theirs)
    before = path.read_bytes()
    assert b'}, // token: sk-in-a-comment\n      "dos-win-mcp": {' in before
    ok(clients.suspend())
    assert path.read_bytes() == theirs
    record = (profile.state / RECORD).read_text(encoding="utf-8")
    assert "sk-in-a-comment" not in record and "token" not in record and "example.test" not in record
    cuts = json.loads(record)["files"][0]["cuts"]
    assert cuts[0]["removed"] == "," and len(cuts) == 2 and all(cut["inserted"] == "" for cut in cuts)
    assert sum(len(cut["removed"]) for cut in cuts) == len(before) - len(theirs)
    ok(clients.resume())
    assert path.read_bytes() == before


def _record(**changed: Any) -> bytes:
    item = {"path": "/x/opencode.json", "cuts": [{"at": 1, "removed": "x", "inserted": ""}], "whole": "a",
            "without": "b", "entry": {}, "text": "{}", "indent": ""}
    return json.dumps({"version": 1, "files": [{**item, **changed}]}).encode()


@pytest.mark.parametrize("content", [
    b"not json", b'{"version": 2, "files": []}', b'{"version": 1, "files": [{"path": "x"}]}',
    _record(path="relative/opencode.json"), _record(cuts=[{"at": -1, "removed": "x", "inserted": ""}]),
    _record(cuts=[{"at": True, "removed": "x", "inserted": ""}]), _record(cuts=[{"at": 1, "removed": 5, "inserted": ""}]),
    _record(cuts={"at": 1}), _record(entry=[]), _record(text=5), _record(indent=None), _record(whole=None),
])
def test_a_record_that_cannot_be_read_is_reported_not_guessed(profile: Profile, content: bytes) -> None:  # noqa: F811
    path = registered(profile)
    before = path.read_bytes()
    profile.state.mkdir(exist_ok=True)
    (profile.state / RECORD).write_bytes(content)
    for step in (clients.suspend, clients.resume):
        result = step()
        assert not result["ok"] and not result["changed"] and RECORD in result["message"]
        assert "Connect OpenCode again" in result["message"] and "delete" not in result["message"]
    assert path.read_bytes() == before and (profile.state / RECORD).read_bytes() == content
    path.write_bytes(JSONC)  # as setup would have left it
    ok(clients.connect("opencode-desktop"))  # what the message says to do: a new entry, and the record goes
    assert not (profile.state / RECORD).exists() and servers(path)["dos-win-mcp"] == wanted()


@pytest.mark.parametrize("text", [
    *LAYOUTS,
    '{\n  "mcp": {\n    "a": 1, // keep\n    "servers": {}\n  }\n}\n',  # the emptied "servers" goes from two places
    '{\n  "a": 1 /* keep */, // too\n  "mcp": {}\n}\n',
    '{"mcp": {"servers": {"x": {} /* c */ }}}',
])
def test_the_record_holds_no_character_that_stayed_in_any_layout(profile: Profile, text: str) -> None:  # noqa: F811
    path = registered(profile, "opencode.json", text.encode())
    before = path.read_bytes()
    ok(clients.suspend())
    cuts = json.loads((profile.state / RECORD).read_text())["files"][0]["cuts"]
    assert all(cut["inserted"] == "" for cut in cuts) and 1 <= len(cuts) <= 2
    assert sum(len(cut["removed"]) for cut in cuts) == len(before.decode()) - len(path.read_bytes().decode())
    ok(clients.resume())
    assert path.read_bytes() == before


def test_the_difference_is_exact_whatever_repeats_around_it() -> None:
    cases = [("aXa", "aa"), ("aaa", "aa"), ("abcabc", "abc"), ("x", ""), ("{\n}\n", "{}\n"), ("é[1]é", "éé"),
             ("a, // c\n  X\n}", "a // c\n}"), ("a,,b,,c", "a,b,c"), ("a, é ,X}", "a é }"),
             ("abXcd", "abYcd"), ("{1, 2}", "{3}")]  # the last two: not what an edit of ours does, but exact too
    for before, after in cases:
        record = suspension.Suspended.taken(Path("/x"), before.encode(), after.encode(), {})
        assert record.restored(after.encode()) == before.encode()
        assert record.restored(after.encode() + b" ") is None and record.restored(None) is None
        kept = sum(len(cut.removed) + len(cut.inserted) for cut in record.cuts)
        assert kept == len(before) - len(after) or any(cut.inserted for cut in record.cuts), (before, after)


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


# --- What else is in the state folder: setup runs both commands for everyone --------------

BROKEN_LEDGERS = [
    b"not json",
    b'[{"path": "C:\\\\Users\\\\x\\\\.codex\\\\config.toml", "owners": ["a-client-from-a-later-version"]}]',
]


def _held() -> Any:
    """The registration lock, held as another dos-win-mcp process would hold it."""
    return ledger.lock()


@pytest.mark.parametrize("codex", BROKEN_LEDGERS)
def test_without_opencode_neither_command_reads_a_ledger_or_takes_the_lock(profile: Profile, codex: bytes) -> None:  # noqa: F811
    """A computer that never had OpenCode: an upgrade must end as it did before these commands existed."""
    profile.state.mkdir()
    (profile.state / "client-registrations.json").write_bytes(codex)
    (profile.state / "opencode-registrations.json").write_bytes(b"not json either")
    with pytest.raises(clients.common.ClientError):
        ledger.Ledger()  # what Connect for Codex would say; not these commands' business
    with _held():
        with pytest.raises(clients.common.ClientError, match="in progress"), ledger.lock():
            pass
        assert ok(clients.resume()) == {"ok": True, "changed": False, "files": [], "issues": [],
                                        "message": "Nothing was waiting to be put back."}
        suspended = clients.suspend()
    # Suspend names the OpenCode ledger it could not read, in case a file it listed keeps the relay
    # open. That is a note for setup's files-in-use message, never an error of setup's.
    assert not suspended["ok"] and not suspended["changed"] and "opencode-registrations.json" in suspended["message"]
    assert "that file" not in suspended["message"] and "client-registrations.json" not in suspended["message"]
    (profile.state / "opencode-registrations.json").unlink()
    with _held():
        assert ok(clients.suspend())["message"] == "dos-win-mcp is not registered with OpenCode Desktop."
    assert (profile.state / "client-registrations.json").read_bytes() == codex
    assert not (profile.state / RECORD).exists()


def test_resume_with_nothing_on_record_does_not_make_the_state_folder(profile: Profile) -> None:  # noqa: F811
    assert ok(clients.suspend()) and ok(clients.resume())
    assert not profile.state.exists()


@pytest.mark.parametrize("codex", BROKEN_LEDGERS)
def test_a_codex_ledger_that_cannot_be_read_does_not_stop_opencode(profile: Profile, codex: bytes) -> None:  # noqa: F811
    profile.state.mkdir()
    (profile.state / "client-registrations.json").write_bytes(codex)
    path = registered(profile)  # Connect
    before = personalised(path)
    assert ok(clients.suspend())["files"] == [str(path)] and path.read_bytes() == JSONC
    assert ok(clients.resume())["files"] == [str(path)] and path.read_bytes() == before
    ok(clients.disconnect("opencode-desktop"))
    assert path.read_bytes() == JSONC and (profile.state / "client-registrations.json").read_bytes() == codex


def test_an_opencode_ledger_that_cannot_be_read_still_lets_the_entry_out(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = path.read_bytes()
    (profile.state / "opencode-registrations.json").write_bytes(b"not json")
    assert ok(clients.suspend())["files"] == [str(path)]  # the file OpenCode reads now is still looked at
    assert ok(clients.resume())["files"] == [str(path)] and path.read_bytes() == before
    assert (profile.state / "opencode-registrations.json").read_bytes() == b"not json"


def test_a_held_lock_is_reported_as_what_it_is(profile: Profile) -> None:  # noqa: F811
    path = registered(profile)
    before = path.read_bytes()
    with _held():
        result = clients.suspend()
    assert not result["ok"] and result["error"] == "busy" and not result["changed"]
    assert "that file" not in result["message"] and path.read_bytes() == before
    ok(clients.suspend())
    with _held():
        result = clients.resume()  # something is on record now, so this one has to wait its turn
    assert not result["ok"] and result["error"] == "busy" and (profile.state / RECORD).exists()
    assert ok(clients.resume())["changed"] and path.read_bytes() == before


def test_a_file_that_cannot_be_read_says_what_to_do_in_that_file(profile: Profile) -> None:  # noqa: F811
    profile.opencode = ["2.4.2"]
    broken = config(profile, "opencode.json", b"{ not json")
    result = clients.suspend()
    assert not result["ok"] and result["error"] == "unreadable_config" and not result["changed"]
    assert str(broken) in result["message"]
    assert result["message"].endswith("If that file has a dos-win-mcp server, remove it there.")
