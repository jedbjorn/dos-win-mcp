"""Interactive desktop service and SSH stdio entry point."""
from __future__ import annotations

import asyncio
import base64
import json
import socket
import sys
from collections.abc import Mapping
from contextlib import asynccontextmanager
from importlib.resources import files
from typing import Literal

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.types import CallToolResult, ImageContent, Implementation, TextContent
from pydantic import BaseModel, ConfigDict

from . import __version__
from .control import CLIENT_META, PAUSED_MESSAGE, Control, current_client, endpoint, summarize
from .control import PATH as CONTROL_PATH
from .runtime import Runtime

Action = Literal["click", "double_click", "right_click", "middle_click", "hover", "scroll", "set_text",
                 "type", "key", "select", "toggle", "expand", "collapse", "invoke", "focus"]


class Step(BaseModel):
    """One step of an act call."""
    model_config = ConfigDict(extra="forbid")
    action: Action
    mark: int | None = None
    x: int | None = None
    y: int | None = None
    text: str | None = None
    keys: list[str] | None = None
    amount: int | None = None
    horizontal: bool = False
    until: Literal["settled", "changed"] | None = None


LOOK = """\
result = win.{verb}(**args)
emit.data(result.data)
if result.frame is not None:
    emit.image(result.frame)
"""
FAILED = {"failed", "timed_out", "unavailable", "cancelled"}
API = "winmcp://reference/api"
RUN = "winmcp://runs/{run_id}"
VIDEO = "winmcp://recordings/{recording_id}"
# How long `attach` waits for the service to come up. A first start can compile every module.
ATTACH_START_SECONDS = 90
HEARTBEAT_SECONDS = 60


def _say(message):
    if sys.stderr is not None:  # pythonw may have no stderr
        print(message, file=sys.stderr, flush=True)


def _ensure_desktop_service(port):
    """Start the service through the same code path as `dos-win-mcp service start`, unless it is listening."""
    if sys.platform != "win32":
        return

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return
    except (ConnectionRefusedError, TimeoutError):
        pass
    except OSError as exc:
        raise RuntimeError(f"The desktop service check on port {port} failed with {exc}") from exc

    from .service import Service, ServiceError

    try:
        status = Service.for_windows(port).start(timeout=ATTACH_START_SECONDS)
    except ServiceError as exc:
        raise RuntimeError(f"Desktop startup failed on port {port}: {exc.message}") from exc
    _say(f"Desktop MCP is ready at http://127.0.0.1:{port}/mcp. Task '{status['task']}'. Log '{status['log']}'.")


@asynccontextmanager
async def connect(port, client_info=None):
    async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as streams:
        async with ClientSession(*streams[:2], client_info=client_info or Implementation(
                name="dos-win-mcp-attach", version=__version__)) as session:
            await session.initialize()
            yield session


# Where an app names itself on every request of MCP revision 2026-07-28, which has no handshake.
ENVELOPE_CLIENT = "io.modelcontextprotocol/clientInfo"


def _client_from(ctx):
    """(name, version) of the app behind a request: its handshake, the relay's stamp, or the 2026 envelope."""
    params = ctx.params if isinstance(ctx.params, Mapping) else {}
    if ctx.method == "initialize":
        info = params.get("clientInfo")
    else:
        meta = params.get("_meta")
        info = None
        if isinstance(meta, Mapping):
            # The relay's stamp names the app behind it; the envelope alone names whoever sent the request.
            info = meta.get(CLIENT_META)
            if not isinstance(info, Mapping):
                info = meta.get(ENVELOPE_CLIENT)
        if not isinstance(info, Mapping):
            known = getattr(getattr(ctx, "session", None), "client_params", None)
            info = known.client_info.model_dump() if known is not None else None
    if isinstance(info, Mapping) and isinstance(info.get("name"), str) and info["name"]:
        version = info.get("version")
        return info["name"], version if isinstance(version, str) else ""
    return None


