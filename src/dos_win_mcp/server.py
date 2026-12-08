"""Interactive desktop service and SSH stdio entry point."""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from importlib.resources import as_file, files
from pathlib import Path
from typing import Literal

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent
from pydantic import BaseModel, ConfigDict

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
API = "winmcp://reference/api"
RUN = "winmcp://runs/{run_id}"
VIDEO = "winmcp://recordings/{recording_id}"


def _ensure_desktop_service(port):
    if sys.platform != "win32":
        return

    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return
    except (ConnectionRefusedError, TimeoutError):
        pass
    except OSError as exc:
        raise RuntimeError(f"The desktop service check on port {port} failed with {exc}") from exc

    windows = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    powershell = windows / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    with as_file(files("dos_win_mcp").joinpath("start-desktop.ps1")) as script:
        try:
            subprocess.run(
                [str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                 "-File", str(script), "-Python", sys.executable, "-Port", str(port)],
                stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=30, check=True,
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError(f"Desktop startup failed on port {port} (PowerShell exit {exc.returncode})") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Desktop startup timed out on port {port}") from exc
        except OSError as exc:
            raise RuntimeError(f"Could not launch Windows PowerShell ({exc})") from exc


@asynccontextmanager
async def connect(port):
    async with streamable_http_client(f"http://127.0.0.1:{port}/mcp") as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            yield session


def build_server(runtime, port=8765):
    kept = {}

    @asynccontextmanager
    async def lifespan(_):
        """While relaying, keep one session to the desktop service open for every call."""
        if runtime is not None:
            yield
            return
        async with connect(port) as session:
            kept["session"] = session
            try:
                yield
            finally:
                kept.clear()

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
            kept.clear()
            raise

    mcp = MCPServer("dos-win-mcp", lifespan=lifespan, instructions=(
        "Use observe to see the desktop or one window, and act to do one thing to a numbered control, "
        "or several in one call with steps when you already know the next inputs. "
        "Use wait, or act with until, when something has to load, open, close or finish: the reply says "
        "whether it happened. "
        "Use execute_script with Python source for loops, bulk reads and checked workflows, "
        "e.g. emit.data(win.windows()) or emit.image(win.capture()). "
        "Read winmcp://reference/api for signatures."
    ))

    async def look(verb, arguments, timeout_ms, run_id=None, extra_ms=0):
        """Run observe, act or wait as a journaled script and return a compact result with its image.

        `extra_ms` is added to the script's time limit, for a call that waits on the application.
        """
        arguments = {key: value for key, value in arguments.items() if value is not None}
        if runtime is None:
            return await relay(lambda session: session.call_tool(
                verb, {"timeout_ms": timeout_ms, **arguments, **({"run_id": run_id} if run_id else {})}))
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
        return CallToolResult(content=content, is_error=run["state"] in {"failed", "timed_out", "unavailable"})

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
            return await relay(lambda session: session.call_tool("execute_script", {
                "source": source, "args": args or {}, "timeout_ms": timeout_ms, "run_id": run_id,
            }))
        # A transport cancellation may drop this await. The worker and its journal live
        # in the interactive service until completion or the caller's deadline.
        run = await asyncio.to_thread(runtime.execute, source, args or {}, timeout_ms, run_id)
        content = [TextContent(type="text", text=json.dumps(run, ensure_ascii=False))]
        for image in run["images"]:
            data = await asyncio.to_thread(runtime.image, image["blob_ref"])
            content.append(ImageContent(type="image", mime_type="image/png",
                                        data=base64.b64encode(data).decode("ascii")))
        return CallToolResult(content=content, is_error=run["state"] in {"failed", "timed_out", "unavailable"})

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["serve", "attach"], help=(
        "serve runs in the signed-in desktop. attach relays MCP stdio from SSH to that desktop."
    ))
    parser.add_argument("--port", type=int, default=8765, help="Guest loopback port (default 8765)")
    options = parser.parse_args()
    if options.mode == "attach":
        if not 1 <= options.port <= 65535:
            parser.error("--port must be between 1 and 65535 for attach")
        try:
            _ensure_desktop_service(options.port)
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from exc
        build_server(None, options.port).run("stdio")
    else:
        runtime = Runtime()
        try:
            build_server(runtime).run("streamable-http", host="127.0.0.1", port=options.port,
                                      stateless_http=True, json_response=True)
        finally:
            runtime.close()


if __name__ == "__main__":
    main()
