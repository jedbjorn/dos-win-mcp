"""Measure one read-only table workflow against two already running MCP servers."""

import argparse
import asyncio
import base64
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import ImageContent, TextContent

from trial import TABLE


EXPECTED = [{"discipline": "Architecture", "precision": 2}, {"discipline": "Electrical", "precision": 4}]
REQUEST = "Read the Trial Units Table, keep Metric rows, and return discipline and precision sorted by discipline."
BASELINE = """\
from collections import defaultdict
from importlib.metadata import version
import json
import win32gui
from windows_mcp import uia

if version("windows-mcp") != baseline_version:
    raise RuntimeError(f"Expected Windows-MCP {baseline_version}, found {version('windows-mcp')}")

handles = []
win32gui.EnumWindows(
    lambda hwnd, _: handles.append(hwnd) or True
    if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd).casefold() == title.casefold()
    else True,
    None,
)
if len(handles) != 1:
    raise RuntimeError(f"Expected one visible fixture window, found {len(handles)}")

window = uia.ControlFromHandle(handles[0])
grids = [control for control, _ in uia.WalkControl(window, maxDepth=12) if control.Name == "Trial Units Table"]
if len(grids) != 1:
    raise RuntimeError(f"Expected one Trial Units Table, found {len(grids)}")

rows = defaultdict(dict)
for control, _ in uia.WalkControl(grids[0], maxDepth=12):
    if not control.IsControlElement:
        continue
    for pattern_id in (uia.PatternId.ValuePattern, uia.PatternId.RangeValuePattern, uia.PatternId.LegacyIAccessiblePattern):
        pattern = control.GetPattern(pattern_id)
        if pattern:
            value = pattern.Value
            break
    else:
        continue
    rect = control.BoundingRectangle
    if value and rect.left < rect.right and rect.top < rect.bottom:
        rows[rect.top][rect.left] = value

records = []
for columns in rows.values():
    values = [value for _, value in sorted(columns.items())]
    if len(values) == 3 and values[1] == "Metric":
        records.append({"discipline": values[0], "precision": int(values[2])})
print(json.dumps(sorted(records, key=lambda row: row["discipline"])))
"""


def powershell_literal(value):
    return "'" + value.replace("'", "''") + "'"


def prepare(options, backend):
    if backend == "candidate":
        return "execute_script", {
            "source": TABLE, "args": {"title": options.title}, "timeout_ms": 10_000, "run_id": str(uuid4()),
        }
    source = f"title = {options.title!r}\nbaseline_version = {options.baseline_version!r}\n{BASELINE}"
    payload = base64.b64encode(source.encode("utf-8")).decode("ascii")
    bootstrap = "import base64,sys;exec(base64.b64decode(sys.argv[1]))"
    command = f"& {powershell_literal(options.baseline_python)} -c '{bootstrap}' '{payload}'; exit $LASTEXITCODE"
    return "PowerShell", {"command": command, "timeout": 10, "max_output": 20_000}


def verify(backend, response):
    if response.is_error or not response.content or not isinstance(response.content[0], TextContent):
        raise RuntimeError("The MCP tool did not return successful text content")
    raw = response.content[0].text
    if backend == "candidate":
        run = json.loads(raw)
        if run["state"] != "completed":
            raise RuntimeError(f"Candidate run {run['state']}: {run.get('error', '')}")
        return run["data"][0]["records"]
    stdout, separator, status = raw.rpartition("\nStatus Code:")
    if not separator or status.strip() != "0" or not stdout.startswith("Response:"):
        raise RuntimeError(f"Baseline tool status was unsuccessful: {raw}")
    return json.loads(stdout.removeprefix("Response:").strip())


async def trial(sessions, backend, iteration, options, report, *, warmup=False):
    tool, arguments = prepare(options, backend)
    entry = {
        "backend": backend, "repeat": iteration, "warmup": warmup, "tool": tool,
        "arguments": arguments, "passed": False,
    }
    report["trials"].append(entry)
    start = perf_counter()
    try:
        response = await asyncio.wait_for(sessions[backend].call_tool(tool, arguments), timeout=20)
        entry["tool_wall_ms"] = round((perf_counter() - start) * 1000)
        records = verify(backend, response)
        entry["records"] = records
        if records != EXPECTED:
            raise RuntimeError(f"Rows did not match the independent fixture oracle: {records!r}")
        entry["passed"] = True
    except Exception as error:
        entry["error"] = str(error)
    finally:
        entry["verified_wall_ms"] = round((perf_counter() - start) * 1000)
    if "response" in locals():
        entry["response"] = response.model_dump(mode="json", by_alias=True)
        entry["response_text_bytes"] = sum(len(c.text.encode("utf-8")) for c in response.content if isinstance(c, TextContent))
        entry["image_bytes"] = sum(len(base64.b64decode(c.data)) for c in response.content if isinstance(c, ImageContent))
    print(
        f"{backend} {'warm-up' if warmup else iteration}: "
        f"{entry.get('error', 'verified')} in {entry['verified_wall_ms']} ms", flush=True,
    )


