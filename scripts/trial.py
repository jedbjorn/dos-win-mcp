"""Verify the candidate server against a Windows session running fixture.ps1."""

import argparse
import asyncio
import base64
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
import json
from pathlib import Path
from time import monotonic
from uuid import uuid4

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import ImageContent, TextContent

from smoke import RUN_URI, read_text, require


FIXTURE_LOG = """\
import json
from pathlib import Path

with Path(args["log_path"]).open(encoding="utf-8") as log:
    emit.data([json.loads(line) for line in log if line.endswith(chr(10))])
"""

TABLE = """\
from collections import defaultdict

app = win.bind(title=args["title"])
cells = app.query(
    ancestor="Trial Units Table", fields=["name", "value", "bounds"], limit=80, timeout_ms=4000
)
assert not cells.truncated, cells.page()
rows = defaultdict(dict)
for cell in cells:
    left, top, right, bottom = cell["bounds"]
    if cell["value"] and left < right and top < bottom:
        rows[top][left] = cell["value"]

records = []
for columns in rows.values():
    values = [value for _, value in sorted(columns.items())]
    if len(values) == 3 and values[1] == "Metric":
        records.append({"discipline": values[0], "precision": int(values[2])})
emit.data({"records": sorted(records, key=lambda row: row["discipline"]), "queried": len(cells)})
"""

MODAL = """\
app = win.bind(title=args["title"])
app.focus()
app.find(name=args["button"], role="Button").invoke()
dialog = app.wait_for_owned_dialog()

if dialog.title == "Project Units":
    dialog.find(name="Cancel", role="Button").invoke()
    dialog.wait_for_disappearance()
    focus = app.wait_for_focus()
    assert focus["hwnd"] == app.hwnd
    observation = {"modal": "Project Units", "owner_focused": True}
    emit.verified(observation)
else:
    observation = {"modal": dialog.title, "ref": dialog.ref}
    emit.image(dialog.capture())
emit.data(observation)
"""

CANCEL_MODAL = """\
app = win.bind(title=args["title"])
for record in app.owned_dialogs():
    if record["title"] in ("Project Units", "Unexpected Units Warning"):
        modal = win.bind(record["ref"])
        modal.find(name="Cancel", role="Button").invoke()
        modal.wait_for_disappearance()
        focus = app.wait_for_focus()
        emit.verified({"dismissed": record["title"], "owner_focused": focus["hwnd"] == app.hwnd})
"""

CANVAS = """\
from io import BytesIO
from time import monotonic, sleep
from PIL import Image

def target(frame):
    with Image.open(BytesIO(frame.png)) as image:
        rgb = image.convert("RGB")
    pixels = rgb.tobytes()
    blue = bytes((19, 114, 232))
    found = [i // 3 for i in range(0, len(pixels), 3) if pixels[i:i + 3] == blue]
    assert found, "The canvas target is absent from the capture"
    x = [i % rgb.width for i in found]
    y = [i // rgb.width for i in found]
    return (min(x) + max(x)) // 2, (min(y) + max(y)) // 2

app = win.bind(title=args["title"])
app.focus()
pane = app.query(name="Trial Canvas", fields=["name"])
assert len(pane) == 1 and not pane.truncated, pane.page()
children = app.query(ancestor="Trial Canvas", fields=["name"])
assert not children and not children.truncated, children.page()

original = app.capture()
x, y = target(original)
first = app.click(x, y, frame_id=original.metadata["frame_id"])
assert first["state"] == "sent", first
emit.data({"initial": first})
emit.image(original)

bounds = app.bounds()
app.find(name="Move Fixture", role="Button").invoke()
deadline = monotonic() + 2
while app.bounds() == bounds and monotonic() < deadline:
    sleep(0.03)
changed = app.click(x, y, frame_id=original.metadata["frame_id"])
assert changed["state"] == "changed" and changed["reason"] == "window_moved", changed
emit.data({"stale": changed})

current = app.capture()
x, y = target(current)
second = app.click(x, y, frame_id=current.metadata["frame_id"])
assert second["state"] == "sent", second
emit.data({"recapture": second, "canvas_control_children": len(children), "dpi": current.metadata["dpi"]})
emit.image(current)
"""

INTERRUPT = """\
from time import sleep

app = win.bind(title=args["title"])
app.focus()
app.find(name="Increment Counter", role="Button").invoke()
counter = f"Counter: {args['next_counter']}"
app.wait_for_control(name=counter)
emit.verified({"counter_text": counter})
emit.data({"counter_text": counter})
sleep(60)
"""


