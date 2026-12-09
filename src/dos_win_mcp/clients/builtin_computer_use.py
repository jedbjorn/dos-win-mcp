"""The agent apps' own (built-in) computer use: read it, and turn it off where we may.

New in dos-win-mcp. What the vendors document (checked 2026-12-08):

Claude Desktop. A person turns it off in Settings > Capabilities > "Enable computer use"
(or Settings > System, under "This computer") and quits and reopens Claude
(support.claude.com/en/articles/14128542). An administrator turns it off for every
account with ``computerUseEnabled`` = DWORD 0 under ``HKLM\\SOFTWARE\\Policies\\Claude``;
while that key holds any value Claude ignores ``HKCU\\SOFTWARE\\Policies\\Claude``
(support.claude.com/en/articles/12622667). The in-app toggle is per account and not
stored in a documented file, and the policy keys need administrator rights, so we read
the policy and never write anything: ``off`` returns the steps.

ChatGPT desktop (Codex host). A person turns it off in Settings > Computer use > Control
> "Any App" (learn.chatgpt.com/docs/computer-use). An administrator forces it off with
``[features] computer_use = false`` in ``requirements.toml``. ``config.toml`` documents
``plugins."<plugin>@<marketplace>".enabled`` for plugins of a local marketplace
(learn.chatgpt.com/docs/config-file/config-reference). The computer-use plugins come from
the app's bundled marketplace, which the app declares in ``config.toml`` as
``source_type = "local"``; we find them by name at run time (any plugin whose name
contains ``computer-use``) and set ``enabled`` on them. The plugin names themselves are
not documented, so the steps for the Settings switch are returned as well.

OpenCode Desktop. It has no computer use of its own: its installed files name none, and neither
do the pages of opencode.ai/docs that were read (checked 2026-12-09). So there is nothing to
read or turn off: the state is ``off``, and ``on`` is refused.
"""

from __future__ import annotations

import sys
from importlib import import_module
from typing import Any

from . import client_config, codex_policy, locations
from .client_config import CodexConfig
from .common import MANUAL_ONLY, NEEDS_ADMIN, NOT_SUPPORTED, ClientError
from .ledger import edit_lock

PLUGIN_MARK = "computer-use"
CLAUDE_POLICY = r"SOFTWARE\Policies\Claude"
CLAUDE_VALUE = "computerUseEnabled"
CLAUDE_QUIT = "Quit Claude fully (File > Exit) and open it again."
CHATGPT_QUIT = "Quit ChatGPT fully and open it again, so it loads the change."

CLAUDE_OFF_STEPS = [
    "In Claude, open Settings > Capabilities and turn off \"Enable computer use\". "
    "If Capabilities has no Computer use section, open Settings > System and look under "
    "\"This computer\".",
    CLAUDE_QUIT,
    "To turn it off for every account on this computer instead, open a Command Prompt as "
    "administrator and run: reg add \"HKLM\\SOFTWARE\\Policies\\Claude\" /v computerUseEnabled "
    "/t REG_DWORD /d 0 /f . While that key holds any value, Claude ignores the per-user "
    "policies under HKCU\\SOFTWARE\\Policies\\Claude.",
]
CHATGPT_OFF_STEPS = [
    "In ChatGPT, select Codex, open Settings > Computer use, and under Control turn off the "
    "\"Any App\" switch.",
    CHATGPT_QUIT,
]


def _result(ok: bool, state: str, *, needs_admin: bool = False, steps: list[str] | None = None,
            message: str = "", error: str | None = None) -> dict[str, Any]:
    result: dict[str, Any] = {"ok": ok, "state": state, "needs_admin": needs_admin,
                              "manual_steps": list(steps or []), "message": message}
    if error:
        result["error"] = error
    return result


# --- Claude Desktop ---------------------------------------------------------------------


def _policy_values(root: str) -> dict[str, Any] | None:
    """Every value under ``<root>\\SOFTWARE\\Policies\\Claude``; ``None`` without the key."""
    if sys.platform != "win32":
        return None
    winreg = import_module("winreg")
    hive = getattr(winreg, root)
    try:
        with winreg.OpenKey(hive, CLAUDE_POLICY) as key:
            values = {}
            for index in range(winreg.QueryInfoKey(key)[1]):
                name, value, _ = winreg.EnumValue(key, index)
                values[name] = value
            return values
    except OSError:
        return None


def claude_policy_off() -> bool:
    """Whether a policy turns Claude Desktop's computer use off on this computer."""
    machine = _policy_values("HKEY_LOCAL_MACHINE")
    values = machine if machine else (_policy_values("HKEY_CURRENT_USER") or {})
    value = values.get(CLAUDE_VALUE)
    return value in (0, "0") or (isinstance(value, str) and value.strip().lower() == "false")


def _claude_desktop(action: str) -> dict[str, Any]:
    off = claude_policy_off()
    state = "off" if off else "unknown"
    if action == "status":
        return _result(True, state)
    if action == "off":
        if off:
            return _result(True, "off", message="A policy on this computer turns it off.")
        return _result(False, state, needs_admin=True, steps=CLAUDE_OFF_STEPS, error=NEEDS_ADMIN,
                       message="Turn it off in Claude's settings; dos-win-mcp changes nothing.")
    if off:
        return _result(False, "off", needs_admin=True, error=NEEDS_ADMIN, steps=[
            "A policy on this computer turns it off. To remove it, open a Command Prompt as "
            "administrator and run: reg delete \"HKLM\\SOFTWARE\\Policies\\Claude\" /v "
            "computerUseEnabled /f",
            "In Claude, open Settings > Capabilities (or Settings > System) and turn on "
            "\"Enable computer use\".",
            CLAUDE_QUIT,
        ], message="An administrator policy turns it off.")
    return _result(False, state, error=MANUAL_ONLY, steps=[
        "In Claude, open Settings > Capabilities (or Settings > System, under \"This computer\") "
        "and turn on \"Enable computer use\".",
    ], message="Turn it on in Claude's settings.")


