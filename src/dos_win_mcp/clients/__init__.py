# Adapted from a sister project by the same owner (register/unregister/uninstall entry points and the client row).
"""Connect dos-win-mcp to the agent apps on this computer.

Every public function returns a plain JSON-able dict, which ``dos-win-mcp clients <command> --json`` prints.
Nothing here imports the server; whether a client is connected comes from *presence*, a
function returning client name -> last seen (Unix time), such as
:func:`presence.from_service`. Without it, no client is connected.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import claude, codex, opencode, snippets
from . import builtin_computer_use as _computer_use
from .common import MANUAL_ONLY, UNKNOWN_CLIENT, WRITE_FAILED, ClientError, state_dir
from .presence import Presence, recent_names


@dataclass(frozen=True)
class _Spec:
    name: str
    restart: str
    installed: Callable[[], bool]
    status: Callable[[], dict[str, Any]]
    connect: Callable[[], tuple[str, bool]]
    disconnect: Callable[[], tuple[str, bool]]
    names: Callable[[str], bool]
    snippet: Callable[[], str]
    # False for an app that loads a registration while it runs: the tray then does not say "after restart".
    needs_restart: bool = True


def _codex_spec(client_id: str) -> _Spec:
    return _Spec(
        codex.NAMES[client_id],
        codex.RESTART[client_id],
        lambda: codex.installed(client_id),
        lambda: codex.status(client_id),
        lambda: codex.connect(client_id),
        lambda: codex.disconnect(client_id),
        lambda name: name in codex.CLIENT_NAMES,
        snippets.codex,
    )


_CLIENTS: dict[str, _Spec] = {
    "claude-desktop": _Spec(
        "Claude Desktop",
        claude.DESKTOP_RESTART,
        claude.desktop_installed,
        claude.desktop_status,
        claude.desktop_connect,
        claude.desktop_disconnect,
        claude.desktop_connected,
        snippets.claude_desktop,
    ),
    "claude-code": _Spec(
        "Claude Code",
        claude.CODE_RESTART,
        claude.code_installed,
        claude.code_status,
        claude.code_connect,
        claude.code_disconnect,
        lambda name: name in claude.CODE_NAMES,
        snippets.claude_code,
    ),
    "chatgpt-desktop": _codex_spec("chatgpt-desktop"),
    "codex-cli": _codex_spec("codex-cli"),
    opencode.CLIENT_ID: _Spec(
        opencode.NAME,
        opencode.RESTART,
        opencode.installed,
        opencode.status,
        opencode.connect,
        opencode.disconnect,
        lambda name: name in opencode.CLIENT_NAMES,
        snippets.opencode,
        needs_restart=False,
    ),
}
OTHER = "other"
CLIENT_IDS = (*_CLIENTS, OTHER)


def _other() -> dict[str, Any]:
    # Never installed or registered: only the text to paste.
    return {
        "id": OTHER,
        "name": "Other MCP client",
        "installed": False,
        "registered": False,
        "connected": False,
        "restart_hint": "Restart the client after adding the settings.",
        "computer_use": "unknown",
        "manual_snippet": snippets.other(),
        "detail": "",
        "needs_restart": True,
        "can_connect": False,
    }


def _client(client_id: str, names: list[str], error: ClientError | None = None) -> dict[str, Any]:
    if client_id == OTHER:
        return _other()
    spec = _CLIENTS[client_id]
    row: dict[str, Any] = {
        "id": client_id,
        "name": spec.name,
        "installed": False,
        "registered": False,
        "connected": any(spec.names(name) for name in names),
        "restart_hint": spec.restart,
        "computer_use": "unknown",
        "manual_snippet": "",
        "detail": "",
        # Added after 0.3.0; a reader that does not know them loses nothing it had.
        "needs_restart": spec.needs_restart,  # whether the app must be restarted to load a registration
        "can_connect": False,  # whether Connect can work: the app is installed, and not too old (see detail)
    }
    issue = error
    try:
        row["installed"] = row["can_connect"] = spec.installed()
        if row["installed"]:
            row.update(spec.status())
            row["computer_use"] = _computer_use.state(client_id)
    except ClientError as exc:
        issue = issue or exc
    except OSError as exc:
        issue = issue or ClientError(f"Could not check {spec.name}: {exc}.")
    if issue is not None:
        row["detail"] = issue.message
        if issue.snippet:
            row["manual_snippet"] = spec.snippet()
    return row


def _names(presence: Presence | None) -> list[str]:
    return recent_names(presence)


def list_clients(presence: Presence | None = None) -> dict[str, Any]:
    names = _names(presence)
    return {"ok": True, "clients": [_client(client_id, names) for client_id in CLIENT_IDS]}


def _unknown(client_id: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error": UNKNOWN_CLIENT,
        "client": None,
        "message": f"Unknown client {client_id!r}. Use one of: {', '.join(CLIENT_IDS)}.",
        "restart_needed": False,
    }


def _change(client_id: str, which: str, presence: Presence | None) -> dict[str, Any]:
    if client_id not in CLIENT_IDS:
        return _unknown(client_id)
    names = _names(presence)
    if client_id == OTHER:
        return {
            "ok": False,
            "error": MANUAL_ONLY,
            "client": _client(OTHER, names),
            "message": "Add the settings shown to your client yourself, then restart it.",
            "restart_needed": False,
        }
    spec = _CLIENTS[client_id]
    try:
        message, changed = (spec.connect if which == "connect" else spec.disconnect)()
    except (ClientError, OSError) as exc:
        error = exc if isinstance(exc, ClientError) else ClientError(
            f"Could not update {spec.name}'s settings: {exc}.", WRITE_FAILED)
        return {
            "ok": False,
            "error": error.code,
            "client": _client(client_id, names, error),
            "message": error.message,
            "restart_needed": False,
        }
    return {
        "ok": True,
        "client": _client(client_id, names),
        "message": message,
        # Never for an app that loads the change by itself (the row's "needs_restart" is false).
        "restart_needed": changed and spec.needs_restart,
    }


def connect(client_id: str, presence: Presence | None = None) -> dict[str, Any]:
    """Register dos-win-mcp with one client. Other entries in its settings are kept."""
    return _change(client_id, "connect", presence)


def disconnect(client_id: str, presence: Presence | None = None) -> dict[str, Any]:
    """Remove our registration from one client, and the backup we kept of its settings."""
    return _change(client_id, "disconnect", presence)


def computer_use(client_id: str, action: str) -> dict[str, Any]:
    """The client's built-in computer use: ``status``, ``off`` or ``on``."""
    if client_id not in CLIENT_IDS:
        return {"ok": False, "error": UNKNOWN_CLIENT, "state": "unknown", "needs_admin": False,
                "manual_steps": [], "message": f"Unknown client {client_id!r}."}
    if action not in ("status", "off", "on"):
        return {"ok": False, "error": "invalid_action", "state": "unknown", "needs_admin": False,
                "manual_steps": [], "message": "The action must be status, off or on."}
    return _computer_use.computer_use(client_id, action)