def _add_middleware(mcp, middleware):
    """Add `middleware` to the SDK's request chain, which the SDK marks provisional.

    Without a usable chain the service still starts and serves every tool; it only cannot tell
    which app made a call, so it records `unknown`.
    """
    try:
        chain = mcp.middleware
        chain.append(middleware)
    except Exception as exc:
        _say(f"dos-win-mcp: this MCP SDK has no usable middleware chain ({type(exc).__name__}: {exc}); "
             "the service will show every app as 'unknown'.")
        return False
    return True


def build_server(runtime, port=8765, control=None):
    """The MCP server: run calls on this desktop (`runtime`), or relay them to the service on `port`.

    `control`, in the service, receives the activity record and adds the control interface's routes.
    """
    kept = {}
    known = anyio.Event()  # Set when the relayed app has introduced itself.

    def stamp():
        """The relayed app's name and version, for the service to see."""
        client = kept.get("client")
        return {CLIENT_META: client} if client else None

    async def stamped(method, *args):
        """Call a session method with the stamp as `meta`, or without it if this SDK takes no `meta`."""
        meta = stamp()
        if meta and kept.get("meta_ok", True):
            try:
                return await method(*args, meta=meta)
            except TypeError as exc:
                # Raised while binding the arguments, before anything was sent.
                if "meta" not in str(exc):
                    raise
                kept["meta_ok"] = False
                _say(f"dos-win-mcp: this MCP SDK does not take 'meta' ({exc}); the service will show "
                     "this app as 'unknown'.")
        return await method(*args)

    @asynccontextmanager
    async def lifespan(_):
        """While relaying, keep one session to the desktop service open for every call."""
        if runtime is not None:
            yield
            return
        async with connect(port) as session:
            kept["session"] = session
            try:
                async with anyio.create_task_group() as group:
                    group.start_soon(heartbeat)
                    try:
                        yield
                    finally:
                        group.cancel_scope.cancel()
            finally:
                kept.clear()

    async def heartbeat():
        """Tell the service which app this relay serves as soon as it is known, and again every minute."""
        await known.wait()
        while kept.get("meta_ok", True):
            try:
                await relay(lambda session: stamped(session.send_ping))
            except Exception:
                pass  # The next call reconnects; the service may be restarting.
            await anyio.sleep(HEARTBEAT_SECONDS)

    async def relay(call):
        """Send a call to the desktop service over the kept session.

        A call that fails is not sent again, since its input may have arrived. The calls after it
        connect for themselves.
        """
        session = kept.get("session")
        if session is None:
            async with connect(port) as session:
                return await call(session)
        try:
            return await call(session)
        except Exception:
            kept.pop("session", None)
            raise

    mcp = MCPServer("dos-win-mcp", version=__version__, lifespan=lifespan, instructions=(
        "Use observe to see the desktop or one window, and act to do one thing to a numbered control, "
        "or several in one call with steps when you already know the next inputs. "
        "Use wait, or act with until, when something has to load, open, close or finish: the reply says "
        "whether it happened. "
        "Use execute_script with Python source for loops, bulk reads and checked workflows, "
        "e.g. emit.data(win.windows()) or emit.image(win.capture()). "
        "Read winmcp://reference/api for signatures."
    ))

    async def identify(ctx, call_next, *more, **extra):
        """Note which app sent the request: in the service for activity, in the relay to pass it on.

        The SDK marks its middleware provisional. Whatever shape a request takes, it is passed on
        unchanged; if the app cannot be read from it, the call is recorded under `unknown`.
        """
        client = None
        try:
            client = _client_from(ctx)
            method = ctx.method
            if client and runtime is None and (method == "initialize" or "client" not in kept):
                # The handshake, or without one (revision 2026-07-28) the first request that names the app.
                kept["client"] = {"name": client[0], "version": client[1]}
                known.set()
            if client and control is not None and method != "tools/call":  # A call is recorded as a call.
                control.seen(*client)
        except Exception as exc:
            if not kept.get("identify_failed"):
                kept["identify_failed"] = True
                _say(f"dos-win-mcp: could not read the app's name from a request ({type(exc).__name__}: "
                     f"{exc}); its calls are recorded as 'unknown'.")
        token = current_client.set(client)
        try:
            return await call_next(ctx, *more, **extra)
        finally:
            current_client.reset(token)

    _add_middleware(mcp, identify)
    if control is not None:
        mcp.custom_route(CONTROL_PATH, methods=["GET", "POST"])(endpoint(control))

    async def tracked(tool, arguments, call):
        """Run a tool call unless the user paused the service, and keep a private record of it."""
        if control is None:
            result, _ = await call()
            return result
        client = current_client.get()
        name = client[0] if client else "unknown"
        if client:
            control.seen(*client, call=True)
        seq = control.begin(tool, name)
        if control.paused:
            control.end(seq, tool, name, summarize(tool, arguments) + ", refused while paused", False)
            return CallToolResult(content=[TextContent(type="text", text=PAUSED_MESSAGE)], is_error=True)
        result, data, ok = None, None, False
        try:
            result, data = await call()
            ok = not result.is_error
            return result
        finally:
            control.end(seq, tool, name, summarize(tool, arguments, data), ok)

    async def look(verb, arguments, timeout_ms, run_id=None, extra_ms=0):
        """Run observe, act or wait as a journaled script and return a compact result with its image.

        `extra_ms` is added to the script's time limit, for a call that waits on the application.
        """
        arguments = {key: value for key, value in arguments.items() if value is not None}
        if runtime is None:
            return await relay(lambda session: stamped(
                session.call_tool, verb,
                {"timeout_ms": timeout_ms, **arguments, **({"run_id": run_id} if run_id else {})}))
        return await tracked(verb, arguments, lambda: run_look(verb, arguments, timeout_ms, run_id, extra_ms))

    async def run_look(verb, arguments, timeout_ms, run_id, extra_ms):
        run = await asyncio.to_thread(runtime.execute, LOOK.format(verb=verb), arguments,
                                      timeout_ms + extra_ms, run_id)
        brief = {"run_id": run["run_id"], "state": run["state"], "elapsed_ms": run["elapsed_ms"],
                 **(run["data"][0] if run["data"] else {})}
        if run.get("error"):
            brief["error"] = {key: run["error"][key] for key in ("type", "message", "details") if key in run["error"]}
        if run["state"] != "completed" and run["unverified_effect"]:
            brief["unverified_effect"] = run["unverified_effect"]
        content = [TextContent(type="text", text=json.dumps(brief, ensure_ascii=False))]
        for image in run["images"]:
            data = await asyncio.to_thread(runtime.image, image["blob_ref"])
            content.append(ImageContent(type="image", mime_type="image/png",
                                        data=base64.b64encode(data).decode("ascii")))
        return CallToolResult(content=content, is_error=run["state"] in FAILED), brief

    @mcp.resource(API, mime_type="text/markdown")
    def reference() -> str:
        return files("dos_win_mcp").joinpath("reference.md").read_text(encoding="utf-8")

    @mcp.resource(RUN, mime_type="application/json")
    async def run_result(run_id: str) -> str:
        if runtime is None:
            result = await relay(lambda session: session.read_resource(RUN.format(run_id=run_id)))
            return result.contents[0].text
        return json.dumps(await asyncio.to_thread(runtime.lookup, run_id))

    @mcp.resource(VIDEO, mime_type="video/mp4")
    async def recording_video(recording_id: str) -> bytes:
        if runtime is None:
            result = await relay(lambda session: session.read_resource(VIDEO.format(recording_id=recording_id)))
            return base64.b64decode(result.contents[0].blob, validate=True)
        return await asyncio.to_thread(runtime.video, recording_id)

    @mcp.tool(description=(
        "Execute Python once on the Windows development desktop. Globals: win, emit, args. "
        "Supply a UUID run_id to recover a disconnected call via winmcp://runs/{run_id}. "
        "Python API and examples: winmcp://reference/api."
    ))
    async def execute_script(source: str, args: dict | None = None, timeout_ms: int = 15000,
                             run_id: str | None = None) -> CallToolResult:
        if runtime is None:
            return await relay(lambda session: stamped(session.call_tool, "execute_script", {
                "source": source, "args": args or {}, "timeout_ms": timeout_ms, "run_id": run_id,
            }))
        return await tracked("execute_script", {}, lambda: run_script(source, args, timeout_ms, run_id))

    async def run_script(source, args, timeout_ms, run_id):
        # A transport cancellation may drop this await. The worker and its journal live
        # in the interactive service until completion or the caller's deadline.
        run = await asyncio.to_thread(runtime.execute, source, args or {}, timeout_ms, run_id)
        content = [TextContent(type="text", text=json.dumps(run, ensure_ascii=False))]
        for image in run["images"]:
            data = await asyncio.to_thread(runtime.image, image["blob_ref"])
            content.append(ImageContent(type="image", mime_type="image/png",
                                        data=base64.b64encode(data).decode("ascii")))
        return CallToolResult(content=content, is_error=run["state"] in FAILED), None

    @mcp.tool(description=(
        "Look at the Windows desktop. With no window: the open windows and their refs. With a window ref: "
        "the window is brought to the foreground and returned as a screenshot with its "
        "controls numbered, the same controls as text lines "
        "(number, role, name, value, state), any open dialogs and a frame_id. Pass frame_id and a number "
        "to act. The screenshot is the size a display at 100% scaling would show. To read small text, pass "
        "region, [left, top, right, bottom] in pixels of that screenshot: it comes back with every pixel "
        "of the screen. image=false returns the text only."
    ))
    async def observe(window: str | None = None, region: list[int] | None = None, image: bool | None = None,
                      marks: bool = True, limit: int = 80, roles: list[str] | None = None,
                      focus: bool = True, timeout_ms: int = 15000) -> CallToolResult:
        return await look("observe", {"window": window, "region": region, "image": image, "marks": marks,
                                      "limit": limit, "roles": roles, "focus": focus}, timeout_ms)

    @mcp.tool(description=(
        "Do one thing on the Windows desktop, then look again. Target a numbered control with frame_id and "
        "mark, or a pixel of that frame's image with x and y. key, type and focus can take a window ref "
        "instead. The window is brought to the foreground first. text is for set_text and type, keys for key "
        "(e.g. [\"Ctrl+S\"]), amount for scroll in wheel notches (negative scrolls down). The reply gives the "
        "outcome (done, changed when the frame was stale and nothing was sent, or rejected), what changed, "
        "and a new observation: of the same window, or of a dialog or window that took the foreground. "
        "To do several things in one call, pass steps in place of action: a list of {action, mark or x and y, "
        "text, keys, amount, until}, sent in order against the same frame, with one observation after the "
        "last. Use steps whenever you already know the next inputs, such as filling several fields and "
        "pressing a button, or a shortcut followed by typing in the dialog it opens: key and type steps "
        "without a target go to whichever window of the application holds the foreground by then. A step "
        "that cannot be sent, or whose own until is not met, stops the rest, and sent lists the steps that "
        "were sent. "
        "after picks the image: full, changed (only the pixels that changed), text or none. "
        "For an action that takes time, pass until: settled waits until the screen is quiet and the "
        "application responsive, changed waits for a visible effect first. The reply's wait object then "
        "says whether that was met within wait_ms, and whether anything changed."
    ))
    async def act(action: Action | None = None, steps: list[Step] | None = None,
                  frame_id: str | None = None, mark: int | None = None, x: int | None = None,
                  y: int | None = None, window: str | None = None, text: str | None = None,
                  keys: list[str] | None = None, amount: int | None = None, horizontal: bool = False,
                  after: Literal["full", "changed", "text", "none"] = "full",
                  until: Literal["settled", "changed"] | None = None, wait_ms: int = 30000,
                  run_id: str | None = None, timeout_ms: int = 15000) -> CallToolResult:
        waits = bool(until) + sum(bool(step.until) for step in steps or ())
        return await look("act", {"action": action, "frame_id": frame_id, "mark": mark, "x": x, "y": y,
                                  "steps": [step.model_dump(exclude_defaults=True) for step in steps] if steps else None,
                                  "window": window, "text": text, "keys": keys, "amount": amount,
                                  "horizontal": horizontal or None, "after": after, "until": until,
                                  "wait_ms": wait_ms if waits else None},
                          timeout_ms, run_id, extra_ms=wait_ms * waits)

    @mcp.tool(description=(
        "Wait for something to happen on the Windows desktop, then look. Returns as soon as it happens, "
        "with outcome done, or at timeout_ms with outcome timeout and wait.still saying what is still "
        "going on (unchanged, changing, not_responding, busy_cursor, no_window, window_open, text_absent, "
        "text_present). Outcome interrupted means another window, such as an error dialog, took the "
        "foreground before the condition was met. Every reply holds a new observation, and wait.changed "
        "says whether anything changed. until: settled (the screen is quiet and the application responsive), changed "
        "(something changed since frame_id, or since the call, and then settled), window (a window whose "
        "title contains title is open), closed (the window closed), text or gone (a control name "
        "containing text is present or absent). Pass the frame_id of your last observation, or a window "
        "ref. With neither, the foreground window is watched. region limits the watched pixels to "
        "[left, top, right, bottom] of the window's screenshot. Call again to keep waiting after a timeout."
    ))
    async def wait(until: Literal["settled", "changed", "window", "closed", "text", "gone"] = "settled",
                   frame_id: str | None = None, window: str | None = None, title: str | None = None,
                   text: str | None = None, region: list[int] | None = None,
                   after: Literal["full", "changed", "text", "none"] = "full", quiet_ms: int = 400,
                   timeout_ms: int = 30000) -> CallToolResult:
        return await look("wait", {"until": until, "frame_id": frame_id, "window": window, "title": title,
                                   "text": text, "region": region, "after": after, "quiet_ms": quiet_ms,
                                   "timeout_ms": timeout_ms}, timeout_ms, extra_ms=20000)

    return mcp


