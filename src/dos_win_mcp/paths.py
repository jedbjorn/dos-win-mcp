"""Where dos-win-mcp keeps its logs, control token and install record."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

DEFAULT_PORT = 8765


def state_dir() -> Path:
    """`%LOCALAPPDATA%\\dos-win-mcp` on Windows, the same name under the user's state folder elsewhere."""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "dos-win-mcp"


def log_path(port: int) -> Path:
    return state_dir() / f"desktop-{port}.log"


def token_path(port: int) -> Path:
    return state_dir() / f"control-{port}.token"


def install_record() -> dict:
    """The installer's record, `install.json`: `{"mode", "version", "app", "port"}`; {} for a pip install."""
    try:
        record = json.loads((state_dir() / "install.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def install_mode() -> str | None:
    """The mode from the installer's record, or None for a pip install or an unreadable record."""
    mode = install_record().get("mode")
    return mode if isinstance(mode, str) else None


def _inside(path: str, folder: str) -> bool:
    try:
        path, folder = (os.path.normcase(os.path.abspath(p)) for p in (path, folder))
        return os.path.commonpath([path, folder]) == folder
    except ValueError:  # Different drives.
        return False


def default_port(executable: str | None = None) -> int:
    """The port of the installed service when this Python is the installer's, else 8765.

    Setup's `/PORT` is recorded in `install.json`; the agent entries and the `dos-win-mcp` command
    it installs then reach that port without naming it. A pip install keeps 8765.
    """
    record = install_record()
    port, app = record.get("port"), record.get("app")
    if (isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535
            and isinstance(app, str) and app and _inside(executable or sys.executable, app)):
        return port
    return DEFAULT_PORT