def uninstall() -> dict[str, Any]:
    """Remove every registration of ours; what the uninstaller runs.

    Problems are listed and also written to ``%LOCALAPPDATA%\\dos-win-mcp-uninstall.log``,
    beside the state folder so it survives that folder's removal.
    """
    issues = [*claude.uninstall(), *codex.uninstall(), *opencode.uninstall()]
    report = None
    if issues:
        text = "\n".join([
            f"dos-win-mcp agent cleanup on {datetime.now(timezone.utc).isoformat()}",
            "Quit the named clients before editing their settings. Restart them afterwards.",
            *issues,
            "",
        ])
        for path in dict.fromkeys((state_dir().with_name("dos-win-mcp-uninstall.log"),
                                   Path.home() / "dos-win-mcp-uninstall.log")):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            except OSError:
                continue
            report = str(path)
            break
        else:
            print(text, file=sys.stderr)
    return {"ok": not issues, "issues": issues, "report": report}


def _out_of_the_way(step: Callable[[], tuple[list[Path], list[ClientError]]], done: str, nothing: str) -> dict[str, Any]:
    try:
        paths, problems = step()
    except (ClientError, OSError) as exc:
        paths, problems = [], [exc if isinstance(exc, ClientError) else ClientError(
            f"Could not update {opencode.NAME}'s settings: {exc}.", WRITE_FAILED)]
    issues = [problem.message for problem in problems]
    result: dict[str, Any] = {"ok": not issues}
    if problems:
        result["error"] = problems[0].code
    return {
        **result,
        "changed": bool(paths),
        "files": [str(path) for path in paths],
        "issues": issues,
        "message": " ".join(issues) or (done if paths else nothing),
    }


def suspend() -> dict[str, Any]:
    """Take dos-win-mcp out of the apps that keep it open after they are quit; what setup runs first.

    That is OpenCode, whose background server outlives its window. ``changed`` says whether any
    file changed and ``files`` which. :func:`resume` puts each registration back as it was.
    """
    return _out_of_the_way(
        opencode.suspend,
        f"Took dos-win-mcp out of {opencode.NAME}'s settings until setup has finished. "
        "OpenCode closes it within a few seconds.",
        f"dos-win-mcp is not registered with {opencode.NAME}.",
    )


def resume() -> dict[str, Any]:
    """Put back what :func:`suspend` took out; what setup runs last, or when it gives up."""
    return _out_of_the_way(
        opencode.resume,
        f"Put dos-win-mcp back in {opencode.NAME}'s settings as it was.",
        "Nothing was waiting to be put back.",
    )


__all__ = ["CLIENT_IDS", "computer_use", "connect", "disconnect", "list_clients", "resume", "suspend", "uninstall"]
