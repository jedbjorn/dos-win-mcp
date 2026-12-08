# Adapted from a sister project by the same owner (Claude desktop app and Claude Code registration).
"""Register with the Claude desktop app and with Claude Code.

Claude Desktop: one ``dos-win-mcp`` entry in ``claude_desktop_config.json`` in every
configuration folder that exists (Store and classic builds), starting the ``attach``
relay over stdio. The Store build skips an entry given by URL, which is why the sister project
proved the stdio form and we use it too.

Claude Code: ``claude mcp add --scope user`` with the same command, when ``claude`` is on
PATH. Claude Code keeps its user scope in ``~/.claude.json``, which it rewrites often, so
we let the CLI make the change rather than editing that file ourselves.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from . import client_config, locations
from .common import (
    COMMAND_FAILED,
    CONFLICT,
    NOT_INSTALLED,
    SERVER_NAME,
    UNREADABLE,
    ClientError,
    bridge_entry,
    is_current,
    is_ours,
    upgraded_entry,
)
from .ledger import edit_lock
from .locations import DESKTOP_CONFIG

DESKTOP_RESTART = "Quit Claude fully (File > Exit) and open it again."
CODE_RESTART = "Start a new Claude Code session."
# The names Claude's desktop app gives in the MCP handshake. It starts every server in
# its config twice: once for chat ("claude-ai") and once for its local agent, which names
# itself "local-agent-mode-<server name>".
DESKTOP_NAMES = frozenset({"claude-ai"})
DESKTOP_PREFIX = "local-agent-mode-"
CODE_NAMES = frozenset({"claude-code"})


def desktop_connected(name: str) -> bool:
    return name in DESKTOP_NAMES or name.startswith(DESKTOP_PREFIX)


# --- JSON files -------------------------------------------------------------------------


def _read_json(path: Path) -> tuple[bytes | None, dict[str, Any]]:
    """The bytes and JSON object in *path* (``{}`` when there is no file)."""
    original = client_config.read(path)
    if original is None:
        return None, {}
    try:
        data = json.loads(original.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ClientError(
            f"{path} could not be read and was left as it is.", UNREADABLE, True
        ) from exc
    if not isinstance(data, dict):
        raise ClientError(f"{path} is not a JSON object and was left as it is.", UNREADABLE, True)
    return original, data


def _servers(data: dict[str, Any], path: Path) -> dict[str, Any]:
    value = data.get("mcpServers", {})
    if not isinstance(value, dict):
        raise ClientError(
            f"{path} must have an object for mcpServers. It was left as it is.", UNREADABLE, True
        )
    return value


def _dump(data: dict[str, Any], original: bytes | None) -> bytes:
    """Key for key: the order and values of every other key stay as they were."""
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    bom = "﻿" if original and original.startswith(b"\xef\xbb\xbf") else ""
    return (bom + text).encode("utf-8")


# --- Claude Desktop ---------------------------------------------------------------------


def desktop_files() -> list[Path]:
    return [folder / DESKTOP_CONFIG for folder in locations.desktop_folders()]


def desktop_installed() -> bool:
    return bool(locations.desktop_folders())


def desktop_status() -> dict[str, Any]:
    files = desktop_files()
    entries = []
    for path in files:
        _, data = _read_json(path)
        entries.append((path, _servers(data, path).get(SERVER_NAME)))
    for path, entry in entries:
        if entry is not None and not is_ours(entry):
            raise ClientError(
                f"{path} already has a different server named {SERVER_NAME}. "
                "It was left as it is; rename or remove it in Claude's settings.",
                CONFLICT,
                True,
            )
    registered = bool(files) and all(is_current(entry) for _, entry in entries)
    detail = ""
    if not registered and any(entry is not None for _, entry in entries):
        detail = "An earlier dos-win-mcp install is registered. Connect updates it to this one."
    return {"registered": registered, "detail": detail}


def desktop_connect() -> tuple[str, bool]:
    if not desktop_installed():
        raise ClientError(
            "Claude was not found for this Windows user. Open Claude once, then try again.",
            NOT_INSTALLED,
            True,
        )
    with edit_lock():
        # Read and check every file before changing any of them.
        plans = []
        for path in desktop_files():
            original, data = _read_json(path)
            servers = _servers(data, path)
            entry = servers.get(SERVER_NAME)
            if entry is not None and not is_ours(entry):
                raise ClientError(
                    f"{path} already has a different server named {SERVER_NAME}. "
                    "It was left as it is; rename or remove it in Claude's settings, then retry.",
                    CONFLICT,
                    True,
                )
            if is_current(entry):
                continue
            servers[SERVER_NAME] = bridge_entry() if entry is None else upgraded_entry(entry)
            data["mcpServers"] = servers
            plans.append((path, original, _dump(data, original)))
        for path, original, content in plans:
            client_config.write(path, original, content, backup=True)
    if not plans:
        return f"dos-win-mcp is already registered with Claude. {DESKTOP_RESTART}", False
    return f"Registered dos-win-mcp with Claude. {DESKTOP_RESTART}", True


def _desktop_remove(path: Path) -> tuple[bool, str | None]:
    """Remove our entry from one file: whether it changed, and what was kept."""
    original, data = _read_json(path)
    servers = _servers(data, path)
    entry = servers.get(SERVER_NAME)
    client_config.remove_backup(path)
    if entry is None:
        return False, None
    if not is_ours(entry):
        return False, f"The {SERVER_NAME} entry in {path} was not made by dos-win-mcp and was kept."
    del servers[SERVER_NAME]
    if not servers:
        del data["mcpServers"]
    client_config.write(path, original, _dump(data, original), backup=False)
    return True, None


def desktop_disconnect() -> tuple[str, bool]:
    changed, notes = False, []
    with edit_lock():
        for path in desktop_files():
            did, kept = _desktop_remove(path)
            changed |= did
            if kept:
                notes.append(kept)
    if notes:
        return " ".join(notes), changed
    if not changed:
        return "dos-win-mcp was not registered with Claude.", False
    return f"Removed dos-win-mcp from Claude. {DESKTOP_RESTART}", True


# --- Claude Code --------------------------------------------------------------------------


def code_installed() -> bool:
    return locations.claude_cli() is not None


def _code_entry() -> Any:
    path = locations.claude_cli_config()
    _, data = _read_json(path)
    return _servers(data, path).get(SERVER_NAME)


def code_status() -> dict[str, Any]:
    entry = _code_entry()
    if entry is not None and not is_ours(entry):
        raise ClientError(
            f"Claude Code already has a different server named {SERVER_NAME}. "
            "It was left as it is; check it with claude mcp list.",
            CONFLICT,
            True,
        )
    registered = is_current(entry)
    detail = ""
    if entry is not None and not registered:
        detail = "An earlier dos-win-mcp install is registered. Connect updates it to this one."
    return {"registered": registered, "detail": detail}


# Characters cmd.exe splits on or expands, even inside quotes for % and !.
_CMD_UNSAFE = frozenset('%!"&|<>^\r\n')


def _through_cmd(program: str) -> bool:
    """An npm install's claude is claude.cmd, which Windows runs through cmd.exe."""
    return program.lower().endswith((".cmd", ".bat"))


