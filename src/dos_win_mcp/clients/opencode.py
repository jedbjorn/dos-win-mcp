"""Register with the OpenCode desktop app, major version 2 and later.

New in dos-win-mcp. Checked on OpenCode Desktop 2 for Windows, 2026-12-09:

The desktop app starts a background server (its bundled CLI) that reads the user's
configuration folder, ``~\\.config\\opencode`` on Windows too: ``opencode.json`` and then
``opencode.jsonc``, both optional, both JSON with comments and trailing commas allowed. A local
server is ``mcp.servers.<name> = {"type": "local", "command": [program, argument, ...]}``, which
is what OpenCode's own ``mcp add --global`` writes. ``"disabled": true`` keeps an entry without
starting it. OpenCode's CLI reads the same folder, so the entry serves it as well.

The file is edited in place (:class:`client_config.OpenCodeConfig`), so a person's comments stay.
OpenCode watches the folder: it starts or stops the server within seconds of the change, and
needs neither a restart nor a signed-in model provider to do so. Its background server keeps
running, with our relay, after the app's window is closed.

OpenCode speaks MCP revision 2026-07-28, which has no ``initialize`` handshake: it names itself
``opencode`` in the ``_meta`` of every request, where the relay reads it (``server._client_from``).

Because the background server outlives the window, quitting OpenCode does not free this
install's files for setup. :func:`suspend` takes our entry out for the length of an upgrade or
an uninstall and :func:`resume` puts it back as it was; see :mod:`suspension`.

OpenCode's files have their own ledger and are written under the lock alone (``ledger.lock``):
nothing here reads the Codex ledger, so one that cannot be read stops neither OpenCode's
Connect nor setup.

Version 1 kept servers directly under ``mcp`` and is not supported: an install older than
:data:`MINIMUM_MAJOR` is listed as installed, with a sentence saying to update it, and Connect
refuses. Only the major number is compared, so no later release needs a change here.
"""

from __future__ import annotations

import re
from contextlib import suppress
from pathlib import Path
from typing import Any

from . import client_config, locations, suspension
from .client_config import MISSING, OpenCodeConfig
from .common import (
    CHECK_FAILED,
    CONFLICT,
    NOT_INSTALLED,
    NOT_SUPPORTED,
    SERVER_NAME,
    ClientError,
    bridge_entry,
    is_current,
    is_ours,
    upgraded_entry,
)
from .ledger import OPENCODE_LEDGER, OPENCODE_OWNERS, Claim, Ledger, lock

CLIENT_ID = "opencode-desktop"
NAME = "OpenCode Desktop"
MINIMUM_MAJOR = 2
RESTART = "OpenCode loads the change by itself within a few seconds. If it does not, type /reload in OpenCode."
# The name OpenCode gives in the MCP handshake, for its desktop app and its CLI alike.
CLIENT_NAMES = frozenset({"opencode"})


def _major(version: str) -> int | None:
    found = re.match(r"\s*v?(\d+)", version)
    return int(found.group(1)) if found else None


def installed() -> bool:
    """Whether Windows lists an OpenCode desktop install, of any version."""
    return bool(locations.opencode_desktop_versions())


def too_old() -> str | None:
    """A sentence when every install found is older than :data:`MINIMUM_MAJOR`, else ``None``.

    An install whose version cannot be read counts as supported: only a version known to be
    too old is refused.
    """
    versions = locations.opencode_desktop_versions()
    majors = [_major(version) for version in versions]
    if not versions or any(major is None or major >= MINIMUM_MAJOR for major in majors):
        return None
    newest = max(versions, key=lambda version: _major(version) or 0)
    return (
        f"{NAME} {newest.strip()} is installed. dos-win-mcp works with {NAME} {MINIMUM_MAJOR} "
        "and later. Update OpenCode, then connect."
    )


# --- The entry --------------------------------------------------------------------------


def _generic(entry: Any) -> dict[str, Any] | None:
    """An OpenCode entry in the shape :func:`common.is_ours` reads: command, args and enabled."""
    if not isinstance(entry, dict) or entry.get("type", "local") != "local":
        return None
    command = entry.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
        return None
    generic: dict[str, Any] = {"command": command[0], "args": command[1:]}
    if entry.get("disabled") is True:
        generic["enabled"] = False
    return generic


def _ours(entry: Any) -> bool:
    return is_ours(_generic(entry))


