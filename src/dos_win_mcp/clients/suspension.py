"""Registrations taken out while setup replaces or removes the install, and how each goes back.

Most agent apps close our relay when they are quit, so setup asks the person to quit them.
OpenCode's background server does not: it outlives the app's window and keeps the relay, and
with it this install's Python, open. The one thing that makes it let go is our entry leaving
its settings. So setup runs ``clients suspend`` before it checks for files in use and
``clients resume`` once it has finished, failed or been cancelled.

What was taken out is kept in ``%LOCALAPPDATA%\\dos-win-mcp\\suspended-registrations.json``
until it is put back, so a setup that died half way is finished by the next one. Per file it
holds the characters that left the file and where, not the file: a settings file can hold a
person's API keys, and those stay where they were. Put back into a file nobody touched in
between, the characters make the file byte for byte what it was (both states are checked by
their SHA-256). Into a file that was edited meanwhile, the entry goes back as a value, with
every key it had; that is the caller's part, see ``opencode.resume``.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import client_config
from .common import ClientError, state_dir

RECORD = "suspended-registrations.json"
VERSION = 1


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@dataclass
class Suspended:
    """One file our entry was taken out of."""

    path: Path
    at: int  # where the files differ, in characters
    removed: str  # what the file had there
    inserted: str  # what it has there now, usually nothing
    whole: str  # SHA-256 of the file as it was
    without: str  # SHA-256 of the file as we left it
    entry: dict[str, Any]  # the entry's value, for a file that changed meanwhile

    @classmethod
    def taken(cls, path: Path, before: bytes, after: bytes, entry: dict[str, Any]) -> Suspended:
        """The record of *path* going from *before* to *after*, both UTF-8."""
        old, new = before.decode("utf-8"), after.decode("utf-8")
        start = len(os.path.commonprefix([old, new]))
        end = len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]]))
        return cls(path, start, old[start : len(old) - end], new[start : len(new) - end],
                   _digest(before), _digest(after), entry)

    def restored(self, current: bytes | None) -> bytes | None:
        """The file as it was, when *current* is the file as we left it; else ``None``."""
        if current is None or _digest(current) != self.without:
            return None
        text = current.decode("utf-8")
        whole = (text[: self.at] + self.removed + text[self.at + len(self.inserted) :]).encode("utf-8")
        return whole if _digest(whole) == self.whole else None


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


class Pending:
    """The record file. Call inside ``ledger.edit_lock``."""

    def __init__(self) -> None:
        self.path = state_dir() / RECORD
        self.original = client_config.read(self.path)
        self.records: list[Suspended] = []
        try:
            saved = json.loads(self.original) if self.original is not None else {"version": VERSION, "files": []}
            if saved["version"] != VERSION:
                raise ValueError("unknown version")
            for item in saved["files"]:
                record = Suspended(Path(item["path"]), item["at"], item["removed"], item["inserted"],
                                   item["whole"], item["without"], item["entry"])
                texts = (record.removed, record.inserted, record.whole, record.without)
                if (not record.path.is_absolute() or type(record.at) is not int or record.at < 0
                        or not all(isinstance(text, str) for text in texts)
                        or not isinstance(record.entry, dict)):
                    raise ValueError("invalid record")
                self.records.append(record)
        except (ValueError, KeyError, TypeError) as exc:
            raise ClientError(
                f"Could not read {self.path}, which says what setup took out of OpenCode's settings. "
                "Connect OpenCode again, then delete that file."
            ) from exc

    def add(self, record: Suspended) -> None:
        self.drop(record.path)
        self.records.append(record)

    def drop(self, path: Path) -> None:
        self.records = [record for record in self.records if not _same(record.path, path)]

    def save(self) -> None:
        """Write the records, or remove the file when there are none."""
        if not self.records:
            if self.original is not None:
                _delete(self.path)
                self.original = None
            return
        files = [{"path": str(r.path), "at": r.at, "removed": r.removed, "inserted": r.inserted,
                  "whole": r.whole, "without": r.without, "entry": r.entry} for r in self.records]
        content = (json.dumps({"version": VERSION, "files": files}, indent=2) + "\n").encode()
        client_config.write(self.path, self.original, content, backup=False)
        self.original = content


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise ClientError(f"Could not delete {path}. Delete it yourself.") from exc


def forget() -> None:
    """Drop every record: the person connected, disconnected or uninstalled, which settles it."""
    _delete(state_dir() / RECORD)
