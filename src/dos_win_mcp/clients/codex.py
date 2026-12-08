# Adapted from render-it: src/render_it/desktop_registration.py (ChatGPT desktop and Codex CLI registration).
"""Register with the Codex host that the ChatGPT desktop app and the Codex CLI share.

Both read ``%CODEX_HOME%\\config.toml`` (default ``~\\.codex\\config.toml``). Both get the
same stdio entry, ``[mcp_servers.dos-win-mcp]``, which starts the ``attach`` relay.
Render-it gave the Codex CLI an HTTP URL entry made by ``codex mcp add --url``; ours is
the stdio entry for both, written directly, so there is one entry and no URL to follow.
"""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path
from typing import Any

from . import client_config, codex_policy, locations
from .client_config import MISSING, CodexConfig
from .common import (
    CONFLICT,
    NOT_INSTALLED,
    POLICY,
    SERVER_NAME,
    ClientError,
    bridge_entry,
    is_current,
    is_ours,
    upgraded_entry,
)
from .ledger import Ledger, edit_lock

NAMES = {"chatgpt-desktop": "ChatGPT Desktop", "codex-cli": "Codex CLI"}
RESTART = {
    "chatgpt-desktop": "In ChatGPT, open Settings > MCP servers and select Restart, "
    "or quit ChatGPT fully and open it again.",
    "codex-cli": "Start a new Codex CLI session.",
}
# The names the Codex host gives in the MCP handshake; the app and the CLI share them.
CLIENT_NAMES = frozenset({"codex", "codex-cli", "codex-mcp-client", "codex_cli_rs"})


def installed(client_id: str) -> bool:
    if client_id == "chatgpt-desktop":
        return locations.chatgpt_installed()
    return locations.codex_cli() is not None


def _config(path: Path) -> CodexConfig:
    if codex_policy.managed_file(path):
        raise ClientError(
            f"{path} is managed by your administrator. Ask them to add dos-win-mcp.", POLICY, True
        )
    return CodexConfig(path)


def _other(client_id: str) -> str:
    return next(name for key, name in NAMES.items() if key != client_id)


def status(client_id: str) -> dict[str, Any]:
    """``registered`` and a ``detail`` sentence for one of the two Codex surfaces."""
    path = locations.codex_config()
    config = _config(path)
    entry = config.entry
    if entry is MISSING:
        codex_policy.check(bridge_entry())
        return {"registered": False, "detail": ""}
    if not is_ours(entry):
        raise ClientError(
            f"{path} already has a different server named {SERVER_NAME}. "
            "It was left as it is; rename or remove it in the client's settings.",
            CONFLICT,
            True,
        )
    codex_policy.check(entry)
    if not is_current(entry):
        detail = (
            "Turned off in the client's settings. Connect turns it on."
            if isinstance(entry, dict) and entry.get("enabled") is False
            else "An earlier dos-win-mcp install is registered. Connect updates it to this one."
        )
        return {"registered": False, "detail": detail}
    claim = Ledger().claim(path)
    detail = ""
    if claim and client_id not in claim.owners:
        detail = f"Registered through {_other(client_id)}; both use the same Codex settings."
    return {"registered": True, "detail": detail}


def connect(client_id: str) -> tuple[str, bool]:
    """Add or update our entry. Returns the message and whether a file changed."""
    if not installed(client_id):
        raise ClientError(f"{NAMES[client_id]} was not found for this Windows user.", NOT_INSTALLED, True)
    with edit_lock() as ledger:
        path = locations.codex_config()
        config = _config(path)
        entry = config.entry
        if entry is MISSING:
            wanted: dict[str, Any] | None = bridge_entry()
        elif is_current(entry):
            wanted = None
        elif is_ours(entry):
            wanted = upgraded_entry(entry)
        else:
            raise ClientError(
                f"{path} already has a different server named {SERVER_NAME}. "
                "It was left as it is; rename or remove it in the client's settings, then retry.",
                CONFLICT,
                True,
            )
        codex_policy.check(wanted or entry)
        previous = [type(c)(c.path, set(c.owners)) for c in ledger.claims]
        ledger.add(path, client_id)
        ledger.save()
        if wanted is None:
            return f"dos-win-mcp is already registered. {RESTART[client_id]}", False
        try:
            client_config.write(path, config.original, config.edit(wanted), backup=True)
        except ClientError:
            ledger.claims = previous
            with suppress(ClientError):
                ledger.save()
            raise
    return f"Registered dos-win-mcp with {NAMES[client_id]}. {RESTART[client_id]}", True


def _remove(path: Path) -> str | None:
    """Take our entry out of *path*; a sentence when something was kept."""
    if codex_policy.managed_file(path):
        return f"{path} is managed by your administrator. Ask them to remove dos-win-mcp."
    config = CodexConfig(path)
    entry = config.entry
    if entry is not MISSING and not is_ours(entry):
        client_config.remove_backup(path)
        return f"The {SERVER_NAME} entry in {path} was not made by dos-win-mcp and was kept."
    if entry is not MISSING:
        client_config.write(path, config.original, config.edit(None), backup=False)
    client_config.remove_backup(path)
    return None


def disconnect(client_id: str) -> tuple[str, bool]:
    with edit_lock() as ledger:
        path = locations.codex_config()
        claim = ledger.claim(path)
        others = (claim.owners - {client_id}) if claim else set()
        config = _config(path)
        if others and is_ours(config.entry):
            claim.owners -= {client_id}
            ledger.save()
            other = " and ".join(NAMES[o] for o in sorted(others))
            return (
                f"The shared Codex entry stays, because {other} still uses it. "
                f"Disconnect {other} too to remove it.",
                False,
            )
        changed = config.entry is not MISSING and is_ours(config.entry)
        kept = _remove(path)
        ledger.drop(path)
        ledger.save()
    if kept:
        return kept, False
    if not changed:
        return f"dos-win-mcp was not registered with {NAMES[client_id]}.", False
    return f"Removed dos-win-mcp from {NAMES[client_id]}. {RESTART[client_id]}", True


def uninstall() -> list[str]:
    """Remove our entry from every Codex file we registered in, and the current one."""
    issues: list[str] = []
    try:
        with edit_lock() as ledger:
            paths = [claim.path for claim in ledger.claims]
            current = locations.codex_config()
            if not any(str(p) == str(current) for p in paths):
                paths.append(current)
            for path in paths:
                try:
                    kept = _remove(path)
                    if kept and ledger.claim(path):
                        issues.append(f"Codex. {kept}")
                except ClientError as exc:
                    issues.append(f"Codex. {exc.message} Remove dos-win-mcp in the client's settings.")
                except OSError:
                    issues.append(f"Codex. Close the client and remove dos-win-mcp from {path}.")
                else:
                    ledger.drop(path)
            ledger.save()
    except ClientError as exc:
        issues.append(exc.message)
    return issues