def _current(entry: Any) -> bool:
    return isinstance(entry, dict) and entry.get("type") == "local" and is_current(_generic(entry))


def _command(generic: dict[str, Any]) -> list[str]:
    return [generic["command"], *generic["args"]]


def entry() -> dict[str, Any]:
    """The server OpenCode starts: this install's Python running the ``attach`` relay."""
    return {"type": "local", "command": _command(bridge_entry())}


def _upgraded(old: dict[str, Any]) -> dict[str, Any]:
    """This install's entry in place of an earlier one of ours, keeping the user's other keys.

    ``disabled`` goes, because Connect is the user asking for the server to be on.
    """
    kept = {key: value for key, value in old.items() if not (key == "disabled" and value is True)}
    return {**kept, "type": "local", "command": _command(upgraded_entry(_generic(old)))}


# --- The files --------------------------------------------------------------------------


def files() -> list[Path]:
    folder = locations.opencode_config_dir()
    return [folder / name for name in locations.OPENCODE_CONFIGS]


def _configs(retry: str = "") -> list[OpenCodeConfig]:
    """Both files, read and checked before any of them is changed."""
    configs = [OpenCodeConfig(path) for path in files()]
    for config in configs:
        if config.entry is not MISSING and not _ours(config.entry):
            raise ClientError(
                f"{config.path} already has a different server named {SERVER_NAME}. "
                f"It was left as it is; rename or remove it in that file{retry}.",
                CONFLICT,
                True,
            )
    return configs


def _ledger() -> Ledger:
    return Ledger(OPENCODE_LEDGER, OPENCODE_OWNERS)


def _claimed(ledger: Ledger, path: Path) -> Claim:
    """The claim on *path*, made now if there was none."""
    ledger.add(path, CLIENT_ID)
    claim = ledger.claim(path)
    assert claim is not None
    return claim


def _made(ledger: Ledger, path: Path) -> bool:
    """Whether Connect created *path*, by the ledger."""
    claim = ledger.claim(path)
    return claim is not None and claim.created


def _save(ledger: Ledger) -> None:
    """Write the ledger; one that records nothing is not kept, and not made."""
    if ledger.claims:
        ledger.save()
    elif ledger.original is not None:
        client_config.delete(ledger.path, ledger.original)
        ledger.original = None


def status() -> dict[str, Any]:
    """``registered`` and a ``detail`` sentence."""
    old = too_old()
    if old:
        return {"registered": False, "detail": old, "can_connect": False}
    entries = [config.entry for config in _configs() if config.entry is not MISSING]
    if entries and all(_current(found) for found in entries):
        return {"registered": True, "detail": ""}
    detail = ""
    if entries:
        detail = (
            "Turned off in OpenCode's settings. Connect turns it on."
            if any(isinstance(found, dict) and found.get("disabled") is True for found in entries)
            else "An earlier dos-win-mcp install is registered. Connect updates it to this one."
        )
    return {"registered": False, "detail": detail}


def connect() -> tuple[str, bool]:
    """Add or update our entry. Returns the message and whether a file changed."""
    try:
        found, old = installed(), too_old()
    except OSError as exc:
        raise ClientError(
            f"Could not read from Windows whether {NAME} is installed ({exc}). Nothing was changed.",
            CHECK_FAILED,
        ) from exc
    if not found:
        raise ClientError(
            f"{NAME} was not found for this Windows user. Install OpenCode, then try again.",
            NOT_INSTALLED,
            True,
        )
    if old:
        raise ClientError(old, NOT_SUPPORTED)
    with lock():
        ledger = _ledger()
        # What setup took out and has not put back goes back first, so that the entry Connect then
        # brings up to date is the person's own, with the keys and comments they gave it.
        back = _reinstate()
        configs = _configs(", then retry")
        holders = [config for config in configs if config.entry is not MISSING]
        # Without an entry of ours: the file OpenCode's own "mcp add --global" would write.
        targets = holders or [next((c for c in configs if c.original is not None), configs[0])]
        plans = []
        for config in targets:
            if _current(config.entry):
                continue
            wanted = entry() if config.entry is MISSING else _upgraded(config.entry)
            plans.append((config, config.edit(wanted)))
        previous = [Claim(claim.path, set(claim.owners), claim.created) for claim in ledger.claims]
        for config in targets:
            claim = _claimed(ledger, config.path)
            claim.created = claim.created or config.original is None
        ledger.save()
        written: list[Path] = []
        try:
            for config, content in plans:
                client_config.write(config.path, config.original, content, backup=True)
                written.append(config.path)
        except ClientError:
            # A file that holds this install's entry stays claimed; the rest go back as they were.
            ledger.claims = previous
            waiting = [config.path for config, _ in plans if config.path not in written]
            for config in targets:
                if config.path not in waiting:
                    claim = _claimed(ledger, config.path)
                    claim.created = claim.created or config.original is None
            with suppress(ClientError):
                _save(ledger)
            raise
        # Nothing setup took out is owed now. What is left is a record nobody could read; the entry is
        # written, so a record that cannot be deleted does not make this a failure.
        with suppress(ClientError):
            suspension.forget()
    if not plans and not back:
        return f"dos-win-mcp is already registered with {NAME}. {RESTART}", False
    return f"Registered dos-win-mcp with {NAME}. {RESTART}", True


