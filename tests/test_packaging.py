import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def test_setup_closes_the_tray_by_the_window_name_the_tray_uses():
    setup = (ROOT / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")
    paths = (ROOT / "tray" / "src" / "DosWinMcp.Tray.Core" / "Settings" / "TrayPaths.cs").read_text(encoding="utf-8")
    tray = re.search(r'WindowName = "([^"]+)"', paths).group(1)
    assert f"TrayWindowName = '{tray}';" in setup


def _build_script():
    pytest.importorskip("tomllib")
    spec = importlib.util.spec_from_file_location("dwm_build", ROOT / "packaging" / "windows" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_release_wheel_is_built_from_a_copy_with_the_licence(tmp_path):
    build = _build_script()
    assert "LICENSE" in build.project()["license-files"]
    source = build.copy_wheel_source(tmp_path / "source")
    assert (source / "pyproject.toml").is_file()
    assert (source / "src" / "dos_win_mcp" / "__init__.py").is_file()
    for name in build.project()["license-files"]:
        assert (source / name).read_bytes() == (ROOT / name).read_bytes()


def test_setup_only_reconnects_and_names_agents_the_registry_knows():
    from dos_win_mcp.clients import CLIENT_IDS

    setup = (ROOT / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")
    reconnected = set(re.findall(r"Reconnect\('([a-z-]+)'", setup))
    assert reconnected == set(CLIENT_IDS) - {"other"}
    for client in re.findall(r"clients (?:connect|disconnect) ([a-z]+-[a-z-]+)", setup):
        assert client in CLIENT_IDS


def _setup() -> str:
    return (ROOT / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")


def _routine(setup: str, name: str) -> str:
    """One Pascal routine of setup.iss, from its heading to the "end;" in the first column."""
    found = re.search(rf"^(?:function|procedure) {name}\b.*?^end;$", setup, re.DOTALL | re.MULTILINE)
    assert found, name
    return found.group()


def test_setup_runs_only_clients_commands_the_command_line_has():
    import argparse

    from dos_win_mcp.clients import cli

    commands = next(a for a in cli._parser()._actions if isinstance(a, argparse._SubParsersAction)).choices
    used = set(re.findall(r"RunCli\('clients ([a-z-]+)", _setup()))
    assert {"suspend", "resume", "uninstall", "connect"} <= used <= set(commands)


def test_setup_takes_opencode_out_before_it_looks_for_files_in_use_and_puts_it_back():
    setup = _setup()
    assert "RunCli('clients suspend'" in _routine(setup, "SuspendOpenCode")
    assert "RunCli('clients resume'" in _routine(setup, "ResumeOpenCode")
    for name in ("PrepareToInstall", "InitializeUninstall"):
        body = _routine(setup, name)
        # Out first, then the wait for the relay, and back again on the way out of a refusal.
        assert 0 < body.index("SuspendOpenCode;") < body.index("FilesStillInUse") < body.index("ResumeOpenCode"), name
    # The wait is longer once the entry is out, and it is a bounded poll.
    wait = _routine(setup, "FilesStillInUse")
    assert "if OpenCodeOut then Limit := 120 else Limit := 40;" in wait and "for Tries := 1 to Limit do" in wait
    # After the files are in place and the service is up; and when setup or uninstall stops short.
    installed = _routine(setup, "CurStepChanged")
    assert installed.index("ServiceSteps;") < installed.index("ResumeOpenCode")
    assert "if OpenCodeOut then ResumeOpenCode;" in _routine(setup, "DeinitializeSetup")
    assert "if OpenCodeOut and not Removing then ResumeOpenCode;" in _routine(setup, "DeinitializeUninstall")
    removal = _routine(setup, "CurUninstallStepChanged")
    assert removal.index("Removing := True;") < removal.index("RunCli('clients uninstall'")
    # The other agents are still asked to quit, and nothing tells a person to run a command first.
    assert "Quit Claude, ChatGPT and any other agent" in _routine(setup, "FilesInUse")
    assert "clients disconnect" not in setup


def test_setup_names_opencode_only_for_an_entry_that_was_taken_out():
    """Setup asks "clients resume" after every install. Its failure is OpenCode's only if something was out."""
    setup = _setup()
    resume = _routine(setup, "ResumeOpenCode")
    blame = "Setup took dos-win-mcp out of OpenCode''s settings and could not put it back."
    # The sentence is in one place, and a run with no reply from the CLI reaches it only when this run took an entry out.
    assert setup.count(blame) == 1 and blame in resume
    quiet = resume.index("if (JsonField(Reply, 'changed') = '') and not OpenCodeOut then begin")
    assert quiet < resume.index("Result := '';", quiet) < resume.index("Exit;", quiet) < resume.index(blame)
    # Every caller reports only what ResumeOpenCode returned.
    assert "if LeftOut <> '' then AddError(LeftOut + ConnectOpenCodeAgain(IsQuietMode))" in _routine(setup, "CurStepChanged")
    refusal = _routine(setup, "PrepareToInstall")
    assert "if LeftOut = '' then Result := Result + #13#10 + 'Setup has not changed anything.'" in refusal
    assert "if Reason <> '' then SuppressibleMsgBox(Reason + ConnectOpenCodeAgain(" in _routine(setup, "InitializeUninstall")
    # Suspending never adds an error, and what it could not do is told in the CLI's words: no "that file" of setup's own.
    suspend = _routine(setup, "SuspendOpenCode")
    assert "AddError" not in suspend and "from that file" not in suspend.split("if OpenCodeNote <> '' then Exit;")[0]
    assert "'take it out of OpenCode''s settings. ' + JsonField(Reply, 'message');" in suspend


def test_resume_fails_only_with_something_on_record(tmp_path, monkeypatch):
    """What the sentence in setup rests on: with no record, no state of the folder makes the command fail."""
    from dos_win_mcp import clients
    from dos_win_mcp.clients import ledger

    for key in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))
    for key in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR"):
        monkeypatch.delenv(key, raising=False)
    state = tmp_path / "dos-win-mcp"
    state.mkdir()
    for name in ("client-registrations.json", "opencode-registrations.json", "install.json"):
        (state / name).write_bytes(b"\xff not json")
    with ledger.lock():
        assert clients.resume() == {"ok": True, "changed": False, "files": [], "issues": [],
                                    "message": "Nothing was waiting to be put back."}
    (state / "suspended-registrations.json").write_bytes(b"not json")
    reply = clients.resume()
    assert not reply["ok"] and reply["changed"] is False and "suspended-registrations.json" in reply["message"]


def test_a_missing_opencode_desktop_is_not_a_failed_migration_and_is_tried_once(tmp_path, monkeypatch):
    setup = _setup()
    reconnect = _routine(setup, "Reconnect")
    missing = reconnect.index("else if (Id = 'opencode-desktop') and (JsonField(Reply, 'error') = 'not_installed') then")
    # Between that test and the next branch there is a log line and no error.
    branch = reconnect[missing:reconnect.index("else if IsQuietMode then")]
    assert "Log(" in branch and "AddError" not in branch
    assert reconnect.index("if Msg = '' then") < missing
    # What the branch reads: the reply to Connect where Windows lists no OpenCode Desktop.
    from dos_win_mcp import clients
    from dos_win_mcp.clients import locations

    for key in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setattr(locations, "opencode_desktop_versions", list)
    reply = json.dumps(clients.connect("opencode-desktop"))
    assert reply.startswith('{"ok": false, "error": "not_installed", ')  # JsonField reads the first "error"
    assert not list(tmp_path.rglob("opencode*"))
    # One attempt in a run: ReconnectAgents and ssPostInstall both come here.
    once = _routine(setup, "ReconnectOpenCode")
    assert once.index("if OpenCodeTried then Exit;") < once.index("if File = '' then Exit;") \
        < once.index("OpenCodeTried := True;") < once.index("Reconnect('opencode-desktop', File);")
    assert setup.count("Reconnect('opencode-desktop'") == 1 and setup.count("OpenCodeTried := ") == 1
    assert "ReconnectOpenCode;" in _routine(setup, "ReconnectAgents")
    assert "else if AgentsReconnected then ReconnectOpenCode;" in _routine(setup, "CurStepChanged")


def test_setup_says_how_to_connect_again_for_the_mode_that_is_installed():
    setup = _setup()
    again = _routine(setup, "ConnectOpenCodeAgain")
    assert "function ConnectOpenCodeAgain(Quiet: Boolean): String;" in again and "IsQuietMode" not in again
    assert "if Quiet then Result := ' Run \"dos-win-mcp clients connect opencode-desktop\".'" in again
    assert "else Result := ' Open dos-win-mcp, Agents, and choose Connect for OpenCode.'" in again
    # The uninstaller has no mode page, so IsQuietMode is always false there: it reads what setup recorded.
    assert "Result := (ModePage <> nil) and" in _routine(setup, "IsQuietMode")
    recorded = _routine(setup, "UninstallingQuiet")
    assert "RegQueryStringValue(HKCU, UninstallKey, 'Inno Setup CodeFile: Mode', Mode) and (Mode = 'quiet')" in recorded
    assert "SetPreviousData(PreviousDataKey, 'Mode', ModeName);" in _routine(setup, "RegisterPreviousData")
    assert "ConnectOpenCodeAgain(UninstallingQuiet)" in _routine(setup, "InitializeUninstall")
    # A refusal leaves the install that was there, in the mode it had; after the files are in, this run's mode.
    assert "ConnectOpenCodeAgain(PreviousMode = 'quiet')" in _routine(setup, "PrepareToInstall")
    assert "PreviousMode := GetPreviousData('Mode', '');" in _routine(setup, "InitializeSetup")
    assert "ConnectOpenCodeAgain(IsQuietMode)" in _routine(setup, "CurStepChanged")
    assert len(re.findall(r"ConnectOpenCodeAgain\(", setup)) == 4


@pytest.mark.parametrize("command", [
    '["C:\\\\Users\\\\me\\\\AppData\\\\Local\\\\Programs\\\\dos-win-mcp\\\\python\\\\pythonw.exe", "-m", "dos_win_mcp", "attach"]',
    '["D:\\\\tools\\\\dwm\\\\python\\\\pythonw.exe", "-I", "-B", "-m", "dos_win_mcp", "attach"]',  # /DIR elsewhere
    '["D:/tools/dwm/bin/DOS-WIN-MCP.cmd", "attach"]',
    '["dos-win-mcp", "attach"]',  # from PATH
])
def test_the_hint_for_a_hand_added_opencode_entry_sees_every_form(command):
    """NamesUs, as setup.iss writes it: what it looks for, tried on entries a person might have added by hand."""
    setup = _setup()
    names = _routine(setup, "NamesUs")
    looked_for = re.findall(r"Pos\('([^']+)', S\) > 0", names)
    assert looked_for == ["dos-win-mcp", "dos_win_mcp"] and "S := Lowercase(String(Text));" in names
    text = '{ "mcp": { "servers": { "win": { "type": "local", "command": ' + command + " } } } }"
    assert any(word in text.lower() for word in looked_for)
    assert not any(word in '{ "mcp": { "servers": { "gh": { "type": "remote" } } } }' for word in looked_for)
    # Asked for any form ('') where the note is made, and for the 0.2.0 venv where entries are moved.
    suspend = _routine(setup, "SuspendOpenCode")
    assert "Named := OpenCodeFileNaming('');" in suspend and "OpenCodeFileNaming(AppDir" not in setup
    assert "File := OpenCodeFileNaming(OldVenv);" in _routine(setup, "ReconnectOpenCode")
    naming = _routine(setup, "OpenCodeFileNaming")
    assert naming.count("NamesUs(Result, Dir)") == 2 and "opencode.jsonc" in naming
    # The note is only ever an addition to the files-in-use message, and says what the CLI can and cannot do.
    assert "if OpenCodeNote <> '' then Result := Result + ' ' + OpenCodeNote;" in _routine(setup, "FilesInUse")
    assert "too old to take it out itself" in suspend and "If a server in that file starts this install" in suspend


def test_setup_reads_fields_the_suspend_and_resume_replies_have(tmp_path, monkeypatch):
    from dos_win_mcp import clients

    for key in ("LOCALAPPDATA", "HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))
    for key in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR"):
        monkeypatch.delenv(key, raising=False)
    setup = _setup()
    read = set(re.findall(r"JsonField\(Reply, '([a-z_]+)'\)", _routine(setup, "SuspendOpenCode")
                          + _routine(setup, "ResumeOpenCode")))
    assert read == {"changed", "message"}
    for reply in (clients.suspend(), clients.resume()):
        assert read <= set(reply)
        # JsonField finds a key by its first quoted occurrence and reads a bare word up to the comma.
        assert '"changed": false,' in json.dumps(reply) and json.dumps(reply).count('"changed"') == 1