async def run(options, report):
    async with (
        streamable_http_client(options.candidate) as candidate_streams,
        streamable_http_client(options.baseline) as baseline_streams,
        ClientSession(*candidate_streams[:2]) as candidate,
        ClientSession(*baseline_streams[:2]) as baseline,
    ):
        sessions = {"candidate": candidate, "baseline": baseline}
        for backend, session in sessions.items():
            hello = await asyncio.wait_for(session.initialize(), timeout=20)
            tools = await asyncio.wait_for(session.list_tools(), timeout=20)
            report["discovery"][backend] = {
                "initialize": hello.model_dump(mode="json", by_alias=True),
                "tools": tools.model_dump(mode="json", by_alias=True),
            }
            wanted, _ = prepare(options, backend)
            if wanted not in {tool.name for tool in tools.tools}:
                raise RuntimeError(f"{backend} does not expose {wanted}")

        if options.probe_snapshot:
            try:
                probe = await asyncio.wait_for(
                    baseline.call_tool("Snapshot", {"use_vision": False, "use_ui_tree": True}), timeout=20
                )
                report["baseline_snapshot_probe"] = probe.model_dump(mode="json", by_alias=True)
            except Exception as error:
                report["baseline_snapshot_probe_error"] = str(error)

        for backend in ("candidate", "baseline"):
            await trial(sessions, backend, 0, options, report, warmup=True)
        for iteration in range(1, options.repeats + 1):
            order = ("candidate", "baseline") if iteration % 2 else ("baseline", "candidate")
            for backend in order:
                await trial(sessions, backend, iteration, options, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, help="Candidate Streamable HTTP URL")
    parser.add_argument("--baseline", required=True, help="Baseline Streamable HTTP URL")
    parser.add_argument("--baseline-python", required=True, help="Guest interpreter running the baseline wheel")
    parser.add_argument("--baseline-version", default="0.9.1")
    parser.add_argument("--candidate-revision", required=True, help="Commit or source bundle identifier")
    parser.add_argument("--guest-build", required=True, help="Windows edition/build, fixture build, and display resolution")
    parser.add_argument("--dpi", type=int, required=True, help="Fixture DPI reported by its independent log")
    parser.add_argument("--title", default="DOS Win MCP Trial")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--probe-snapshot", action="store_true", help="Record a separate built-in baseline Snapshot")
    parser.add_argument("--output", required=True, type=Path)
    options = parser.parse_args()
    if options.repeats < 3:
        parser.error("--repeats must be at least three")

    report = {
        "request": REQUEST, "expected": EXPECTED,
        "method": "Deterministic MCP SDK calls for the same fixture task. Model metrics are unavailable.",
        "candidate_revision": options.candidate_revision, "baseline_version": options.baseline_version,
        "guest_build": options.guest_build, "fixture_dpi": options.dpi,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_python_source": BASELINE,
        "discovery": {},
        "trials": [],
    }
    with options.output.open("x", encoding="utf-8") as file:
        try:
            asyncio.run(run(options, report))
        except Exception as error:
            report["error"] = str(error)
        finally:
            report["summary"] = {}
            for backend in ("candidate", "baseline"):
                measured = [t for t in report["trials"] if t["backend"] == backend and not t["warmup"]]
                passed = [t for t in measured if t["passed"]]
                report["summary"][backend] = {
                    "trials": len(measured),
                    "passed": len(passed),
                    "median_verified_ms": median(t["verified_wall_ms"] for t in passed) if passed else None,
                    "median_response_text_bytes": median(t["response_text_bytes"] for t in passed) if passed else None,
                    "tool_calls_per_measured_trial": 1 if measured else None,
                }
            json.dump(report, file, indent=2)
            file.write("\n")
    print(json.dumps(report["summary"], indent=2))
    if "error" in report or any(summary["passed"] != options.repeats for summary in report["summary"].values()):
        parser.exit(1, report.get("error", "One or more measured trials failed") + "\n")


if __name__ == "__main__":
    main()