def _remove(path: Path, created: bool = False) -> tuple[bool, str | None]:
    """Take our entry out of *path*: whether the entry went, and a sentence when something was kept.

    *created* says Connect made the file. Then a file that holds nothing once the entry is out is
    deleted, also when setup already took the entry out, so the person ends where they started.
    A file they had stays, even as ``{}``.
    """
    config = OpenCodeConfig(path)
    client_config.remove_backup(path)
    if config.entry is not MISSING and not _ours(config.entry):
        return False, f"The {SERVER_NAME} entry in {path} was not made by dos-win-mcp and was kept."
    had = config.entry is not MISSING
    content = config.edit(None) if had else config.original
    if created and config.original is not None and content is not None and content.strip() == b"{}":
        client_config.delete(path, config.original)
    elif had:
        client_config.write(path, config.original, content, backup=False)
    return had, None


def disconnect() -> tuple[str, bool]:
    """Take our entry out of each of OpenCode's files. One that cannot be read does not keep the other."""
    changed, notes, done, failed = False, [], [], []
    with lock():
        ledger = _ledger()
        # First, while nothing has changed: a record left behind would put the entry back later.
        suspension.forget()
        for path in files():
            try:
                did, kept = _remove(path, _made(ledger, path))
            except ClientError as exc:
                failed.append(exc)  # still claimed, for the next Disconnect or the uninstaller
                continue
            changed |= did
            if did:
                done.append(path)
            if kept:
                notes.append(kept)
            ledger.drop(path)
        _save(ledger)
    if failed:
        removed = "".join(f"Removed dos-win-mcp from {path}. " for path in done)
        raise ClientError(
            removed + " ".join(exc.message for exc in failed)
            + f" If that file has a {SERVER_NAME} server, remove it there: OpenCode starts it until then.",
            failed[0].code,
        )
    if notes:
        return " ".join(notes), changed
    if not changed:
        return f"dos-win-mcp was not registered with {NAME}.", False
    return f"Removed dos-win-mcp from {NAME}. {RESTART}", True


def uninstall() -> list[str]:
    """Remove our entry from every OpenCode file we registered in, and the current ones."""
    issues: list[str] = []
    try:
        with lock():
            ledger = _ledger()
            paths = [claim.path for claim in ledger.claims]
            paths += [path for path in files() if not ledger.claim(path)]
            for path in paths:
                try:
                    _, kept = _remove(path, _made(ledger, path))
                    if kept and ledger.claim(path):
                        issues.append(f"OpenCode. {kept}")
                except ClientError as exc:
                    issues.append(f"OpenCode. {exc.message} Remove the {SERVER_NAME} server from that file.")
                except OSError:
                    issues.append(f"OpenCode. Could not update {path}. Remove the {SERVER_NAME} server from it.")
                else:
                    ledger.drop(path)
            _save(ledger)
            suspension.forget()
    except ClientError as exc:
        issues.append(exc.message)
    return issues


# --- Out of the way while setup runs ----------------------------------------------------


def _registered_in(ledger: Ledger) -> list[Path]:
    """The files we registered in, wherever OpenCode's folder was then, and the current ones."""
    return [claim.path for claim in ledger.claims] + [path for path in files() if not ledger.claim(path)]


