# Adapted from a sister project by the same owner (Ledger, Claim, _edit_lock).
"""Which of our clients asked for the shared Codex entry, and a lock for our own writers.

The ChatGPT desktop app and the Codex CLI read the same ``config.toml``. The ledger in
``%LOCALAPPDATA%\\dos-win-mcp\\client-registrations.json`` records, per file, which of the
two asked for the entry, so disconnecting one leaves the entry for the other, and the
uninstaller still finds a file after ``CODEX_HOME`` changed. Unlike the sister project's, it keeps
no fingerprint: whether an entry is ours is decided by what it starts (``common.is_ours``).

OpenCode's files are recorded the same way, in ``opencode-registrations.json``, so the
uninstaller finds them after ``OPENCODE_CONFIG_DIR`` or ``XDG_CONFIG_HOME`` changed. They have
their own file because dos-win-mcp 0.3.0 refuses a ledger that names an owner it does not
know: one file would stop an older install, put back over this one, from managing Codex.
A record there also says whether Connect made the file (``"created": true``), so that
Disconnect can take away a file that holds nothing else instead of leaving ``{}`` behind.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

from . import client_config
from .common import BUSY, ClientError, state_dir

CODEX_OWNERS = {"chatgpt-desktop", "codex-cli"}
OPENCODE_OWNERS = {"opencode-desktop"}
CODEX_LEDGER = "client-registrations.json"
OPENCODE_LEDGER = "opencode-registrations.json"


@dataclass
class Claim:
    path: Path
    owners: set[str]
    created: bool = False  # we made the file: when our entry leaves and nothing else is in it, it goes


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


class Ledger:
    def __init__(self, name: str = CODEX_LEDGER, allowed: set[str] = CODEX_OWNERS) -> None:
        self.path = state_dir() / name
        self.original = client_config.read(self.path)
        self.claims: list[Claim] = []
        try:
            for record in json.loads(self.original if self.original is not None else "[]"):
                path, owners = Path(record["path"]), set(record["owners"])
                created = record.get("created", False)
                if not path.is_absolute() or not owners or not owners <= allowed or type(created) is not bool:
                    raise ValueError("invalid registration record")
                self.claims.append(Claim(path, owners, created))
        except (ValueError, KeyError, TypeError) as exc:
            raise ClientError(
                f"Could not read {self.path}. Use the client's settings to manage dos-win-mcp."
            ) from exc

    def claim(self, path: Path) -> Claim | None:
        return next((claim for claim in self.claims if _same(claim.path, path)), None)

    def add(self, path: Path, owner: str) -> None:
        claim = self.claim(path)
        if claim is None:
            self.claims.append(Claim(path, {owner}))
        else:
            claim.owners.add(owner)

    def drop(self, path: Path) -> None:
        self.claims = [claim for claim in self.claims if not _same(claim.path, path)]

    def save(self) -> None:
        records = [{"path": str(c.path), "owners": sorted(c.owners), **({"created": True} if c.created else {})}
                   for c in self.claims]
        content = (json.dumps(records, indent=2) + "\n").encode()
        client_config.write(self.path, self.original, content, backup=False)
        self.original = content


@contextmanager
def lock() -> Iterator[None]:
    """Serialize dos-win-mcp's own processes, with the lock released on process exit.

    Only the lock: a client that keeps its own ledger does not read Codex's, so a Codex ledger
    that cannot be read does not stop it.
    """
    path = state_dir() / "client-registrations.lock"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = path.open("a+b")
    except OSError as exc:
        raise ClientError(
            "Could not open dos-win-mcp's registration state. Check access and retry."
        ) from exc
    with handle:
        try:
            handle.seek(0)
            if os.name == "nt":
                msvcrt = import_module("msvcrt")
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl = import_module("fcntl")
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ClientError("Another registration is in progress. Try again in a moment.", BUSY) from exc
        yield


@contextmanager
def edit_lock() -> Iterator[Ledger]:
    """:func:`lock`, with the Codex ledger read under it."""
    with lock():
        yield Ledger()