def attach(port):
    """Relay MCP stdio to the desktop service on `port`, starting it first if nothing listens there."""
    try:
        _ensure_desktop_service(port)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from exc
    build_server(None, port).run("stdio")


def _bind(port):
    """Take the port before anything is written, so a second service cannot replace the first one's token."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError as exc:
        sock.close()
        raise SystemExit(f"Port {port} is already in use ({exc}). Is dos-win-mcp already running?") from exc
    return sock


def http_app(mcp):
    """The service's HTTP app: `/mcp` and the control interface.

    `/mcp` accepts any port in the Host header, so a client can reach it through an SSH tunnel on
    another local port (the SDK allows `127.0.0.1:*` and `localhost:*`). Only the control interface
    insists on the service's own port.
    """
    return mcp.streamable_http_app(stateless_http=True, json_response=True, host="127.0.0.1")


def serve(port, runtime=None):
    """Serve MCP and the control interface on 127.0.0.1:`port` until stopped."""
    import uvicorn

    sock = _bind(port)
    try:
        runtime = runtime if runtime is not None else Runtime()
        try:
            control = Control(port, runtime)
            mcp = build_server(runtime, port, control)
            app = http_app(mcp)
            server = uvicorn.Server(uvicorn.Config(app, log_level=mcp.settings.log_level.lower(),
                                                   timeout_graceful_shutdown=5))

            def shutdown():
                runtime.cancel()
                server.should_exit = True

            control.shutdown = shutdown
            control.write_token()
            try:
                anyio.run(server.serve, [sock])
            finally:
                control.remove_token()
        finally:
            runtime.close()
    finally:
        sock.close()


def main():
    """The `dos-win-mcp` command. The task bootstrap of 0.2.0 imports this name, so it stays here."""
    from .cli import main as cli_main

    cli_main()


if __name__ == "__main__":
    main()
