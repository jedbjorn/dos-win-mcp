# Adapted from render-it: src/render_it/presence.py (RECENT_SECONDS) and registration.py (claude_connected).
"""Whether a client is connected: an MCP handshake from one of its names in the last 300 s.

The registry does not import the server. It is given a function returning client name
-> last seen (Unix time). :func:`from_service` is that function for the CLI: it asks the
running service's control interface and returns ``{}`` when no service answers.
"""

from __future__ import annotations

import json
import time
import urllib.request
from collections.abc import Callable

from .common import state_dir

RECENT_SECONDS = 300
Presence = Callable[[], dict[str, float]]


def recent_names(presence: Presence | None, now: float | None = None) -> list[str]:
    """Names seen within :data:`RECENT_SECONDS`; none without a presence function."""
    if presence is None:
        return []
    try:
        seen = presence() or {}
    except Exception:  # noqa: BLE001 - presence is advisory; a failure means not connected
        return []
    now = time.time() if now is None else now
    return [
        name
        for name, when in seen.items()
        if isinstance(name, str) and isinstance(when, (int, float)) and now - when <= RECENT_SECONDS
    ]


def from_service(port: int = 8765, timeout: float = 2.0) -> dict[str, float]:
    """Client name -> last seen, from ``GET /control/v1/status`` of the service on *port*."""
    try:
        token = (state_dir() / f"control-{port}.token").read_text(encoding="utf-8").strip()
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/control/v1/status",
            headers={"Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - loopback
            status = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    seen: dict[str, float] = {}
    for session in status.get("sessions") or []:
        if not isinstance(session, dict) or not isinstance(session.get("client"), str):
            continue
        times = [t for t in (session.get("connected_at"), session.get("last_call_at"))
                 if isinstance(t, (int, float))]
        if times:
            name = session["client"]
            seen[name] = max(seen.get(name, 0.0), *times)
    return seen
