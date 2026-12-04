from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from dos_win_mcp import server


def test_attach_reuses_a_listening_windows_service():
    with patch.object(server.sys, "platform", "win32"), patch.object(server.socket, "create_connection") as connect, patch.object(server.subprocess, "run") as launch:
        server._ensure_desktop_service(8765)

    connect.assert_called_once_with(("127.0.0.1", 8765), timeout=1)
    launch.assert_not_called()


def test_attach_launches_the_packaged_script_on_a_closed_windows_port():
    with patch.object(server.sys, "platform", "win32"), patch.object(server.socket, "create_connection", side_effect=ConnectionRefusedError), patch.object(server.subprocess, "run") as launch:
        server._ensure_desktop_service(9876)

    command = launch.call_args.args[0]
    assert Path(command[0]).name == "powershell.exe"
    assert command[3:5] == ["-ExecutionPolicy", "RemoteSigned"]
    assert command[5] == "-File"
    assert Path(command[6]).read_text().startswith("param(")
    assert command[7:] == ["-Python", sys.executable, "-Port", "9876"]
    assert launch.call_args.kwargs["stdin"] == subprocess.DEVNULL
    assert launch.call_args.kwargs["stdout"] is sys.stderr
    assert launch.call_args.kwargs["stderr"] == subprocess.STDOUT
