"""Registrations taken out while setup replaces or removes the install, and how each goes back.

Most agent apps close our relay when they are quit, so setup asks the person to quit them.
OpenCode's background server does not: it outlives the app's window and keeps the relay, and
with it this install's Python, open. The one thing that makes it let go is our entry leaving
its settings. So setup runs ``clients suspend`` before it checks for files in use and
``clients resume`` once it has finished, failed or been cancelled.

What was taken out is kept in ``%LOCALAPPDATA%\\dos-win-mcp\\suspended-registrations.json``
until it is put back, so a setup that died half way is finished by the next one, or by Connect.
Per file it holds the characters that left the file and where, not the file: a settings file can
hold a person's API keys, and those stay where they were. A comment that stayed between two
places the entry left from (``"other": {...}, // comment`` above ours, when ours is last) is not
copied either: the record holds the comma before it and the lines after it, as two cuts.

Put back into a file nobody touched in between, the characters make the file byte for byte what
it was (both states are checked by their SHA-256). Into a file that was edited meanwhile, the
entry goes back as the characters it was written in, comments included, after the servers the
file has now; that is the caller's part, see ``opencode.resume``.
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
class Cut:
    """One place the file changed, in characters of the file as we left it."""

    at: int
    removed: str  # what the file had there
    inserted: str = ""  # what it has there instead: nothing, for every layout our edits are known to make


def _cuts(old: str, new: str) -> list[Cut]:
    """Where *old* differs from *new*, as the fewest characters that say it."""
    start = len(os.path.commonprefix([old, new]))
    end = len(os.path.commonprefix([old[start:][::-1], new[start:][::-1]]))
    removed, stayed = old[start : len(old) - end], new[start : len(new) - end]
    inside = removed.find(stayed) if stayed else -1
    if inside < 0:
        return [Cut(start, removed, stayed)]
    # The entry left from both sides of something that stayed: two cuts, and what stayed is not copied.
    cuts = [Cut(start, removed[:inside]), Cut(start + len(stayed), removed[inside + len(stayed) :])]
    return [cut for cut in cuts if cut.removed]


@dataclass
class Suspended:
    """One file our entry was taken out of."""

    path: Path
    cuts: list[Cut]  # in the order they stand in the file
    whole: str  # SHA-256 of the file as it was
    without: str  # SHA-256 of the file as we left it
    entry: dict[str, Any]  # the entry's value
    # The characters the entry was written in and the white space that started its line, for a
    # file that changed meanwhile; ``None`` when they are not known, and the value is written.
    text: str | None = None
    indent: str = ""

    @classmethod
    def taken(cls, path: Path, before: bytes, after: bytes, entry: dict[str, Any],
              source: tuple[str, str] | None = None) -> Suspended:
        """The record of *path* going from *before* to *after*, both UTF-8.

        *source* is the entry as the file wrote it: its characters and its line's indentation.
        """
        text, indent = source or (None, "")
        return cls(path, _cuts(before.decode("utf-8"), after.decode("utf-8")),
                   _digest(before), _digest(after), entry, text, indent)

    def restored(self, current: bytes | None) -> bytes | None:
        """The file as it was, when *current* is the file as we left it; else ``None``."""
        if current is None or _digest(current) != self.without:
            return None
        text = current.decode("utf-8")
        for cut in reversed(self.cuts):
            text = text[: cut.at] + cut.removed + text[cut.at + len(cut.inserted) :]
        whole = text.encode("utf-8")
        return whole if _digest(whole) == self.whole else None


def same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def waiting() -> bool:
    """Whether a record file is there at all. Without one, nothing is owed and nothing need be read."""
    return (state_dir() / RECORD).exists()


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError("invalid record")
    return value


def _offset(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid record")
    return value


class Pending:
    """The record file. Call inside ``ledger.lock``."""

    def __init__(self) -> None:
        self.path = state_dir() / RECORD
        self.original = client_config.read(self.path)
        self.records: list[Suspended] = []
        try:
            saved = json.loads(self.original) if self.original is not None else {"version": VERSION, "files": []}
            if saved["version"] != VERSION:
                raise ValueError("unknown version")
            for item in saved["files"]:
                cuts = [Cut(_offset(cut["at"]), _text(cut["removed"]), _text(cut["inserted"])) for cut in item["cuts"]]
                source = item.get("text")
                record = Suspended(Path(_text(item["path"])), cuts, _text(item["whole"]), _text(item["without"]),
                                   item["entry"], None if source is None else _text(source),
                                   _text(item.get("indent", "")))
                if not record.path.is_absolute() or not isinstance(record.entry, dict):
                    raise ValueError("invalid record")
                self.records.append(record)
        except (ValueError, KeyError, TypeError) as exc:
            # Connect removes a record it cannot read, so the sentence need not ask for that.
            raise ClientError(
                f"Could not read {self.path}, which says what setup took out of OpenCode's settings. "
                "Connect OpenCode again, and add again any keys you had put in its dos-win-mcp server."
            ) from exc

    def add(self, record: Suspended) -> None:
        self.drop(record.path)
        self.records.append(record)

    def drop(self, path: Path) -> None:
        self.records = [record for record in self.records if not same(record.path, path)]

    def save(self) -> None:
        """Write the records, or remove the file when there are none."""
        if not self.records:
            if self.original is not None:
                _delete(self.path)
                self.original = None
            return
        files = [{"path": str(r.path),
                  "cuts": [{"at": cut.at, "removed": cut.removed, "inserted": cut.inserted} for cut in r.cuts],
                  "whole": r.whole, "without": r.without, "entry": r.entry,
                  **({} if r.text is None else {"text": r.text, "indent": r.indent})} for r in self.records]
        content = (json.dumps({"version": VERSION, "files": files}, indent=2) + "\n").encode()
        client_config.write(self.path, self.original, content, backup=False)
        self.original = content


def _delete(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        raise ClientError(f"Could not delete {path}. Delete it yourself.") from exc


def forget() -> None:
    """Drop every record: the person disconnected or uninstalled, or Connect has dealt with each."""
    _delete(state_dir() / RECORD)
