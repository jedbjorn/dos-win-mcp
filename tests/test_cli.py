import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from dos_win_mcp import __version__, cli, server, service

SRC = str(Path(__file__).parents[1] / "src")


def run(capsys, *argv):
    with pytest.raises(SystemExit) as exit_:
        cli.main(list(argv))
    out = capsys.readouterr().out
    return exit_.value.code, out


def one_json(out):
    lines = out.splitlines()
    assert len(lines) == 1, out
    return json.loads(lines[0])


class FakeService:
    calls = []

    sid, user = "S-1-5-21-1-2-3-1001", "PC\\Public"

    def __init__(self, port):
        self.port = port

    @classmethod
    def for_windows(cls, port):
        return cls(port)

    def status(self):
        FakeService.calls.append(("status", self.port))
        return {"ok": True, "state": "running", "port": self.port, "pid": 7, "version": "0.3.0", "autostart": True,
                "elevated": False, "task": "dos-win-mcp-S-1-8765", "log": "C:\\log", "install_mode": None}

    def start(self, timeout):
        FakeService.calls.append(("start", timeout))
        return self.status()

    def stop(self):
        raise service.ServiceError("still_running", "It is still running.")

    def restart(self, timeout):
        return self.start(timeout)

    def remove(self):
        FakeService.calls.append(("remove", self.port))
        return {"ok": True, "removed": True, "task": "t"}

    def autostart(self, setting):
        FakeService.calls.append(("autostart", setting))
        return {"ok": True, "autostart": setting == "on", "task": "t", "changed": True}


@pytest.fixture
def fake_service(monkeypatch):
    FakeService.calls = []
    monkeypatch.setattr(service, "Service", FakeService)
    return FakeService


def test_service_status_prints_one_json_object(capsys, fake_service):
    code, out = run(capsys, "service", "status", "--json", "--port", "9000")
    assert code == 0 and one_json(out)["port"] == 9000 and one_json(out)["state"] == "running"


def test_service_failures_print_the_error_shape_and_exit_1(capsys, fake_service):
    code, out = run(capsys, "service", "stop", "--json")
    assert code == 1
    assert one_json(out) == {"ok": False, "error": "still_running", "message": "It is still running."}


def test_service_start_and_autostart_reach_the_service(capsys, fake_service):
    assert run(capsys, "service", "start", "--json", "--timeout", "5")[0] == 0
    assert run(capsys, "service", "autostart", "off", "--json")[0] == 0
    assert fake_service.calls[0] == ("start", 5.0) and ("autostart", "off") in fake_service.calls


def test_service_commands_off_windows_report_not_windows(capsys):
    if sys.platform == "win32":
        pytest.skip("Windows")
    code, out = run(capsys, "service", "status", "--json")
    assert code == 1 and one_json(out)["error"] == "not_windows"


def test_usage_errors_with_json_are_json(capsys):
    code, out = run(capsys, "service", "autostart", "maybe", "--json")
    assert code == 1 and one_json(out)["error"] == "usage"
    code, out = run(capsys, "service", "status", "--json", "--port", "70000")
    assert code == 1 and one_json(out)["error"] == "usage"


def test_unforeseen_faults_still_print_one_json_object(capsys, monkeypatch):
    class Broken(FakeService):
        def status(self):
            raise OSError("boom")

    monkeypatch.setattr(service, "Service", Broken)
    code, out = run(capsys, "service", "status", "--json")
    assert code == 1 and one_json(out) == {"ok": False, "error": "internal", "message": "OSError: boom"}


@pytest.mark.parametrize("argv", [["connect", "--json"], ["computer-use", "claude-desktop", "maybe", "--json"],
                                  ["nothing", "--json"]])
def test_clients_usage_errors_print_the_error_object(capsys, argv):
    from dos_win_mcp.clients import cli as clients_cli

    with pytest.raises(SystemExit) as exit_:
        clients_cli.main(argv)
    assert exit_.value.code == 1
    reply = one_json(capsys.readouterr().out)
    assert reply["ok"] is False and reply["error"] == "usage" and reply["message"]


