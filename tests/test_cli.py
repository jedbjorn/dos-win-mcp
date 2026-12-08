import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from dos_win_mcp import __version__, cli, control, server, service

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


# clients

@pytest.fixture
def fake_clients(monkeypatch):
    module = types.ModuleType("dos_win_mcp.clients")
    module.calls = []

    def list_clients(*, presence):
        seen = presence()
        module.calls.append(("list", seen))
        return {"ok": True, "clients": [{"id": "claude-desktop", "name": "Claude Desktop", "installed": True,
                                         "registered": True, "connected": "claude-ai" in seen}]}

    def connect(client_id, presence=None):
        module.calls.append(("connect", client_id, presence is not None))
        return {"ok": client_id != "bad", "client": {"id": client_id}, "message": "Done.", "restart_needed": True}

    def disconnect(client_id):  # Takes no presence: the wrapper must not pass one.
        module.calls.append(("disconnect", client_id))
        return {"ok": True, "client": {"id": client_id}, "message": "Removed."}

    def computer_use(client_id, action):
        module.calls.append(("computer_use", client_id, action))
        return {"ok": True, "state": "off", "needs_admin": False, "manual_steps": []}

    module.list_clients, module.connect, module.disconnect, module.computer_use = (
        list_clients, connect, disconnect, computer_use)
    monkeypatch.setitem(sys.modules, "dos_win_mcp.clients", module)
    return module


def test_clients_list_gets_presence_from_the_service(capsys, fake_clients, monkeypatch):
    monkeypatch.setattr(control, "presence", lambda port: {"claude-ai": 1.0})
    code, out = run(capsys, "clients", "list", "--json")
    assert code == 0 and one_json(out)["clients"][0]["connected"] is True
    assert fake_clients.calls == [("list", {"claude-ai": 1.0})]


def test_clients_presence_is_empty_when_the_service_is_not_running(capsys, fake_clients, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    code, out = run(capsys, "clients", "list", "--json", "--port", "1")
    assert code == 0 and fake_clients.calls == [("list", {})]


def test_clients_connect_disconnect_and_computer_use(capsys, fake_clients):
    assert one_json(run(capsys, "clients", "connect", "claude-desktop", "--json")[1])["restart_needed"] is True
    assert run(capsys, "clients", "disconnect", "codex-cli", "--json")[0] == 0
    assert one_json(run(capsys, "clients", "computer-use", "claude-desktop", "off", "--json")[1])["state"] == "off"
    assert fake_clients.calls == [("connect", "claude-desktop", True), ("disconnect", "codex-cli"),
                                  ("computer_use", "claude-desktop", "off")]


def test_a_client_failure_exits_1_with_an_error_code(capsys, fake_clients):
    code, out = run(capsys, "clients", "connect", "bad", "--json")
    result = one_json(out)
    assert code == 1 and result["ok"] is False and result["error"] == "client_failed" and result["message"] == "Done."


def test_clients_without_the_package(capsys, monkeypatch):
    monkeypatch.setitem(sys.modules, "dos_win_mcp.clients", None)  # makes the import fail
    code, out = run(capsys, "clients", "list", "--json")
    assert code == 1 and one_json(out)["error"] == "clients_unavailable"