def _holding(paths: list[Path]) -> tuple[list[tuple[OpenCodeConfig, bytes]], list[ClientError]]:
    """Each of *paths* that has our entry, with the file as it is without it; and what could not be read."""
    plans, issues = [], []
    for path in paths:
        try:
            config = OpenCodeConfig(path)
            if _ours(config.entry):
                plans.append((config, config.edit(None)))
        except ClientError as exc:
            issues.append(ClientError(
                f"{exc.message} If that file has a {SERVER_NAME} server, remove it there.", exc.code))
    return plans, issues


def suspend() -> tuple[list[Path], list[ClientError]]:
    """Take our entry out of OpenCode's files so its background server closes the relay.

    Returns the files changed and what could not be done. :func:`resume` puts each entry back.
    An entry named like ours that starts something else is not ours and stays. The ledger and
    the backup kept by Connect stay too: the registration is only out of the way.

    Setup runs this on every upgrade and uninstall, for people who never had OpenCode too. So it
    first looks without the lock, and where no file has our entry it is done: no lock is taken
    and no record read, and a ledger that cannot be read only means the files of OpenCode's
    present folder are the ones looked at.
    """
    done: list[Path] = []
    try:
        paths, unread = _registered_in(_ledger()), None
    except ClientError as exc:
        paths, unread = files(), exc
    plans, issues = _holding(paths)
    if not plans:
        # The ledger may have named a file in another folder: say so, in case the relay stays open.
        return done, issues + ([unread] if unread else [])
    with lock():
        pending = suspension.Pending()
        plans, issues = _holding(paths)  # again: no other dos-win-mcp process is writing now
        # Recorded before the files change, so a file is never without both its entry and its record.
        for config, content in plans:
            pending.add(suspension.Suspended.taken(
                config.path, config.original or b"", content, config.entry, config.source()))
        pending.save()
        for config, content in plans:
            try:
                client_config.write(config.path, config.original, content, backup=False)
            except ClientError as exc:
                issues.append(exc)
                pending.drop(config.path)
            else:
                done.append(config.path)
        pending.save()
    return done, issues


def _put_back(record: suspension.Suspended) -> bool:
    """Put one entry back; ``False`` when the file has a server of that name again already."""
    current = client_config.read(record.path)
    whole = record.restored(current)
    if whole is None:
        # The file changed since: the entry goes back after the servers there now, in the characters
        # it was written in. Should those not read as the entry any more, its value is written.
        config = OpenCodeConfig(record.path)
        if config.entry is not MISSING:
            return False
        current = config.original
        if record.text is not None:
            with suppress(ClientError):
                whole = config.edit(record.entry, (record.text, record.indent))
        if whole is None:
            whole = config.edit(record.entry)
    client_config.write(record.path, current, whole, backup=False)
    return True


def _reinstate() -> bool:
    """For Connect, under the lock: put back what is on record. Whether a file changed.

    A file OpenCode reads now must take its entry back, or Connect stops: it would otherwise write
    a plain entry over the keys the person had. A file from a folder OpenCode has left is tried and
    then let go, since Connect settles the registration either way. A record that cannot be read
    puts nothing back; the caller removes it once the entry is written.
    """
    try:
        pending = suspension.Pending()
    except ClientError:
        return False
    changed = False
    try:
        for record in list(pending.records):
            try:
                changed |= _put_back(record)
            except (ClientError, OSError) as exc:
                if any(suspension.same(record.path, path) for path in files()):
                    raise exc if isinstance(exc, ClientError) else ClientError(
                        f"Could not update {record.path}.") from exc
            pending.drop(record.path)
    finally:
        with suppress(ClientError):
            pending.save()
    return changed


def resume() -> tuple[list[Path], list[ClientError]]:
    """Put back every entry :func:`suspend` took out. Returns the files changed and what failed.

    A file nobody changed in between is byte for byte what it was. An entry that could not be
    put back stays on record for the next attempt. With nothing on record there is nothing to
    do, and neither the lock nor a ledger is touched: setup runs this after every install.
    """
    done: list[Path] = []
    issues: list[ClientError] = []
    if not suspension.waiting():
        return done, issues
    with lock():
        pending = suspension.Pending()
        for record in list(pending.records):
            try:
                if _put_back(record):
                    done.append(record.path)
            except ClientError as exc:
                issues.append(exc)
            except OSError:
                issues.append(ClientError(f"Could not update {record.path}."))
            else:
                pending.drop(record.path)
        pending.save()
    return done, issues
