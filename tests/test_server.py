import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest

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


class FakeRuntime:
    def execute(self, source, args, timeout_ms, run_id=None):
        self.call = (args, timeout_ms)
        return {"run_id": "run", "state": "completed", "elapsed_ms": 5, "data": [{"outcome": "done"}],
                "images": [], "unverified_effect": None}


def test_act_passes_steps_to_the_worker_and_allows_time_for_each_wait():
    runtime = FakeRuntime()
    steps = [{"action": "click", "mark": 3}, {"action": "key", "keys": ["Enter"], "until": "changed"}]
    result = asyncio.run(server.build_server(runtime).call_tool(
        "act", {"frame_id": "frame", "steps": steps, "until": "settled", "wait_ms": 2000}))

    assert not result.is_error
    arguments, timeout_ms = runtime.call
    assert arguments["steps"] == steps  # As plain objects, without the fields a step left out
    assert "action" not in arguments
    assert timeout_ms == 15000 + 2 * 2000


def test_attach_relays_every_call_over_one_session_until_a_call_fails():
    opened, calls = [], []

    class Session:
        async def call_tool(self, name, arguments):
            calls.append((opened.index(self), name))
            if arguments.get("window") == "gone":
                raise ConnectionError("The desktop service went away")
            return name

    @asynccontextmanager
    async def connect(port):
        opened.append(Session())
        yield opened[-1]

    async def main():
        relayed = server.build_server(None, 9876)
        async with relayed.settings.lifespan(relayed):
            for _ in range(3):
                await relayed.call_tool("observe", {})
            assert len(opened) == 1
            with pytest.raises(Exception):
                await relayed.call_tool("observe", {"window": "gone"})
            await relayed.call_tool("observe", {})  # Not sent twice. Later calls connect for themselves.
        assert calls == [(0, "observe")] * 4 + [(1, "observe")]

    with patch.object(server, "connect", connect):
        asyncio.run(main())
