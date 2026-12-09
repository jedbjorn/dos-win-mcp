import importlib.util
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


def test_setup_reads_fields_the_suspend_and_resume_replies_have(tmp_path, monkeypatch):
    import json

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
