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


def install_mode() -> str | None:
    """The mode from the installer's record, or None for a pip install or an unreadable record."""
    try:
        record = json.loads((state_dir() / "install.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    mode = record.get("mode") if isinstance(record, dict) else None
    return mode if isinstance(mode, str) else None
