"""The control interface on the service's own port: live state, recent activity, pause, cancel and shutdown.

Every request needs the bearer token that the service writes to `control-<port>.token` when it starts.
A request with an Origin header, or for a host other than 127.0.0.1 or localhost on the service's port,
is refused, so a web page cannot reach it.
"""
from __future__ import annotations

import contextvars
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque

from . import __version__
from .paths import token_path

PREFIX = "/control/v1/"
PATH = PREFIX + "{name}"
ACTIVITY_SIZE = 200
PRESENCE_SECONDS = 300
PAUSED_MESSAGE = ("The user paused dos-win-mcp, so this call was not run and nothing was sent to Windows. "
                  "Ask the user to resume it from the dos-win-mcp tray icon, then try again.")
CANCELLED_MESSAGE = "The user stopped this run from dos-win-mcp."
# Our own probes and the relay's own handshake, which are not agents.
INTERNAL_CLIENTS = frozenset({"dos-win-mcp-launcher", "dos-win-mcp-cli", "dos-win-mcp-attach"})
# The `_meta` key with which `attach` names the app it relays for.
CLIENT_META = "dos-win-mcp/client"

# The client of the request being handled, set by the server's middleware.
current_client: contextvars.ContextVar[tuple[str, str] | None] = contextvars.ContextVar(
    "dos_win_mcp_client", default=None)

_ACTIONS = frozenset({"click", "double_click", "right_click", "middle_click", "hover", "scroll", "set_text",
                      "type", "key", "select", "toggle", "expand", "collapse", "invoke", "focus"})
_UNTILS = frozenset({"settled", "changed", "window", "closed", "text", "gone"})


def _title(value, limit=80):
    text = re.sub(r"[\x00-\x1f\x7f]+", " ", str(value)).strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def summarize(tool, arguments, data=None):
    """Describe a call by its tool, kind of action and window title.

    Never includes text an agent typed, keys, script source, arguments of a script, or image data.
    """
    arguments = arguments or {}
    parts = []
    if tool == "observe":
        parts.append("look" if arguments.get("window") else "list windows")
    elif tool == "act":
        steps = arguments.get("steps")
        if isinstance(steps, list) and steps:
            kinds = [step.get("action") for step in steps if isinstance(step, dict)]
            parts.append(f"{len(steps)} steps: " + ", ".join(kind for kind in kinds if kind in _ACTIONS))
        elif arguments.get("action") in _ACTIONS:
            parts.append(arguments["action"])
        else:
            parts.append("act")
    elif tool == "wait":
        until = arguments.get("until") or "settled"
        parts.append(f"wait until {until}" if until in _UNTILS else "wait")
    elif tool == "execute_script":
        parts.append("script")
    else:
        parts.append("call")
    window = data.get("window") if isinstance(data, dict) and tool != "execute_script" else None
    if isinstance(window, dict) and window.get("title"):
        parts.append(f'window "{_title(window["title"])}"')
    return ", ".join(parts)


def _elevated():
    if sys.platform != "win32":
        return hasattr(os, "geteuid") and os.geteuid() == 0
    import ctypes

    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except OSError:
        return False


def _user():
    if sys.platform == "win32":
        import ctypes

        size = ctypes.c_ulong(512)
        buffer = ctypes.create_unicode_buffer(size.value)
        try:
            if ctypes.windll.secur32.GetUserNameExW(2, buffer, ctypes.byref(size)):  # NameSamCompatible
                return buffer.value
        except OSError:
            pass
        return f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"
    import getpass

    return getpass.getuser()


