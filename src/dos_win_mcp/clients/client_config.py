# Adapted from a sister project by the same owner (guarded writes and lossless TOML edits).
"""Lossless edits to one local MCP registration and guarded configuration writes.

Backups: a write that adds or changes our entry keeps the file as it was just before,
in ``<file>.dos-win-mcp.bak``. A write that removes our entry keeps no copy, and
:func:`remove_backup` deletes the earlier one, so after Disconnect no file of ours still
holds the registration. (The sister project copied the file before every write, removal
included, so its ``.bak`` files kept the entry after Unregister.)
"""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any
from uuid import uuid4

import tomlkit
from tomlkit.container import OutOfOrderTableProxy
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import InlineTable, Table

from .common import SERVER_NAME, UNREADABLE, ClientError, toml_loads

MISSING = object()
BACKUP = ".dos-win-mcp.bak"
_TABLES = (Table, InlineTable, OutOfOrderTableProxy)


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + BACKUP)


def _recovery_path(path: Path) -> Path:
    return path.with_name(f"{path.name}.dos-win-mcp-recovery-{uuid4().hex}")


def read(path: Path) -> bytes | None:
    try:
        if path.is_symlink():
            raise ClientError(f"{path} is a link. Open the client's settings to edit its target.")
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ClientError(
            f"Could not read {path}. Check access and close the client before retrying."
        ) from exc


def _stage(path: Path, content: bytes) -> Path:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        except OSError:
            handle.close()
            temporary.unlink(missing_ok=True)
            raise
    return temporary


def _replace_windows(path: Path, temporary: Path, saved: Path) -> None:
    if sys.platform == "win32":
        from ctypes import wintypes

        replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
        replace.argtypes = [
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        replace.restype = wintypes.BOOL
        if not replace(str(path), str(temporary), str(saved), 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())


def _windows_update(path: Path, temporary: Path, before: bytes, after: bytes, backup: bool) -> None:
    # Preserve the actual file being replaced, including its ACLs. If a client saves
    # after the final comparison in write(), the displaced file contains its edit.
    recovery = _recovery_path(path)
    try:
        _replace_windows(path, temporary, recovery)
    except OSError as exc:
        if recovery.is_file():
            # ReplaceFile can move the original aside before discovering that it
            # cannot move the replacement. Restore the name without overwriting it.
            with suppress(OSError):
                os.link(recovery, path)
            raise ClientError(f"Could not update {path}. The original is saved at {recovery}.") from exc
        raise
    if read(recovery) != before:
        if read(path) == after:
            displaced = _recovery_path(path)
            with suppress(OSError):
                _replace_windows(path, recovery, displaced)
                if read(displaced) == after:
                    displaced.unlink()
                else:
                    recovery = displaced
        found = f" The concurrent copy is saved at {recovery}." if recovery.exists() else ""
        raise ClientError(f"{path} changed while registering. Close the client and retry.{found}")
    with suppress(OSError):
        if backup:
            recovery.replace(backup_path(path))
        else:
            recovery.unlink()


def write(path: Path, before: bytes | None, after: bytes, *, backup: bool = True) -> None:
    """Replace *path*'s content *before* with *after*, refusing if someone else changed it.

    *backup* keeps *before* in :func:`backup_path`. Pass ``False`` when the write
    removes our entry, so no copy of the registration is left behind.
    """
    if before == after:
        return
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = _stage(path, after)
        if read(path) != before:
            raise ClientError(f"{path} changed while registering. Close the client and retry.")
        if before is None:
            # Create without replacing a file another process just wrote.
            os.link(temporary, path)
        elif os.name == "nt":
            _windows_update(path, temporary, before, after, backup)
        else:
            if backup:
                saved = _stage(path, before)
                try:
                    saved.replace(backup_path(path))
                finally:
                    saved.unlink(missing_ok=True)
            if read(path) != before:
                raise ClientError(f"{path} changed while registering. Close the client and retry.")
            temporary.replace(path)
    except FileExistsError as exc:
        raise ClientError(f"{path} changed while registering. Close the client and retry.") from exc
    except OSError as exc:
        raise ClientError(
            f"Could not update {path}. Close the client and check file access before retrying."
        ) from exc
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def remove_backup(path: Path) -> None:
    """Delete the copy an earlier Connect kept beside *path*; it may hold our entry."""
    with suppress(FileNotFoundError):
        backup_path(path).unlink()


class CodexConfig:
    """``config.toml`` of the Codex host, edited with tomlkit so comments and order stay."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.original = read(path)
        try:
            text = (self.original or b"").decode("utf-8-sig")
            self.document = tomlkit.parse(text)
            # Reject nonstandard TOML that the client may interpret differently.
            self.parsed = toml_loads(text)
            servers = self.document.get("mcp_servers")
            if servers is not None and not isinstance(servers, _TABLES):
                raise ValueError("mcp_servers must be a table")
            plugins = self.document.get("plugins")
            if plugins is not None and not isinstance(plugins, _TABLES):
                raise ValueError("plugins must be a table")
            self.servers = servers
            self.entry = self.parsed.get("mcp_servers", {}).get(SERVER_NAME, MISSING)
        except (ValueError, TOMLKitError, RecursionError, UnicodeDecodeError) as exc:
            raise ClientError(
                f"Could not read MCP settings in {path}. Correct the TOML and retry.",
                UNREADABLE,
                snippet=True,
            ) from exc

    def edit(self, entry: dict[str, Any] | None) -> bytes:
        """The file with our server set to *entry*, or removed when ``None``."""
        if entry is None:
            assert self.servers is not None
            del self.servers[SERVER_NAME]
        else:
            if self.servers is None:
                self.servers = tomlkit.table(is_super_table=True)
                self.document["mcp_servers"] = self.servers
            self.servers[SERVER_NAME] = entry
        return self._encode()

    def plugins(self) -> dict[str, Any]:
        value = self.parsed.get("plugins", {})
        return value if isinstance(value, dict) else {}

    def set_plugin_enabled(self, plugin: str, enabled: bool) -> bytes:
        """The file with ``[plugins."<plugin>"] enabled`` set, every other key kept."""
        plugins = self.document.get("plugins")
        if plugins is None:
            plugins = tomlkit.table(is_super_table=True)
            self.document["plugins"] = plugins
        table = plugins.get(plugin)
        if table is None:
            table = tomlkit.table()
            plugins[plugin] = table
        table["enabled"] = enabled
        return self._encode()

    def _encode(self) -> bytes:
        updated = self.document.as_string().encode("utf-8")
        if self.original and self.original.startswith(b"\xef\xbb\xbf"):
            updated = b"\xef\xbb\xbf" + updated
        return updated