# --- ChatGPT desktop / Codex --------------------------------------------------------------


def _local_marketplaces(config: CodexConfig) -> set[str]:
    markets = config.parsed.get("marketplaces", {})
    if not isinstance(markets, dict):
        return set()
    return {name for name, table in markets.items()
            if isinstance(table, dict) and table.get("source_type") == "local"}


def codex_plugins(config: CodexConfig) -> dict[str, Any]:
    """Computer-use plugin ids (``name@marketplace``) and their ``enabled`` (``None`` unset)."""
    found: dict[str, Any] = {}
    for key, table in config.plugins().items():
        name = key.split("@", 1)[0]
        if "@" in key and PLUGIN_MARK in name:
            found[key] = table.get("enabled") if isinstance(table, dict) else None
    cache = locations.codex_home() / "plugins" / "cache"
    for market in sorted(_local_marketplaces(config)):
        folder = cache / market
        if folder.is_dir():
            for plugin in sorted(p.name for p in folder.iterdir() if p.is_dir()):
                if PLUGIN_MARK in plugin:
                    found.setdefault(f"{plugin}@{market}", None)
    return found


def _codex_state(plugins: dict[str, Any]) -> str:
    values = list(plugins.values())
    if values and all(value is False for value in values):
        return "off"
    if any(value is True for value in values):
        return "on"
    return "unknown"


def _codex(action: str) -> dict[str, Any]:
    if codex_policy.computer_use_forced_off():
        if action == "on":
            return _result(False, "off", needs_admin=True, error=NEEDS_ADMIN, steps=[
                "Your administrator turns computer use off in Codex's requirements.toml "
                "([features] computer_use = false). Ask them to change it.",
            ], message="An administrator policy turns it off.")
        return _result(True, "off", message="An administrator policy turns it off.")
    path = locations.codex_config()
    config = CodexConfig(path)
    plugins = codex_plugins(config)
    state = _codex_state(plugins)
    if action == "status":
        return _result(True, state)
    wanted = action == "on"
    if not plugins:
        steps = CHATGPT_OFF_STEPS if not wanted else [
            "In ChatGPT, select Codex, open Settings > Computer use, and under Control install "
            "or turn on \"Any App\".",
        ]
        return _result(False, state, steps=steps, error=MANUAL_ONLY,
                       message="ChatGPT's computer-use plugin was not found in its settings.")
    if state == action:
        return _result(True, state, message=f"Computer use is already {action}.")
    if codex_policy.managed_file(path):
        return _result(False, state, needs_admin=True, error=NEEDS_ADMIN, steps=CHATGPT_OFF_STEPS,
                       message=f"{path} is managed by your administrator.")
    with edit_lock():
        config = CodexConfig(path)
        content = None
        for plugin in codex_plugins(config):
            content = config.set_plugin_enabled(plugin, wanted)
        if content is not None:
            # As every other change to a client's settings: keep the previous file (Disconnect removes it).
            client_config.write(path, config.original, content, backup=True)
    steps = [CHATGPT_QUIT, "Check Settings > Computer use: the \"Any App\" switch should be "
             + ("on." if wanted else "off.")]
    return _result(True, action, steps=steps,
                   message=f"Turned computer use {action} in {path}. {CHATGPT_QUIT}")


# --- Claude Code and other clients -------------------------------------------------------


def _claude_code(action: str) -> dict[str, Any]:
    if sys.platform == "darwin":
        if action == "status":
            return _result(True, "unknown")
        return _result(False, "unknown", error=MANUAL_ONLY, steps=[
            "In a Claude Code session, run /mcp, select computer-use, and choose "
            + ("Disable." if action == "off" else "Enable."),
        ])
    # Claude Code's own computer use runs on macOS only; on Windows it is Claude Desktop's.
    if action == "on":
        return _result(False, "off", error=NOT_SUPPORTED, message=(
            "Claude Code has computer use on macOS only. On Windows, Claude Desktop provides it."))
    return _result(True, "off", message="Claude Code has no computer use on this system.")


def _opencode(action: str) -> dict[str, Any]:
    if action == "on":
        return _result(False, "off", error=NOT_SUPPORTED,
                       message="OpenCode Desktop has no computer use of its own.")
    return _result(True, "off", message="OpenCode Desktop has no computer use of its own.")


def computer_use(client_id: str, action: str) -> dict[str, Any]:
    try:
        if client_id == "claude-desktop":
            return _claude_desktop(action)
        if client_id in ("chatgpt-desktop", "codex-cli"):
            return _codex(action)
        if client_id == "claude-code":
            return _claude_code(action)
        if client_id == "opencode-desktop":
            return _opencode(action)
        if action == "status":
            return _result(True, "unknown")
        return _result(False, "unknown", error=MANUAL_ONLY, steps=[
            "dos-win-mcp cannot change another client's built-in computer use. "
            "Use that client's own settings.",
        ])
    except ClientError as exc:
        return _result(False, "unknown", message=exc.message, error=exc.code)


def state(client_id: str) -> str:
    return str(computer_use(client_id, "status")["state"])
