"""Retire a 0.2.0 pip install in `%LOCALAPPDATA%\\dos-win-mcp\\venv` so that nothing runs its code again.

Every 0.2.0 entry point imports `dos_win_mcp.server` from that venv: its `dos-win-mcp.exe` (which host
configurations name over SSH, `...\\venv\\Scripts\\dos-win-mcp.exe attach`), its scheduled-task bootstrap,
and `python -m dos_win_mcp.server`. When 0.2.0 found the service down, it re-registered the task for
itself without a logon trigger. `forward` replaces that one module with a forwarder that runs the same
command with the installed Python, keeping the original beside it; `restore` puts the original back,
which the uninstaller does.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from .paths import _inside, state_dir

MARKER = "# dos-win-mcp: forwarder written by setup"
SAVED = "server.py.0.2.0"

FORWARDER = '''{marker}
# The dos-win-mcp in this venv is retired. Whatever imports dos_win_mcp.server here (this venv's
# dos-win-mcp.exe, an old scheduled task) runs the installed copy instead, with the same arguments.
# The original module is {saved} beside this file; uninstalling the installed copy puts it back.
import os
import subprocess
import sys

TARGET = {target!r}


def main():
    windowless = os.path.basename(sys.executable).lower() == "pythonw.exe"
    python = os.path.join(TARGET, "pythonw.exe" if windowless else "python.exe")
    if not os.path.isfile(python):
        sys.exit(f"dos-win-mcp moved to {{TARGET}}, which is no longer there. Reinstall dos-win-mcp.")
    sys.exit(subprocess.call([python, "-I", "-B", "-m", "dos_win_mcp", *sys.argv[1:]]))


if __name__ == "__main__":
    main()
'''


def default_venv() -> Path:
    return state_dir() / "venv"


def _module(venv: Path) -> Path | None:
    """The venv's `dos_win_mcp/server.py` (Windows layout first, then POSIX), or None."""
    candidates = [venv / "Lib" / "site-packages" / "dos_win_mcp" / "server.py"]
    candidates += sorted(venv.glob("lib/python3*/site-packages/dos_win_mcp/server.py"))
    return next((path for path in candidates if path.is_file()), None)


def _is_forwarder(path: Path) -> bool:
    try:
        return path.read_text(encoding="utf-8", errors="replace").startswith(MARKER)
    except OSError:
        return False


def status(venv: Path | None = None) -> dict:
    venv = Path(venv) if venv else default_venv()
    module = _module(venv)
    state = "absent" if module is None else "forwarded" if _is_forwarder(module) else "active"
    return {"ok": True, "venv": str(venv), "state": state}


def forward(venv: Path | None = None, target: str | None = None) -> dict:
    """Make the venv's entry points run the Python in `target` (default: the one running this)."""
    venv = Path(venv) if venv else default_venv()
    target = target or os.path.dirname(sys.executable)
    module = _module(venv)
    if module is None:
        return {"ok": True, "venv": str(venv), "state": "absent", "changed": False}
    if _inside(target, str(venv)):
        return {"ok": False, "error": "usage", "message": "The target Python is inside the venv to retire."}
    saved = module.with_name(SAVED)
    if not _is_forwarder(module):
        os.replace(module, saved)
    pending = module.with_name("server.py.tmp")
    pending.write_text(FORWARDER.format(marker=MARKER, saved=SAVED, target=target), encoding="utf-8")
    os.replace(pending, module)
    return {"ok": True, "venv": str(venv), "state": "forwarded", "changed": True, "target": target}


def restore(venv: Path | None = None) -> dict:
    """Put the venv's own module back, if it was forwarded."""
    venv = Path(venv) if venv else default_venv()
    module = _module(venv)
    if module is None or not _is_forwarder(module):
        return {"ok": True, "venv": str(venv), "state": status(venv)["state"], "changed": False}
    saved = module.with_name(SAVED)
    if not saved.is_file():
        return {"ok": False, "error": "missing", "message": f"{saved} is gone, so the venv cannot be restored."}
    os.replace(saved, module)
    return {"ok": True, "venv": str(venv), "state": "active", "changed": True}
