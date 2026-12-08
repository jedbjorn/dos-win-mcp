# Adapted from render-it: src/render_it/desktop_clients.py and registration.py (desktop_folders, config paths).
"""Where the agent apps are installed and where they keep their configuration.

Nothing here names a version of any app: folders and packages are found by pattern at
run time, so an app update that keeps its layout needs no change here.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from importlib import import_module
from pathlib import Path

from .common import ClientError

DESKTOP_CONFIG = "claude_desktop_config.json"


def desktop_folders() -> list[Path]:
    """The Claude desktop app's configuration folders that exist on this computer.

    The Store build keeps its data in ``%LOCALAPPDATA%\\Claude-Data\\claude_<id>``, the
    classic installer in ``%APPDATA%\\Claude``. Read from ``LOCALAPPDATA`` and ``APPDATA``,
    so a test points them at stand-in folders; without them (not Windows) there are none.
    """
    folders: list[Path] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        store = Path(local) / "Claude-Data"
        folders += sorted(p for p in store.glob("claude_*") if p.is_dir())
    roaming = os.environ.get("APPDATA")
    if roaming and (Path(roaming) / "Claude").is_dir():
        folders.append(Path(roaming) / "Claude")
    return folders


def claude_cli() -> str | None:
    return shutil.which("claude")


def claude_cli_config() -> Path:
    """Claude Code's user-scope file, where ``claude mcp add --scope user`` writes."""
    root = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(root) if root else Path.home()) / ".claude.json"


def codex_cli() -> str | None:
    return shutil.which("codex")


def windows_powershell_env() -> dict[str, str]:
    """This environment without PSModulePath, for Windows PowerShell.

    Started from PowerShell 7, Windows PowerShell inherits its module path and then cannot load its
    own modules, such as Appx; without the variable it uses its defaults.
    """
    return {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}


def chatgpt_installed() -> bool:
    """Whether the ChatGPT desktop app (Store package ``OpenAI.Codex``) is installed for this user."""
    if sys.platform != "win32":
        return False
    # AppX registration is queried for the current user, including MSIX deployed by IT.
    # Classic has a different package identity and no local Codex host.
    powershell = (
        Path(os.environ.get("SYSTEMROOT", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    error = "Could not check ChatGPT in Windows Settings. Check the app there or retry."
    try:
        result = subprocess.run(  # noqa: S603 - OS executable and fixed arguments.
            [
                str(powershell),
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-AppxPackage -Name 'OpenAI.Codex' -ErrorAction Stop | "
                "ForEach-Object { $_.Version.ToString() }",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=windows_powershell_env(),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ClientError(error) from exc
    if result.returncode:
        raise ClientError(error)
    return bool(result.stdout.split())


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().absolute()


def codex_config() -> Path:
    return codex_home() / "config.toml"


def codex_requirements() -> Path | None:
    if sys.platform != "win32":
        return None
    winreg = import_module("winreg")

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Policies\OpenAI\Codex") as key:
            path = winreg.QueryValueEx(key, "RequirementsPath")[0]
            if isinstance(path, str) and path:
                return Path(os.path.expandvars(path))
    except FileNotFoundError:
        pass
    return Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "OpenAI/Codex/requirements.toml"
