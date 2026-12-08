# Adapted from render-it: src/render_it/codex_policy.py (Codex requirements.toml MCP allowlist).
"""Read the local Codex MCP allowlist using its documented identity shapes."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import client_config, locations
from .common import POLICY, SERVER_NAME, ClientError, toml_loads


def requirements_path() -> Path | None:
    try:
        return locations.codex_requirements()
    except OSError as exc:
        raise ClientError(
            "Could not locate Codex policy. Ask your administrator to check local MCP.", POLICY
        ) from exc


def managed_file(path: Path) -> bool:
    requirements = requirements_path()
    try:
        return requirements is not None and path.resolve() == requirements.resolve()
    except (OSError, RuntimeError) as exc:
        raise ClientError(
            "Could not locate Codex policy. Ask your administrator to check local MCP.", POLICY
        ) from exc


def requirements() -> dict[str, Any]:
    """The administrator's ``requirements.toml``, or ``{}`` when there is none."""
    path = requirements_path()
    try:
        content = client_config.read(path) if path else None
        return toml_loads(content.decode("utf-8-sig")) if content is not None else {}
    except (OSError, ValueError, ClientError) as exc:
        raise ClientError(
            "Could not read Codex policy. Ask your administrator to check local MCP access.", POLICY
        ) from exc


def _regex_match(expression: str, candidate: str) -> bool:
    """Match the common ASCII subset of Codex's regex-lite syntax.

    Unknown groups, escapes, and character-class extensions stay with Codex.
    The local transport candidates are loopback URLs and fixed bridge arguments.
    """
    if not expression.isascii() or not candidate.isascii() or len(expression) > 256:
        return False

    def escape(token: re.Match[str]) -> str:
        value = token[1]
        if value == "z":
            return r"\Z"
        if value not in r"AdDsSwWbB.\+*?()|[]{}^$-":
            raise ValueError("unsupported regex escape")
        return token[0]

    try:
        # Strip escaped metacharacters before looking for differences in syntax.
        syntax = re.sub(r"\\.", "_", expression)
        if re.search(r"\(\?(?!:|i\))|\[[^\]]*(?:\[|&&|--|~~|\|\|)|[+*?}]\+", syntax):
            return False
        # Python accepts a missing lower bound in {,n}. Codex requires a
        # lower bound for every counted repetition.
        uncounted = re.sub(r"\{[0-9]{1,3}(?:,[0-9]{0,3})?\}", "", syntax)
        if "{" in uncounted or "}" in uncounted:
            return False
        pattern = re.sub(r"\\(.)", escape, expression)
        return re.fullmatch(pattern, candidate, re.ASCII) is not None
    except (ValueError, OverflowError, re.error):
        return False


def _matches(matcher: Any, candidate: str) -> bool:
    if isinstance(matcher, str):
        return bool(matcher) and matcher == candidate
    if not isinstance(matcher, dict):
        return False
    mode = matcher.get("match")
    if mode == "regex" and set(matcher) == {"match", "expression"}:
        expression = matcher["expression"]
        return (
            isinstance(expression, str) and bool(expression) and _regex_match(expression, candidate)
        )
    if set(matcher) != {"match", "value"}:
        return False
    value = matcher["value"]
    return (
        isinstance(value, str)
        and bool(value)
        and (
            (mode == "exact" and candidate == value)
            or (mode == "prefix" and candidate.startswith(value))
        )
    )


def _allowed(requirement: Any, entry: dict[str, Any]) -> bool:
    if not isinstance(requirement, dict) or set(requirement) != {"identity"}:
        return False
    identity = requirement["identity"]
    if not isinstance(identity, dict):
        return False
    if set(identity) == {"url"}:
        url = entry.get("url")
        return isinstance(url, str) and "command" not in entry and _matches(identity["url"], url)
    if set(identity) != {"command"}:
        return False
    command = entry.get("command")
    if not isinstance(command, str) or "url" in entry:
        return False
    matcher = identity["command"]
    if isinstance(matcher, str):
        return bool(matcher) and command == matcher
    if not isinstance(matcher, dict) or set(matcher) != {"executable", "args"}:
        return False
    args = entry.get("args", [])
    rules = matcher["args"]
    return (
        command == matcher["executable"]
        and isinstance(args, list)
        and isinstance(rules, list)
        and len(args) == len(rules)
        and all(
            isinstance(arg, str) and isinstance(rule, dict) and _matches(rule, arg)
            for rule, arg in zip(rules, args)
        )
    )


def check(entry: dict[str, Any]) -> None:
    managed = requirements()
    if "mcp_servers" not in managed:
        return
    servers = managed["mcp_servers"]
    if not isinstance(servers, dict) or not _allowed(servers.get(SERVER_NAME), entry):
        raise ClientError(
            "Codex policy does not allow this dos-win-mcp identity. "
            "Ask your administrator to check the MCP allowlist.",
            POLICY,
            snippet=True,
        )


def computer_use_forced_off() -> bool:
    """``[features] computer_use = false`` in the administrator's requirements."""
    features = requirements().get("features")
    return isinstance(features, dict) and features.get("computer_use") is False