@pytest.mark.parametrize("as_json", [True, False])
def test_names_outside_the_code_page_neither_crash_nor_garble_the_output(monkeypatch, as_json):
    """With -I, a pipe gets the ANSI code page (cp1252 here), which has é but not Ł."""
    import io

    log = "C:\\Users\\José Łukasz\\AppData\\Local\\dos-win-mcp\\desktop-8765.log"

    class Named(FakeService):
        def status(self):
            return {**super().status(), "log": log}

    monkeypatch.setattr(service, "Service", Named)
    raw = io.BytesIO()
    pipe = io.TextIOWrapper(raw, encoding="cp1252", errors="strict", newline="\n")
    monkeypatch.setattr(sys, "stdout", pipe)
    with pytest.raises(SystemExit) as exit_:
        cli.main(["service", "status"] + (["--json"] if as_json else []))
    pipe.flush()
    assert exit_.value.code == 0
    text = raw.getvalue().decode("cp1252")
    if as_json:
        assert text.isascii() and one_json(text)["log"] == log
    else:
        assert "Jos\xe9" in text and "\\u0141ukasz" in text


def test_an_elevated_step_for_another_account_changes_nothing(capsys, fake_service):
    code, out = run(capsys, "service", "restart", "--json", "--expect-sid", "S-1-5-21-9-9-9-500")
    assert code == 1 and one_json(out)["error"] == "wrong_user" and fake_service.calls == []
    assert run(capsys, "service", "restart", "--json", "--expect-sid", "s-1-5-21-1-2-3-1001")[0] == 0


def test_service_remove_reaches_the_service(capsys, fake_service):
    code, out = run(capsys, "service", "remove", "--port", "18765", "--json")
    assert code == 0 and one_json(out)["removed"] is True and fake_service.calls == [("remove", 18765)]


def test_human_output_without_json(capsys, fake_service):
    code, out = run(capsys, "service", "status")
    assert code == 0 and "state: running" in out


@pytest.mark.parametrize("mode", ["attach", "serve"])
def test_attach_and_serve_take_the_port_either_side(monkeypatch, mode):
    seen = []
    monkeypatch.setattr(server, mode, lambda port: seen.append(port))
    cli.main([mode, "--port", "9000"])
    cli.main(["--port", "9001", mode])
    cli.main([mode])
    assert seen == [9000, 9001, 8765]


def test_default_port_and_the_0_2_0_bootstrap_entry(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "serve", seen.append)
    monkeypatch.setattr(sys, "argv", ["x", "serve", "--port", "8766"])
    server.main()  # What the 0.2.0 task bootstrap calls.
    cli.main(["serve"])
    assert seen == [8766, 8765]


def test_python_dash_m_runs_the_command():
    result = subprocess.run([sys.executable, "-m", "dos_win_mcp", "--version"], capture_output=True, text=True,
                            env={"PYTHONPATH": SRC, "PATH": ""}, check=True)
    assert result.stdout.strip() == f"dos-win-mcp {__version__}"


# clients: handed to the clients package's own command line

@pytest.fixture
def clients_cli(monkeypatch):
    package = types.ModuleType("dos_win_mcp.clients")
    package.__path__ = []
    module = types.ModuleType("dos_win_mcp.clients.cli")
    module.calls = []

    def main(argv):
        module.calls.append(list(argv))
        print(json.dumps({"ok": argv[0] != "fail"}))
        return 0 if argv[0] != "fail" else 1

    module.main = main
    monkeypatch.setitem(sys.modules, "dos_win_mcp.clients", package)
    monkeypatch.setitem(sys.modules, "dos_win_mcp.clients.cli", module)
    return module


@pytest.mark.parametrize("argv, passed", [
    (["clients", "list", "--json"], ["list", "--json"]),
    (["clients", "connect", "claude-desktop", "--json", "--port", "9000"],
     ["connect", "claude-desktop", "--json", "--port", "9000"]),
    (["clients", "computer-use", "chatgpt-desktop", "off", "--json"], ["computer-use", "chatgpt-desktop", "off", "--json"]),
    (["clients", "uninstall", "--json"], ["uninstall", "--json"]),
    (["clients", "--help"], ["--help"]),
    (["--port", "9001", "clients", "list"], ["list", "--port", "9001"]),
])
def test_clients_arguments_pass_through_unchanged(capsys, clients_cli, argv, passed):
    code, out = run(capsys, *argv)
    assert code == 0 and clients_cli.calls == [passed] and one_json(out) == {"ok": True}


def test_clients_exit_code_is_the_packages(capsys, clients_cli):
    assert run(capsys, "clients", "fail", "--json")[0] == 1


def test_clients_without_the_package(capsys, monkeypatch):
    # Makes the import fail, even when an earlier test has imported the package.
    monkeypatch.setitem(sys.modules, "dos_win_mcp.clients", None)
    monkeypatch.setitem(sys.modules, "dos_win_mcp.clients.cli", None)
    code, out = run(capsys, "clients", "list", "--json")
    assert code == 1 and one_json(out)["error"] == "clients_unavailable"