@asynccontextmanager
async def connected(url, *, terminate_on_close=True):
    async with streamable_http_client(url, terminate_on_close=terminate_on_close) as streams:
        async with ClientSession(*streams[:2]) as session:
            await asyncio.wait_for(session.initialize(), timeout=12)
            yield session


class Trial:
    def __init__(self, options, report):
        self.options = options
        self.report = report
        self.arguments = {"title": options.title, "log_path": options.log_path}

    def record_call(self, source, args, timeout, kind):
        entry = {
            "tool": "execute_script",
            "kind": kind,
            "request": {"source": source, "args": args, "timeout_ms": timeout, "run_id": str(uuid4())},
        }
        self.report["calls"].append(entry)
        return entry

    async def call(self, session, source, args=None, *, timeout=10_000, kind="workflow"):
        entry = self.record_call(source, self.arguments | (args or {}), timeout, kind)
        started = monotonic()
        try:
            result = await asyncio.wait_for(session.call_tool("execute_script", entry["request"]), timeout / 1000 + 8)
            require(result.content and isinstance(result.content[0], TextContent), "Missing run metadata")
            run = json.loads(result.content[0].text)
            entry["run"] = run
            entry["image_bytes"] = 0
            for index, content in enumerate(result.content[1:], 1):
                if isinstance(content, ImageContent):
                    image = base64.b64decode(content.data, validate=True)
                    name = f"call-{len(self.report['calls']):03}-{index}.png"
                    (self.options.output / name).write_bytes(image)
                    entry.setdefault("images", []).append(name)
                    entry["image_bytes"] += len(image)
            require(run["state"] == "completed" and not result.is_error, f"{run['state']}: {run.get('error', '')}")
            return run
        finally:
            entry["wall_ms"] = round((monotonic() - started) * 1000)

    async def log(self, session):
        run = await self.call(session, FIXTURE_LOG, kind="fixture_evidence")
        return run["data"][0]

    async def lookup(self, session, run_id):
        resource = await asyncio.wait_for(session.read_resource(RUN_URI.format(run_id=run_id)), timeout=10)
        return json.loads(read_text(resource.contents, "the submitted run"))

    async def interrupt(self, inspector, next_counter):
        args = self.arguments | {"next_counter": next_counter}
        entry = self.record_call(INTERRUPT, args, 8_000, "workflow")
        run_id = entry["request"]["run_id"]
        started = monotonic()
        async with connected(self.options.url, terminate_on_close=False) as submitter:
            waiting = asyncio.create_task(submitter.call_tool("execute_script", entry["request"]))
            try:
                while monotonic() - started < 7:
                    try:
                        snapshot = await self.lookup(inspector, run_id)
                    except MCPError:
                        await asyncio.sleep(0.1)
                        continue
                    if snapshot["data"]:
                        require(snapshot["state"] == "running" and not waiting.done(), "Run ended before disconnect")
                        entry["before_disconnect"] = snapshot
                        break
                    require(snapshot["state"] == "running", f"Run ended before the counter changed: {snapshot}")
                    await asyncio.sleep(0.1)
                else:
                    raise RuntimeError("Counter observation was not emitted before the disconnect deadline")
            finally:
                waiting.cancel()
                with suppress(asyncio.CancelledError):
                    await waiting
        entry["disconnect_wall_ms"] = round((monotonic() - started) * 1000)

        async with connected(self.options.url) as reconnected:
            while True:
                run = await self.lookup(reconnected, run_id)
                if run["state"] != "running":
                    break
                require(monotonic() - started < 20, "Run stayed active after its deadline")
                await asyncio.sleep(0.2)
        entry["run"] = run
        entry["wall_ms"] = round((monotonic() - started) * 1000)
        require(run["state"] == "timed_out", f"Interrupted run reached {run['state']}")
        require(run["data"] == entry["before_disconnect"]["data"] and run["checks"], "Partial observation was lost")
        return run

    async def case(self, session, name, repeat):
        outcome = {"workflow": name, "repeat": repeat, "passed": False}
        self.report["outcomes"].append(outcome)
        start_call = len(self.report["calls"])
        started = monotonic()
        before = None
        try:
            before = await self.log(session)
            if name == "table":
                run = await self.call(session, TABLE)
                expected = [{"discipline": "Architecture", "precision": 2}, {"discipline": "Electrical", "precision": 4}]
                require(run["data"][0]["records"] == expected, f"Unexpected table records: {run['data'][0]}")
            elif name == "canvas":
                run = await self.call(session, CANVAS, timeout=14_000)
                require(len(run["images"]) == 2, "Both pre-move and post-move captures must be emitted")
            elif name == "interrupt":
                await self.interrupt(session, before[-1]["counter"] + 1)
            else:
                button = "Open Project Units" if name == "expected_modal" else "Open Alternate Modal"
                try:
                    run = await self.call(session, MODAL, {"button": button})
                    if name == "expected_modal":
                        require(run["data"] == [{"modal": "Project Units", "owner_focused": True}], "Wrong modal outcome")
                    else:
                        require(run["data"][0]["modal"] == "Unexpected Units Warning", "Wrong alternate modal")
                        require(len(run["images"]) == 1, "The alternate modal did not return pixel evidence")
                        pending = await self.log(session)
                        require(
                            [event["event"] for event in pending[len(before):]] == ["modal_unexpected_opened"],
                            "Alternate modal was not left open for inspection",
                        )
                finally:
                    await self.call(session, CANCEL_MODAL, kind="cleanup")

            events = (await self.log(session))[len(before):]
            outcome["fixture_events"] = events
            labels = [record["event"] for record in events]
            expected_labels = {
                "table": [],
                "expected_modal": ["modal_expected_opened", "modal_expected_closed"],
                "unexpected_modal": ["modal_unexpected_opened", "modal_unexpected_closed"],
                "canvas": ["canvas_hit", "fixture_moved", "canvas_hit"],
                "interrupt": ["counter_incremented"],
            }
            require(labels == expected_labels[name], f"Unexpected independent fixture events: {labels}")
            if name.endswith("_modal"):
                require(events[-1]["owner_focused"], "Fixture observed that focus was not restored")
            if name == "interrupt":
                require(events[0]["counter"] == before[-1]["counter"] + 1, "Counter did not increment exactly once")
            outcome["passed"] = True
        except Exception as error:
            outcome["error"] = str(error)
            if before is not None and "fixture_events" not in outcome:
                with suppress(Exception):
                    outcome["fixture_events"] = (await self.log(session))[len(before):]
        finally:
            outcome["wall_ms"] = round((monotonic() - started) * 1000)
            outcome["calls"] = list(range(start_call + 1, len(self.report["calls"]) + 1))
            status = "passed" if outcome["passed"] else outcome.get("error", "interrupted")
            print(f"{repeat} {name} {status}", flush=True)

    async def run(self):
        async with connected(self.options.url) as session:
            log = await self.log(session)
            require(log and log[0]["event"] == "fixture_ready", "Start fixture.ps1 and use the exact log path it prints")
            require(len(log) == 1, "Restart the fixture to begin from a recorded starting state")
            self.report["dpi"] = log[0]["dpi"]
            if self.options.scale:
                require(log[0]["dpi"] == self.options.scale * 96 // 100, f"Fixture reported DPI {log[0]['dpi']}")
            for number in range(1, self.options.repeats + 1):
                for case in ("table", "expected_modal", "unexpected_modal", "canvas", "interrupt"):
                    await self.case(session, case, number)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8765/mcp")
    parser.add_argument("--title", default="DOS Win MCP Trial")
    parser.add_argument("--log-path", required=True, help="Absolute Windows log path printed by fixture.ps1")
    parser.add_argument("--output", required=True, type=Path, help="New directory for the transcript and PNG evidence")
    parser.add_argument("--candidate", help="Candidate revision for the transcript")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--scale", type=int, choices=(100, 150), help="Require a specific Windows display scale")
    options = parser.parse_args()
    if options.repeats < 3:
        parser.error("--repeats must be at least three")
    options.output.mkdir(parents=True)
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "candidate": options.candidate,
        "calls": [],
        "outcomes": [],
    }
    try:
        asyncio.run(Trial(options, report).run())
    except Exception as error:
        report["error"] = str(error)
    finally:
        outcomes = report["outcomes"]
        report["summary"] = {
            "passed": sum(outcome["passed"] for outcome in outcomes),
            "total": len(outcomes),
            "workflow_tool_calls": sum(call["kind"] == "workflow" for call in report["calls"]),
            "image_bytes": sum(call.get("image_bytes", 0) for call in report["calls"]),
        }
        transcript = options.output / "transcript.json"
        transcript.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Evidence saved to {transcript}")
    if "error" in report or any(not outcome["passed"] for outcome in outcomes):
        parser.exit(1, report.get("error", "One or more fixture workflows failed") + "\n")


if __name__ == "__main__":
    main()