class Control:
    """Live state shared by the MCP tools and the control routes."""

    def __init__(self, port, runtime=None, *, token=None, clock=time.time):
        self.port = port
        self.runtime = runtime
        self.token = token or secrets.token_urlsafe(32)
        self.clock = clock
        self.started_at = clock()
        self.pid = os.getpid()
        self.paused = False
        self.elevated = _elevated()
        self.user = _user()
        self.shutdown = None  # Set by the server: a callable that stops it.
        self._lock = threading.Lock()
        self._clients = {}
        self._events = deque(maxlen=ACTIVITY_SIZE)
        self._seq = 0  # the last event's number
        self._calls = 0  # the last call id
        self._running = {}  # call id -> the call in flight

    # Token file

    def write_token(self):
        path = token_path(self.port)
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".tmp")
        pending.write_text(self.token, encoding="ascii")
        os.replace(pending, path)
        return path

    def remove_token(self):
        path = token_path(self.port)
        try:
            if path.read_text(encoding="ascii") == self.token:
                path.unlink()
        except OSError:
            pass

    # Clients

    def seen(self, name, version=None, *, call=False):
        """Record that a client made a handshake or a heartbeat (`connected_at`), or a tool call (`last_call_at`).

        `attach` repeats its app's introduction once a minute, so `connected_at` stays recent while the app
        is open even when it makes no calls.
        """
        if not name or name in INTERNAL_CLIENTS:
            return
        name, version = str(name)[:120], str(version or "")[:60]
        now = self.clock()
        with self._lock:
            entry = self._clients.get(name)
            if entry is None:
                entry = self._clients[name] = {"client": name, "client_version": version, "connected_at": now,
                                               "last_call_at": None, "last_seen": now}
            entry["last_seen"] = now
            if version:
                entry["client_version"] = version
            if call:
                entry["last_call_at"] = now
            else:
                entry["connected_at"] = now
            if len(self._clients) > 64:
                oldest = min(self._clients.values(), key=lambda item: item["last_seen"])
                del self._clients[oldest["client"]]

    def sessions(self):
        now = self.clock()
        with self._lock:
            live = [dict(entry) for entry in self._clients.values() if now - entry["last_seen"] <= PRESENCE_SECONDS]
        return sorted(live, key=lambda entry: entry["last_seen"], reverse=True)

    # Activity

    def begin(self, tool, client):
        """Note a call that has started; returns its id for `end`.

        Calls overlap (a second agent's call is refused as busy at once while the first runs), so the
        calls in flight are kept by id, and an event takes its sequence number when it finishes: the
        activity list is then always in sequence order and `latest` never goes back.
        """
        with self._lock:
            self._calls += 1
            self._running[self._calls] = {"seq": self._calls, "tool": tool, "client": client,
                                          "started_at": self.clock()}
            return self._calls

    def end(self, call, tool, client, summary, ok):
        now = self.clock()
        with self._lock:
            started = self._running.pop(call, {}).get("started_at", now)
            self._seq += 1
            self._events.append({"seq": self._seq, "time": now, "client": client, "tool": tool, "summary": summary,
                                 "duration_ms": max(0, round((now - started) * 1000)), "ok": bool(ok)})

    def _current_call(self):
        """The call that has run longest: the one that holds the desktop. Call with the lock held."""
        return dict(min(self._running.values(), key=lambda call: call["seq"])) if self._running else None

    def activity(self, after=0, limit=50):
        with self._lock:
            events = [dict(event) for event in self._events if event["seq"] > after]
            latest = self._events[-1]["seq"] if self._events else 0
        return {"ok": True, "latest": latest, "events": events[:limit]}

    def status(self):
        with self._lock:
            current = self._current_call()
        recording = bool(self.runtime is not None and getattr(self.runtime, "recording_active", None)
                         and self.runtime.recording_active())
        return {"ok": True, "version": __version__, "port": self.port, "pid": self.pid,
                "started_at": self.started_at, "paused": self.paused, "elevated": self.elevated,
                "user": self.user, "sessions": self.sessions(), "current": current, "recording": recording}

    def cancel(self):
        """Stop the run in progress, whichever call started it."""
        with self._lock:
            current = self._current_call()
        stopped = self.runtime.cancel() if self.runtime is not None else None
        return {"ok": True, "cancelled": bool(stopped), "seq": current["seq"] if current else None}


def _error(status, code, message):
    from starlette.responses import JSONResponse

    return JSONResponse({"ok": False, "error": code, "message": message}, status_code=status)


def _integer(value, default, low, high):
    if value is None or value == "":
        return default
    number = int(value)  # ValueError reaches the caller as bad_request
    if not low <= number <= high:
        raise ValueError(value)
    return number


def endpoint(control):
    """The one Starlette endpoint behind `PATH`, for GET and POST."""
    from starlette.background import BackgroundTask
    from starlette.responses import JSONResponse

    allowed_hosts = {f"127.0.0.1:{control.port}", f"localhost:{control.port}"}
    methods = {"status": "GET", "activity": "GET", "pause": "POST", "resume": "POST", "cancel": "POST",
               "shutdown": "POST"}

    async def handle(request):
        if "origin" in request.headers:
            return _error(403, "origin_refused", "Requests from a web page are refused.")
        if request.headers.get("host", "").lower() not in allowed_hosts:
            return _error(403, "host_refused",
                          f"Only 127.0.0.1:{control.port} and localhost:{control.port} are served.")
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), control.token.encode()):
            return _error(401, "unauthorized", "Send the token from the control token file as a bearer token.")
        name = request.path_params["name"]
        if name not in methods:
            return _error(404, "not_found", f"There is no control command {name!r}.")
        if request.method != methods[name]:
            return _error(405, "method_not_allowed", f"Use {methods[name]} for {name}.")
        if name == "status":
            return JSONResponse(control.status())
        if name == "activity":
            try:
                after = _integer(request.query_params.get("after"), 0, 0, 2**62)
                limit = _integer(request.query_params.get("limit"), 50, 1, ACTIVITY_SIZE)
            except ValueError:
                return _error(400, "bad_request", f"after must be 0 or more and limit 1 to {ACTIVITY_SIZE}.")
            return JSONResponse(control.activity(after, limit))
        if name in ("pause", "resume"):
            control.paused = name == "pause"
            return JSONResponse({"ok": True, "paused": control.paused})
        if name == "cancel":
            return JSONResponse(control.cancel())
        # shutdown: answer first, then stop.
        if control.shutdown is None:
            return _error(409, "not_supported", "This service cannot be stopped from here.")
        return JSONResponse({"ok": True, "message": "dos-win-mcp is stopping."},
                            background=BackgroundTask(control.shutdown))

    return handle


class Unavailable(Exception):
    """The control interface could not be reached or refused the request."""


def request(port, name, method="GET", *, query="", timeout=3.0):
    """Call the control interface of the service on this machine, as the same user."""
    try:
        token = token_path(port).read_text(encoding="ascii").strip()
    except OSError as exc:
        raise Unavailable(f"No control token for port {port}") from exc
    url = f"http://127.0.0.1:{port}{PREFIX}{name}" + (f"?{query}" if query else "")
    call = urllib.request.Request(url, method=method, data=b"" if method == "POST" else None,
                                  headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(call, timeout=timeout) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        raise Unavailable(f"The control interface answered {exc.code}") from exc
    except (OSError, ValueError) as exc:
        raise Unavailable(str(exc)) from exc
