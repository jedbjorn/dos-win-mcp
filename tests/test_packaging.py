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


def test_uninstall_removes_the_tray_updates_folder_and_setup_never_closes_the_updater():
    setup = (ROOT / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")
    paths = (ROOT / "tray" / "src" / "DosWinMcp.Tray.Core" / "Settings" / "TrayPaths.cs").read_text(encoding="utf-8")
    updates = re.search(r'UpdatesDir => Path\.Combine\(StateDir, "([^"]+)"\)', paths).group(1)
    uninstall = setup.split("[UninstallDelete]", 1)[1].split("\n[", 1)[0]
    assert f'Type: filesandordirs; Name: "{{localappdata}}\\dos-win-mcp\\{updates}"' in uninstall
    # Setup closes the tray by its exe name; the updater copy runs under another one.
    tray = re.search(r'ExeName = "([^"]+)"', paths).group(1)
    updater = re.search(r'UpdaterExeName = "([^"]+)"', paths).group(1)
    assert tray != updater
    assert tray in setup and updater not in setup


def _build_script():
    pytest.importorskip("tomllib")
    spec = importlib.util.spec_from_file_location("dwm_build", ROOT / "packaging" / "windows" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_release_candidate_tag_stamps_its_suffix_into_the_tray_version():
    build = _build_script()
    assert build.tray_version_args("0.5.0", None) == ["-p:Version=0.5.0"]
    assert build.tray_version_args("0.5.0", "v0.5.0") == ["-p:Version=0.5.0"]
    assert build.tray_version_args("0.5.0", "v0.5.0-rc.2") == ["-p:Version=0.5.0", "-p:InformationalVersion=0.5.0-rc.2"]
    assert build.tray_version_args("0.5.0", "v0.4.0-rc.2") == ["-p:Version=0.5.0"]
    assert build.tray_version_args("0.5.0", "v0.5.0-rc.2; x") == ["-p:Version=0.5.0"]
    assert build.tray_version_args("0.0.0-dev", "v0.0.0-dev-rc.1") == []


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
    assert "if OpenCodeOut then Limit := 30000 else Limit := 10000;" in wait
    # After the files are in place and the service is up; and when setup or uninstall stops short.
    installed = _routine(setup, "CurStepChanged")
    assert installed.index("ServiceSteps;") < installed.index("ResumeOpenCode")
    assert "if OpenCodeOut then ResumeOpenCode;" in _routine(setup, "DeinitializeSetup")
    stopped = _routine(setup, "DeinitializeUninstall")
    assert stopped.index("if Removing then Exit;") < stopped.index("if OpenCodeOut then ResumeOpenCode;")
    removal = _routine(setup, "CurUninstallStepChanged")
    assert removal.index("Removing := True;") < removal.index("RunCli('clients uninstall'")
    # The other agents are still asked to quit, and nothing tells a person to run a command first.
    assert "Quit Claude, ChatGPT and any other agent" in _routine(setup, "FilesInUse")
    assert "OpenCode" not in _routine(setup, "FilesInUse")  # what is said about OpenCode depends on who holds the files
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
    assert "AddError" not in suspend and "from that file" not in suspend.split("if OpenCodeOut or (OpenCodeNote <> '') then Exit;")[0]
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
    advice = _routine(setup, "OpenCodeAdvice")
    assert "if OpenCodeNote <> '' then\n    Result := ' ' + OpenCodeNote" in advice
    assert "if Python then Result := Result + OpenCodeAdvice;" in _routine(setup, "FilesStillInUse")
    assert "too old to take it out itself" in suspend and "If a server in that file starts this install" in suspend


def test_setup_says_opencode_has_not_closed_it_only_when_windows_shows_that():
    """With Claude connected too, OpenCode's relay is gone in a second and Claude's remains: not OpenCode's doing."""
    setup = _setup()
    fact = "Setup took dos-win-mcp out of OpenCode''s settings, but OpenCode has not closed it."
    kill = "End OpenCode''s processes in Task Manager (OpenCode and opencode-cli), then retry."
    advice = _routine(setup, "OpenCodeAdvice")
    # The sentence is in one routine, and suspending no longer decides it.
    assert setup.count(fact) == 1 and fact in advice and fact not in _routine(setup, "SuspendOpenCode")
    assert "Task Manager" not in setup.replace(advice, "")
    # Known to be someone else's: nothing about OpenCode at all, before any sentence is chosen.
    assert advice.index("By := StartedByOpenCode;") < advice.index("if By = 0 then Exit;") < advice.index("OpenCodeNote")
    # The fact needs By = 1; the same advice without that knowledge is an "if".
    known = advice.index("else if OpenCodeOut and (By = 1) then")
    unknown = advice.index("else if OpenCodeOut then", known)
    assert known < advice.index(fact) < unknown < advice.index("If OpenCode is what still has it open")
    assert advice.count(kill) == 2 and advice.count("end OpenCode''s processes in Task Manager") == 1
    assert advice.index("else if By = 1 then", unknown) < advice.index("OpenCode has dos-win-mcp open")

    held = _routine(setup, "StartedByOpenCode")
    # Asked of this install's own Python processes, by what started them, a few levels up.
    assert 'WHERE Name = "pythonw.exe" OR Name = "python.exe"' in held and "ParentProcessId" in held
    assert "(CompareText(Exe, AppDir + '\\python\\pythonw.exe') = 0) or (CompareText(Exe, PythonExe) = 0)" in held
    assert "for Depth := 1 to 6 do begin" in held and "if Pos('opencode', Lowercase(Name)) = 1 then begin" in held
    # 1 only from that match, 0 only when every process had a parent to ask, else -1; an error is -1 too.
    assert held.index("Result := -1;") < held.index("try")
    assert held.count("Result := 1;") == 1 and held.count("Result := 0;") == 1
    assert "if (Seen > 0) and (Known = Seen) then Result := 0;" in held
    assert "Result :=" not in held[held.index("except"):]
    # The names it matches are the ones the message tells people to end.
    for name in ("OpenCode.exe", "opencode-cli.exe"):
        assert name.lower().startswith("opencode") and name.removesuffix(".exe") in kill
    assert not "claude.exe".startswith("opencode")
    # It is asked once, for the message, not on every look at the files.
    assert "StartedByOpenCode" not in _routine(setup, "FilesInUse")
    wait = _routine(setup, "FilesStillInUse")
    assert wait.index("until False;") < wait.index("OpenCodeAdvice")


def test_the_waits_are_bounded_by_the_clock_not_by_a_count_of_sleeps():
    setup = _setup()
    wait = _routine(setup, "FilesStillInUse")
    assert "Start := TickCount;" in wait
    look = wait.index("Result := FilesInUse(Python);")
    # Look, leave when free, leave when the time is up, and never sleep past the limit.
    assert look < wait.index("if Result = '' then Exit;") < wait.index("Waited := ElapsedMs(Start);") \
        < wait.index("if Waited >= Limit then Break;") \
        < wait.index("if Limit - Waited < 250 then Sleep(Limit - Waited) else Sleep(250);") < wait.index("until False;")
    assert "external 'GetTickCount@kernel32.dll stdcall';" in setup
    elapsed = _routine(setup, "ElapsedMs")
    assert "Result := TickCount;" in elapsed and "if Result >= Start then Result := Result - Start;" in elapsed
    tray = _routine(setup, "CloseTray")
    assert "until ElapsedMs(Start) >= 5000;" in tray and "for Tries" not in setup
    # The documented bounds are the ones in the code.
    install = (ROOT / "docs" / "install.md").read_text(encoding="utf-8")
    assert "waits up to 30 seconds for OpenCode to close it" in install


def test_no_at_the_uninstall_prompt_leaves_the_service_and_the_tray_as_they_were():
    setup = _setup()
    begin = _routine(setup, "InitializeUninstall")
    # What InitializeUninstall stops, it notes.
    assert "CloseTray(TrayWasRunning);" in begin and "ServiceWasRunning := JsonField(Reply, 'state') = 'running';" in begin
    end = _routine(setup, "DeinitializeUninstall")
    guard = end.index("if Removing then Exit;")
    start = end.index("if ServiceWasRunning then begin")
    assert guard < start < end.index("RunCli(ServiceArgs('start'), Reply)") < end.index("if OpenCodeOut then ResumeOpenCode;") \
        < end.index("if TrayWasRunning then RestartTray;")
    # Its own cancel path has already put both back, and says so to this routine, which runs after it.
    cancel = begin[begin.index("{ Cancelled: leave things as they were."):]
    assert cancel.index("if ServiceWasRunning then RunCli(ServiceArgs('start'), Reply);") < cancel.index("ServiceWasRunning := False;")
    assert cancel.index("if TrayWasRunning then RestartTray;") < cancel.index("TrayWasRunning := False;")
    # Removal sets the guard before anything is taken away.
    removal = _routine(setup, "CurUninstallStepChanged")
    assert removal.index("Removing := True;") < removal.index("RunCli(")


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
