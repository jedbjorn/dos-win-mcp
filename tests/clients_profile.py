# Adapted from a sister project by the same owner (standins and desktop_profile).
"""A stand-in Windows profile for the client registry tests.

Every client location is a folder under ``tmp_path`` (``LOCALAPPDATA``, ``APPDATA``,
``CLAUDE_CONFIG_DIR``, ``CODEX_HOME``, ``HOME``) and ``PATH`` is an empty folder, so no real
profile is read or written and no real ``claude`` or ``codex`` runs. Which OpenCode desktop
installs Windows lists is ``profile.opencode``, a list of version strings.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from dos_win_mcp.clients import builtin_computer_use, locations

FAKE_CLI = Path(__file__).with_name("clients_fake_cli.py")


class Profile:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.root = root
        self.monkeypatch = monkeypatch
        self.chatgpt = False
        self.opencode: list[str] = []
        monkeypatch.setattr(locations, "chatgpt_installed", lambda: self.chatgpt)
        monkeypatch.setattr(locations, "opencode_desktop_versions", lambda: list(self.opencode))
        monkeypatch.setattr(locations, "codex_requirements", lambda: None)
        monkeypatch.setattr(builtin_computer_use, "_policy_values", lambda root: None)

    def path(self, key: str) -> Path:
        return self.root / key.lower()

    @property
    def codex_config(self) -> Path:
        return self.path("CODEX_HOME") / "config.toml"

    @property
    def opencode_dir(self) -> Path:
        return locations.opencode_config_dir()

    @property
    def state(self) -> Path:
        return self.path("LOCALAPPDATA") / "dos-win-mcp"

    def store_folder(self) -> Path:
        folder = self.path("LOCALAPPDATA") / "Claude-Data" / "claude_pzs8sxrjxfjjc"
        folder.mkdir(parents=True)
        return folder

    def classic_folder(self) -> Path:
        folder = self.path("APPDATA") / "Claude"
        folder.mkdir(parents=True)
        return folder

    def program(self, name: str, script: Path | None = None) -> None:
        """Put *name* on PATH: the stand-in CLI, or a program that does nothing."""
        target = f'"{sys.executable}" "{script}"' if script else f'"{sys.executable}" -c ""'
        if os.name == "nt":
            (self.path("PATH") / f"{name}.cmd").write_text(f"@{target} %*\n")
        else:
            program = self.path("PATH") / name
            program.write_text(f'#!/bin/sh\nexec {target} "$@"\n')
            program.chmod(0o700)

    def calls(self) -> list[list[str]]:
        log = self.path("CLAUDE_CONFIG_DIR") / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def files_holding_registration(self) -> list[Path]:
        """Every file in the client folders and our state folder that still names us."""
        found = []
        for key in ("LOCALAPPDATA", "APPDATA", "CODEX_HOME", "CLAUDE_CONFIG_DIR", "HOME", "USERPROFILE"):
            for file in self.path(key).rglob("*"):
                if file.is_file() and file.name != "calls.jsonl" and b"dos_win_mcp" in file.read_bytes():
                    found.append(file)
        return found


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Profile:
    for key in ("LOCALAPPDATA", "APPDATA", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "HOME",
                "USERPROFILE", "PROGRAMDATA", "PATH"):
        folder = tmp_path / key.lower()
        folder.mkdir()
        monkeypatch.setenv(key, str(folder))
    for key in ("XDG_CONFIG_HOME", "OPENCODE_CONFIG_DIR"):  # OpenCode's folder is under the stand-in home
        monkeypatch.delenv(key, raising=False)
    from dos_win_mcp.clients import common

    monkeypatch.setattr(common, "_port", None)  # The CLI's --port; each test starts on the default.
    return Profile(tmp_path, monkeypatch)


def read_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text("utf-8"))
    return data
