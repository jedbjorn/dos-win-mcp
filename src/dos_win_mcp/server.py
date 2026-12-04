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

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.server import MCPServer
from mcp.types import CallToolResult, ImageContent, TextContent

from .runtime import Runtime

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
    mcp = MCPServer("dos-win-mcp", instructions=(
        "Use execute_script with Python source, e.g. emit.data(win.windows()). "
        "Use emit.image(win.capture()) for pixels. Read winmcp://reference/api for signatures."
    ))

    @mcp.resource(API, mime_type="text/markdown")
    def reference() -> str:
        return files("dos_win_mcp").joinpath("reference.md").read_text(encoding="utf-8")

    @mcp.resource(RUN, mime_type="application/json")
    async def run_result(run_id: str) -> str:
        if runtime is None:
            async with connect(port) as session:
                result = await session.read_resource(RUN.format(run_id=run_id))
                return result.contents[0].text
        return json.dumps(await asyncio.to_thread(runtime.lookup, run_id))

    @mcp.resource(VIDEO, mime_type="video/mp4")
    async def recording_video(recording_id: str) -> bytes:
        if runtime is None:
            async with connect(port) as session:
                result = await session.read_resource(VIDEO.format(recording_id=recording_id))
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
            async with connect(port) as session:
                return await session.call_tool("execute_script", {
                    "source": source, "args": args or {}, "timeout_ms": timeout_ms, "run_id": run_id,
                })
        # A transport cancellation may drop this await. The worker and its journal live
        # in the interactive service until completion or the caller's deadline.
        run = await asyncio.to_thread(runtime.execute, source, args or {}, timeout_ms, run_id)
        content = [TextContent(type="text", text=json.dumps(run, ensure_ascii=False))]
        for image in run["images"]:
            data = await asyncio.to_thread(runtime.image, image["blob_ref"])
            content.append(ImageContent(type="image", mime_type="image/png",
                                        data=base64.b64encode(data).decode("ascii")))
        return CallToolResult(content=content, is_error=run["state"] in {"failed", "timed_out", "unavailable"})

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
