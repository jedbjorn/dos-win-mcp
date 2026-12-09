# Adapted from a sister project by the same owner (desktop_manual).
"""Text the user can paste when we cannot, or should not, write a client's settings."""

from __future__ import annotations

import json
import subprocess

import tomlkit

from .claude import add_command
from .common import SERVER_NAME, bridge_entry
from .opencode import entry as opencode_entry


def claude_desktop() -> str:
    """The entry to add by hand to ``claude_desktop_config.json``."""
    return json.dumps({"mcpServers": {SERVER_NAME: bridge_entry()}}, indent=2)


def claude_code() -> str:
    """The command that registers dos-win-mcp with Claude Code for every folder."""
    return subprocess.list2cmdline(["claude", "mcp", *add_command(bridge_entry())])


def codex() -> str:
    """The table to add to ``%USERPROFILE%\\.codex\\config.toml``."""
    document = tomlkit.document()
    servers = tomlkit.table(is_super_table=True)
    servers[SERVER_NAME] = bridge_entry()
    document["mcp_servers"] = servers
    return tomlkit.dumps(document)


def opencode() -> str:
    """The entry to add by hand to ``%USERPROFILE%\\.config\\opencode\\opencode.json``."""
    return json.dumps({"mcp": {"servers": {SERVER_NAME: opencode_entry()}}}, indent=2)


def other() -> str:
    """A generic stdio entry for this computer, and the SSH form for an agent elsewhere."""
    local = json.dumps({"mcpServers": {SERVER_NAME: bridge_entry()}}, indent=2)
    remote = json.dumps(
        {
            "mcpServers": {
                SERVER_NAME: {
                    "command": "ssh",
                    "args": ["-T", "-o", "BatchMode=yes", "<user>@<this computer>", "dos-win-mcp attach"],
                }
            }
        },
        indent=2,
    )
    return (
        "For an MCP client on this computer, add this stdio server:\n"
        f"{local}\n\n"
        "For an MCP client on another computer, connect over SSH as the user signed in here. "
        "Replace <user>@<this computer> with your SSH login:\n"
        f"{remote}\n"
    )