def _claude(*args: str) -> None:
    program = locations.claude_cli()
    if not program:
        raise ClientError("Claude Code was not found on PATH.", NOT_INSTALLED, True)
    if _through_cmd(program) and any(_CMD_UNSAFE & set(arg) for arg in args):
        # cmd.exe would split or expand such an argument (a profile path with & or %, an env value),
        # so the command could do something else than asked. Show the settings to add instead.
        raise ClientError(
            "Claude Code runs through cmd.exe here, and the settings contain characters it would change. "
            "Add the settings shown with claude mcp add yourself.",
            COMMAND_FAILED,
            True,
        )
    try:
        result = subprocess.run(  # noqa: S603 - executable on the user's PATH, fixed arguments.
            [program, "mcp", *args],
            capture_output=True,
            text=True,
            errors="replace",
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ClientError(f"Could not run Claude Code to {args[0]} dos-win-mcp.", COMMAND_FAILED, True) from exc
    if result.returncode:
        raise ClientError(
            f"Claude Code could not {args[0]} dos-win-mcp. Check claude mcp list.", COMMAND_FAILED, True
        )


def add_command(entry: dict[str, Any]) -> list[str]:
    """``claude mcp`` arguments that add *entry* for every folder (user scope)."""
    env = [f"--env={key}={value}" for key, value in (entry.get("env") or {}).items()]
    return ["add", "--scope", "user", "--transport", "stdio", *env, SERVER_NAME, "--",
            entry["command"], *entry["args"]]


def code_connect() -> tuple[str, bool]:
    if not code_installed():
        raise ClientError("Claude Code (the claude command) was not found on PATH.", NOT_INSTALLED, True)
    with edit_lock():
        entry = _code_entry()
        if entry is not None and not is_ours(entry):
            raise ClientError(
                f"Claude Code already has a different server named {SERVER_NAME}. "
                "It was left as it is; remove it with claude mcp remove, then retry.",
                CONFLICT,
                True,
            )
        if is_current(entry):
            return f"dos-win-mcp is already registered with Claude Code. {CODE_RESTART}", False
        wanted = bridge_entry() if entry is None else upgraded_entry(entry)
        if entry is not None:
            _claude("remove", "--scope", "user", SERVER_NAME)
        _claude(*add_command(wanted))
        if not is_current(_code_entry()):
            raise ClientError(
                "Claude Code did not record dos-win-mcp as expected. Check claude mcp list.",
                COMMAND_FAILED,
                True,
            )
    return f"Registered dos-win-mcp with Claude Code. {CODE_RESTART}", True


def code_disconnect() -> tuple[str, bool]:
    with edit_lock():
        entry = _code_entry()
        if entry is None:
            return "dos-win-mcp was not registered with Claude Code.", False
        if not is_ours(entry):
            return (
                f"The {SERVER_NAME} server in Claude Code was not made by dos-win-mcp and was kept.",
                False,
            )
        _claude("remove", "--scope", "user", SERVER_NAME)
    return f"Removed dos-win-mcp from Claude Code. {CODE_RESTART}", True


def uninstall() -> list[str]:
    issues = []
    for path in desktop_files():
        try:
            _desktop_remove(path)  # an entry that is not ours is kept, which is no issue
        except ClientError as exc:
            issues.append(f"Claude. {exc.message} Quit Claude and remove the dos-win-mcp server from it.")
        except OSError:
            issues.append(f"Claude. Could not update {path}. Quit Claude and remove the dos-win-mcp server.")
    if code_installed():
        try:
            entry = _code_entry()
            if is_ours(entry):
                _claude("remove", "--scope", "user", SERVER_NAME)
        except ClientError as exc:
            issues.append(f"Claude Code. {exc.message} Run: claude mcp remove --scope user {SERVER_NAME}")
    return issues
