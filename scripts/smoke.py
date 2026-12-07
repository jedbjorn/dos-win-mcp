"""Check a running Windows MCP server through tunneled HTTP or SSH stdio."""

import argparse
import asyncio
import base64
from functools import partial
import io
import json
import os
from uuid import uuid4

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ImageContent, TextContent, TextResourceContents
from PIL import Image


API_URI = "winmcp://reference/api"
RUN_URI = "winmcp://runs/{run_id}"
SOURCE = """\
windows = win.windows()
emit.data({"windows": windows[:10], "window_count": len(windows), "probe": args["probe"]})
emit.image(win.capture(resize=(640, 360)))
"""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def read_text(contents, description):
    require(len(contents) == 1, f"Expected one text resource for {description}")
    resource = contents[0]
    require(isinstance(resource, TextResourceContents), f"Expected text for {description}")
    return resource.text


async def smoke(connect):
    run_id = str(uuid4())
    probe = str(uuid4())

    async with connect() as streams:
        async with ClientSession(*streams[:2]) as session:
            server = await session.initialize()
            require(
                "execute_script" in (server.instructions or ""),
                "Server startup instructions do not identify execute_script",
            )
            listing = await session.list_tools()
            tools = {tool.name: tool for tool in listing.tools}
            require(set(tools) == {"execute_script", "observe", "act", "wait"}, f"Unexpected discovered tools: {list(tools)}")
            require(
                API_URI in (tools["execute_script"].description or ""),
                "execute_script does not link to the Python API reference",
            )
            resources = await session.list_resources()
            require(
                API_URI in {str(resource.uri) for resource in resources.resources},
                "Python API reference is missing from resource discovery",
            )
            templates = await session.list_resource_templates()
            require(
                RUN_URI in {template.uri_template for template in templates.resource_templates},
                "Run result URI is missing from resource template discovery",
            )
            reference = await session.read_resource(API_URI)
            api = read_text(reference.contents, "the Python API reference")
            require("win.windows" in api and "win.capture" in api, "API reference omits the smoke APIs")

            listing = await session.call_tool("observe", {})
            require(
                listing.content and isinstance(listing.content[0], TextContent) and not listing.is_error,
                "observe did not return a window listing",
            )
            seen = json.loads(listing.content[0].text)
            require(
                seen.get("outcome") == "observed" and isinstance(seen.get("windows"), list),
                f"observe returned an unexpected listing: {seen}",
            )

            result = await session.call_tool(
                "execute_script",
                {"source": SOURCE, "args": {"probe": probe}, "timeout_ms": 10_000, "run_id": run_id},
            )
            require(
                result.content and isinstance(result.content[0], TextContent),
                "execute_script did not return JSON run metadata in the first content block",
            )
            metadata = json.loads(result.content[0].text)
            require(isinstance(metadata, dict), "execute_script metadata is not a JSON object")
            require(metadata.get("state") == "completed" and not result.is_error, f"Run failed: {metadata}")
            require(metadata.get("run_id") == run_id, "Run response did not echo the requested ID")
            require(
                isinstance(metadata.get("elapsed_ms"), (int, float)) and metadata["elapsed_ms"] >= 0,
                "Run response is missing a nonnegative elapsed time",
            )
            require(
                {"last_action", "unverified_effect"} <= metadata.keys(),
                "Run response omits action or effect status",
            )
            data = metadata.get("data")
            require(isinstance(data, list) and len(data) == 1, "Expected one emitted JSON value")
            observation = data[0]
            require(isinstance(observation, dict) and observation.get("probe") == probe, "Argument round trip failed")
            windows = observation.get("windows")
            require(isinstance(windows, list) and windows, "No visible top-level windows were observed")
            require(observation.get("window_count", 0) >= len(windows), "Window count disagrees with returned windows")
            require(
                all(isinstance(window, dict) and {"ref", "title", "pid", "hwnd"} <= window.keys() for window in windows),
                "Window observations omit identity fields",
            )

            require(
                len(result.content) == 2 and isinstance(result.content[1], ImageContent),
                "Expected one MCP image content block after the run metadata",
            )
            capture = result.content[1]
            require(capture.mime_type == "image/png", f"Unexpected image MIME type: {capture.mime_type}")
            png = base64.b64decode(capture.data, validate=True)
            with Image.open(io.BytesIO(png)) as image:
                require(image.format == "PNG", "Image payload could not be decoded as PNG")
                image.load()
                dimensions = list(image.size)
            images = metadata.get("images")
            require(isinstance(images, list) and len(images) == 1, "Expected metadata for one captured frame")
            frame = images[0]
            require(
                isinstance(frame, dict)
                and {"frame_id", "target", "timestamp", "crop_origin", "scale", "dimensions"} <= frame.keys(),
                "Capture metadata omits the frame ID or coordinate mapping",
            )
            require(frame["dimensions"] == dimensions, "PNG dimensions disagree with capture metadata")

    async with connect() as streams:
        async with ClientSession(*streams[:2]) as session:
            await session.initialize()
            fetched = await session.read_resource(RUN_URI.format(run_id=run_id))
            stored = json.loads(read_text(fetched.contents, "the stored run"))
            require(stored == metadata, "Stored run metadata disagrees with the completed response")

    print(
        f"Run {run_id} returned {observation['window_count']} windows and a "
        f"{dimensions[0]}×{dimensions[1]} PNG ({len(png)} bytes) in {metadata['elapsed_ms']} ms. "
        "Run lookup succeeded after reconnecting."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", nargs="?", help="MCP endpoint URL, defaulting to http://127.0.0.1:8765/mcp")
    parser.add_argument("--ssh", metavar="HOST", help="Connect through an existing SSH destination")
    parser.add_argument("--remote-command", default="dos-win-mcp attach", help="Remote stdio bridge command for --ssh")
    options = parser.parse_args()
    if options.ssh and options.url:
        parser.error("Provide either an HTTP URL or --ssh")
    if options.ssh:
        agent_socket = os.environ.get("SSH_AUTH_SOCK")
        connect = partial(
            stdio_client,
            StdioServerParameters(
                command="ssh",
                args=["-T", "-o", "BatchMode=yes", "--", options.ssh, options.remote_command],
                env={"SSH_AUTH_SOCK": agent_socket} if agent_socket else None,
            ),
        )
    else:
        connect = partial(streamable_http_client, options.url or "http://127.0.0.1:8765/mcp")
    asyncio.run(asyncio.wait_for(smoke(connect), timeout=45))


if __name__ == "__main__":
    main()
