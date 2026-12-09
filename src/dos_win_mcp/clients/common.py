# Adapted from a sister project by the same owner (errors, default_home and bridge_entry).
"""Names, the registered entry, and the errors shared by the client registry."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib as _tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    _tomllib = None

SERVER_NAME = "dos-win-mcp"
MODULE = "dos_win_mcp"
ATTACH_ARGS = ["-I", "-B", "-m", MODULE, "attach"]

# Error codes carried in failed results; the CLI prints them as "error".
NOT_INSTALLED = "not_installed"
UNREADABLE = "unreadable_config"
CONFLICT = "conflict"
POLICY = "policy"
BUSY = "busy"
WRITE_FAILED = "write_failed"
COMMAND_FAILED = "command_failed"
UNKNOWN_CLIENT = "unknown_client"
MANUAL_ONLY = "manual_only"
NEEDS_ADMIN = "needs_admin"
NOT_SUPPORTED = "not_supported"
CHECK_FAILED = "check_failed"  # could not find out whether the app is installed; nothing was changed


class ClientError(Exception):
    """A registration step that could not be done, with a sentence the user can act on."""

    def __init__(self, message: str, code: str = WRITE_FAILED, snippet: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        # True when the user should be shown the text to add by hand.
        self.snippet = snippet


def state_dir() -> Path:
    """``%LOCALAPPDATA%\\dos-win-mcp``: logs, token, settings and the registration ledger."""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "dos-win-mcp"
    if sys.platform == "win32":
        return Path.home() / "AppData" / "Local" / "dos-win-mcp"
    return Path.home() / ".local" / "share" / "dos-win-mcp"


def python_command() -> str:
    """The Python beside the running package, windowless on Windows when it is there."""
    python = Path(sys.executable)
    windowless = python.with_name("pythonw.exe")
    if os.name == "nt" and windowless.is_file():
        python = windowless
    return str(python)


DEFAULT_PORT = 8765
_port: int | None = None


def set_port(port: int | None) -> None:
    """The service port the registered relay must reach (the CLI's ``--port``); None for the default."""
    global _port
    _port = port


def service_port() -> int:
    if _port is not None:
        return _port
    from ..paths import default_port

    return default_port()


def _port_args(port: int) -> list[str]:
    return [] if port == DEFAULT_PORT else ["--port", str(port)]


def _tail_port(tail: list[str]) -> tuple[int, list[str]]:
    """The ``--port`` in the arguments after ``attach`` (8765 without one), and the other arguments."""
    port, rest, index = DEFAULT_PORT, [], 0
    while index < len(tail):
        arg = tail[index]
        if arg == "--port" and index + 1 < len(tail):
            port = int(tail[index + 1]) if tail[index + 1].isdigit() else port
            index += 2
            continue
        if arg.startswith("--port="):
            value = arg.split("=", 1)[1]
            port = int(value) if value.isdigit() else port
        else:
            rest.append(arg)
        index += 1
    return port, rest


def bridge_entry() -> dict[str, Any]:
    """The server a client starts: this install's Python running the ``attach`` relay on the service's port."""
    return {"command": python_command(), "args": [*ATTACH_ARGS, *_port_args(service_port())]}


def _stem(command: str) -> str:
    name = command.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def attach_tail(entry: Any) -> list[str] | None:
    """The arguments after ``attach`` when *entry* starts dos-win-mcp's relay on this computer.

    Recognises this install's entry and earlier ones: ``dos-win-mcp.exe attach`` from a
    0.2.0 pip install, and any Python running ``-m dos_win_mcp attach``. Anything else,
    including an SSH entry for another computer, is not ours. ``None`` when not ours.
    """
    if not isinstance(entry, dict) or "url" in entry:
        return None
    command, args = entry.get("command"), entry.get("args", [])
    if not isinstance(command, str) or not isinstance(args, list):
        return None
    if not all(isinstance(arg, str) for arg in args):
        return None
    stem = _stem(command)
    if stem == "dos-win-mcp" and args[:1] == ["attach"]:
        return args[1:]
    if stem.startswith("python") and "-m" in args:
        at = args.index("-m")
        if args[at + 1 : at + 3] == [MODULE, "attach"]:
            return args[at + 3 :]
    return None


def is_ours(entry: Any) -> bool:
    return attach_tail(entry) is not None


def is_current(entry: Any) -> bool:
    """This install's entry, switched on, relaying to the service's port."""
    if not isinstance(entry, dict):
        return False
    args = entry.get("args")
    tail = attach_tail(entry)
    return (
        entry.get("enabled") is not False
        and entry.get("command") == python_command()
        and isinstance(args, list)
        and args[: len(ATTACH_ARGS)] == ATTACH_ARGS
        and tail is not None
        and _tail_port(tail)[0] == service_port()
    )


def upgraded_entry(entry: Any) -> dict[str, Any]:
    """This install's entry in place of an earlier one of ours.

    Keeps the relay arguments after ``attach`` except ``--port``, which becomes the service's
    port, and every other key the user
    or the client added (env, timeouts, tool approvals); drops ``enabled = false``,
    because Connect is the user asking for the server to be on.
    """
    kept = {k: v for k, v in entry.items() if not (k == "enabled" and v is False)}
    wanted = bridge_entry()
    wanted["args"] = [*wanted["args"], *_tail_port(attach_tail(entry) or [])[1]]
    return {**kept, **wanted}


def toml_loads(text: str) -> dict[str, Any]:
    """Strict TOML parse: tomllib where present, else tomlkit's parser (Python 3.10)."""
    if _tomllib is not None:
        return _tomllib.loads(text)
    import tomlkit

    return tomlkit.parse(text).unwrap()
