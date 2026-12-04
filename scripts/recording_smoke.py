"""Record a fixture dialog across two MCP connections and save the resulting MP4."""
import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from smoke import require


START = """
app = win.bind(title="DOS Win MCP Trial")
app.focus()
emit.data(win.start_recording(region=app.bounds(), fps=10, max_seconds=30))
"""

INTERACT = """
from time import sleep
app = win.bind(title="DOS Win MCP Trial")
app.find(name="Open Project Units", role="Button").invoke()
dialog = app.wait_for_owned_dialog(title="Project Units")
sleep(1)
dialog.find(name="Cancel", role="Button").invoke()
dialog.wait_for_disappearance()
focus = app.wait_for_focus()
assert focus["hwnd"] == app.hwnd
emit.verified({"opened_and_closed": "Project Units", "owner_focused": True})
"""

STOP = """
import hashlib
from pathlib import Path
clip = win.stop_recording(args["recording_id"])
assert clip["state"] == "completed", clip
emit.data({"clip": clip, "sha256": hashlib.sha256(Path(clip["path"]).read_bytes()).hexdigest()})
"""


async def call(session, source, args=None):
    reply = await session.call_tool("execute_script", {
        "source": source, "args": args or {}, "run_id": str(uuid4()), "timeout_ms": 20000,
    })
    run = json.loads(reply.content[0].text)
    require(run["state"] == "completed" and not reply.is_error, f"Recording check failed: {run}")
    return run


async def record(url, output):
    async with streamable_http_client(url) as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            started = (await call(session, START))["data"][0]
    recording_id = started["recording_id"]

    async with streamable_http_client(url) as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            try:
                await asyncio.sleep(0.7)
                result = await call(session, INTERACT)
                require(result["checks"], "Dialog did not close and restore focus")
                await asyncio.sleep(0.7)
            finally:
                stopped = (await call(session, STOP, {"recording_id": recording_id}))["data"][0]
            contents = (await session.read_resource(f"winmcp://recordings/{recording_id}")).contents
            require(len(contents) == 1 and contents[0].mime_type == "video/mp4", "Expected one MP4 resource")
            video = base64.b64decode(contents[0].blob, validate=True)
            require(hashlib.sha256(video).hexdigest() == stopped["sha256"], "Download differs from guest file")
            require(video[4:8] == b"ftyp", "Downloaded artifact has no MP4 header")
            with output.open("xb") as target:
                target.write(video)
            print(f"Saved {len(video)} bytes from recording {recording_id} to {output}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765/mcp")
    parser.add_argument("output", type=Path, help="New .mp4 output path")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"{args.output} already exists")
    asyncio.run(asyncio.wait_for(record(args.url, args.output), timeout=80))


if __name__ == "__main__":
    main()
