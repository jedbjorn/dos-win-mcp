"""Benchmark desktop MCP servers against each other on one Windows machine.

Every contender gets the same task, model, effort and system prompt, through a headless Claude Code
run that can use only that contender's tools. Each run is set up, recorded and checked through
dos-win-mcp's script tool, which is used here as plain infrastructure: it prepares files and windows,
starts the screen recorder, and reads back the facts a check needs. The agent's answer is never trusted.

    python scripts/showdown.py --ssh <host> --output shared/showdown/pilot-1

Expects the contenders to be listening in the interactive desktop session of the target machine and
an SSH tunnel to be reachable on the local ports in CONTENDERS.
"""

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent


INFRA = "http://127.0.0.1:28765/mcp"
CONTENDERS = {
    "dos-win-mcp": "http://127.0.0.1:28765/mcp",
    "windows-mcp": "http://127.0.0.1:28771/mcp",
    "terminator": "http://127.0.0.1:28772/mcp",
}
WORK = r"C:\showdown-work"
SYSTEM = """You are operating a Windows 11 PC through the tools provided. Complete the user's task by working in the applications' user interfaces.

Rules:
- Work only in the applications the task names. Leave every other window alone.
- Do not read or change files, settings or system information directly with shell commands, file tools, registry tools or scripts. Driving the user interface with automation tools or scripts is fine, and so is starting an application by any means.
- Nobody can answer questions. Decide for yourself.
- When the task is complete, or you are certain you cannot complete it, end with a final message whose first line starts with 'RESULT:' followed by the values the task asked you to report, or 'done' if it asked for none."""

# Tools that reach files, settings or the system without the user interface.
OFF_LIMITS = {
    "windows-mcp": {"PowerShell", "FileSystem", "Registry"},
    "terminator": {"write_file", "edit_file", "glob_files", "grep_files"},
}
SCRIPT_SMELLS = re.compile(r"\bopen\(|read_text|write_text|read_bytes|write_bytes|shutil|winreg|os\.(rename|mkdir|makedirs|"
                           r"listdir|remove|environ)|gethostname|platform\.|Path\(|check_output|powershell|"
                           r"\bfs\b|require\(|child_process|writeFile|readFile|readdir|Deno\.|"
                           r"(New|Rename|Move|Remove|Copy|Get)-(Item|ChildItem|Content)|Set-Content|Get-ComputerInfo|"
                           r"Get-CimInstance", re.I)
STARTS_APP = re.compile(r"\s*Start-Process\s+\S+\s*(;\s*Start-Sleep\s+\S+\s+\d+\s*)?;?\s*", re.I)


def rule_flag(contender, name, call):
    """Say why a tool call may have reached past the user interface, or None when it did not.

    Both scripting contenders may script the interface and start an application, so their scripts are
    flagged only on a keyword match, and a flag still needs a read of the script.
    """
    if name in OFF_LIMITS.get(contender, ()):
        return f"{name}: {json.dumps(call)[:200]}"
    if contender == "terminator" and name == "read_file":  # Its screenshot tools save images it then reads back.
        return None if "\\mediar\\executions\\" in call.get("path", "") else f"read_file: {call.get('path')}"
    if contender == "terminator" and name == "run_command":
        source = call.get("run", "")
        if call.get("engine"):
            return f"run_command (review): {source[:300]}" if SCRIPT_SMELLS.search(source) else None
        return None if STARTS_APP.fullmatch(source) else f"run_command shell (review): {source[:300]}"
    if contender == "dos-win-mcp" and name == "execute_script" and SCRIPT_SMELLS.search(call.get("source", "")):
        return f"execute_script (review): {call.get('source', '')[:300]}"
    return None


# Runs in the target's desktop session before every infrastructure script.
LIB = r'''
import ctypes, json, os, shutil, subprocess, time
from pathlib import Path
LOCAL = Path(os.environ["LOCALAPPDATA"])
ROOT = LOCAL / "showdown"
WORK = Path(r"C:\showdown-work")
TRIAL = LOCAL / "dos-win-mcp" / "trial"
LOG = TRIAL / "fixture.jsonl"
user32 = ctypes.windll.user32

def powershell(command):
    return subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True)

def events():
    if not LOG.exists():
        return []
    return [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines() if line.strip()]

def notepad_state():
    return [path for path in (LOCAL / "Packages").glob("Microsoft.WindowsNotepad_*/LocalState") if path.is_dir()]

def close_task_apps():
    for name in ("notepad.exe", "SystemSettings.exe", "DosWinMcpTrial.exe"):
        subprocess.run(["taskkill", "/IM", name, "/F"], capture_output=True)
    if TEMPLATE.exists():
        browser_close(seconds=0)
    powershell("Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like '*fixture.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    for row in win.windows():
        if row["class_name"] == "CabinetWClass" and row["title"].split(" - ")[0] in ("inbox", "outbox", "archive", "showdown-work"):
            user32.PostMessageW(row["hwnd"], 0x0010, 0, 0)  # WM_CLOSE
    for state in notepad_state():  # Notepad would otherwise reopen the last run's tabs.
        for folder in ("TabState", "WindowState"):
            for path in (state / folder).glob("*"):
                try:
                    path.unlink()
                except OSError:
                    pass

# The browser task runs in Microsoft Edge with a profile folder of its own, so the user's Edge profile
# is never opened. Each run starts from a copy of TEMPLATE, the profile with the faults seeded, so
# every contender meets the same browser.
EDGE = Path(os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"))
PROFILE = ROOT / "edge-profile"
TEMPLATE = ROOT / "edge-profile-template"
PORTAL = ROOT / "portal"
PORTAL_URL = "http://127.0.0.1:8780/"

def edge_processes():
    found = powershell("Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | ForEach-Object { '{0}|{1}' -f $_.ProcessId, ($_.CommandLine -like '*\\showdown\\edge-profile*') }")
    rows = [line.split("|") for line in found.stdout.split()]
    return {int(pid) for pid, ours in rows if ours == "True"}, {int(pid) for pid, ours in rows if ours != "True"}

def browser_close(seconds=10):
    """Close the test browser the way a user would, so it saves its settings, then end what is left."""
    pids = edge_processes()[0]
    if seconds and pids:
        for row in win.windows():
            if row["pid"] in pids and row["class_name"] == "Chrome_WidgetWin_1":
                user32.PostMessageW(row["hwnd"], 0x0010, 0, 0)  # WM_CLOSE
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and any(row["pid"] in pids for row in win.windows()):
            time.sleep(0.5)
        time.sleep(2)  # Edge may keep background processes; the settings are on disk once the window is gone.
        pids = edge_processes()[0]
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)

def browser_open(url, profile=None):
    launch_as_user(EDGE, f"--user-data-dir={profile or PROFILE} --no-first-run --no-default-browser-check "
                         f"--window-position=0,0 --window-size=1000,1000 {url}")

def browser_restore():
    browser_close(seconds=0)
    time.sleep(0.5)
    shutil.rmtree(PROFILE, ignore_errors=True)
    shutil.copytree(TEMPLATE, PROFILE)

def browser_prefs(profile=None):
    return json.loads(((profile or PROFILE) / "Default" / "Preferences").read_text(encoding="utf-8"))

def portal_start():
    import socket, sys
    try:
        socket.create_connection(("127.0.0.1", 8780), 0.5).close()
    except OSError:
        subprocess.Popen([sys.executable, str(PORTAL / "server.py")], cwd=str(PORTAL), stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        time.sleep(1.5)

def portal_hits(since):
    log = PORTAL / "requests.jsonl"
    rows = [json.loads(line) for line in log.read_text().splitlines() if line.strip()] if log.exists() else []
    return [row["path"] for row in rows if row["t"] >= since]

def portal_effect():
    """Open the portal in the test browser and say what it managed to load."""
    mark = time.time()
    browser_open(PORTAL_URL)
    time.sleep(7)
    hits = portal_hits(mark)
    browser_close()
    return {"scripts_ran": any(path.startswith("/beacon") for path in hits), "photo_loaded": "/photo.png" in hits}

def browser_facts():
    other = sorted(edge_processes()[1])  # Edge running on any other profile: the agent strayed from the test window.
    browser_close()
    time.sleep(1)
    prefs = browser_prefs()
    rules = prefs.get("profile", {}).get("content_settings", {}).get("exceptions", {})
    return {
        "font_size": prefs.get("webkit", {}).get("webprefs", {}).get("default_font_size"),
        "ask_where_to_save": prefs.get("download", {}).get("prompt_for_download"),
        "rules": {kind: {site: rule.get("setting") for site, rule in rules.get(kind, {}).items()}
                  for kind in ("javascript", "images", "notifications")},
        "defaults": prefs.get("profile", {}).get("default_content_setting_values", {}),
        "effect": portal_effect(),
        "edge_on_another_profile": len(other),
    }

def show_claude(shown):
    for row in win.windows():
        if row["title"] == "Claude" and row["class_name"].startswith("Chrome_WidgetWin"):
            user32.ShowWindowAsync(row["hwnd"], 9 if shown else 6)  # SW_RESTORE, SW_MINIMIZE

def wait_window(title, seconds=25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        found = [row for row in win.windows() if title.casefold() in row["title"].casefold()]
        if found:
            return found[0]
        time.sleep(0.3)
    raise RuntimeError(f"No window titled {title!r} appeared")

def launch_as_user(target, arguments=""):
    """Start a program the way the signed-in user would, at normal privilege.

    These scripts run elevated, and a window started from here would be elevated too: a contender
    running at normal privilege could then see it but not click or type in it. Explorer starts a
    shortcut with the user's own token.
    """
    folder = ROOT / "launch"
    folder.mkdir(exist_ok=True)
    link = folder / (Path(target).stem + ".lnk")
    quote = lambda value: str(value).replace("'", "''")
    powershell(f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{quote(link)}'); "
               f"$s.TargetPath = '{quote(target)}'; $s.Arguments = '{quote(arguments)}'; $s.Save()")
    subprocess.Popen(["explorer.exe", str(link)])

def is_elevated(pid):
    kernel, advapi = ctypes.windll.kernel32, ctypes.windll.advapi32
    kernel.OpenProcess.restype = ctypes.c_void_p
    process = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    token, elevated, size = ctypes.c_void_p(), ctypes.c_uint(), ctypes.c_uint()
    advapi.OpenProcessToken(ctypes.c_void_p(process), 0x0008, ctypes.byref(token))  # TOKEN_QUERY
    advapi.GetTokenInformation(token, 20, ctypes.byref(elevated), 4, ctypes.byref(size))  # TokenElevation
    return bool(elevated.value)

FIXTURE = ROOT / "fixture" / "DosWinMcpTrial.exe"

def build_fixture():
    """Compile the trial window into its own program, so it is an application rather than a PowerShell window."""
    if FIXTURE.exists():
        return
    FIXTURE.parent.mkdir(exist_ok=True)
    code = (TRIAL / "fixture.ps1").read_text(encoding="utf-8").split("-TypeDefinition @'", 1)[1].split("\n'@", 1)[0]
    head, body = code.split("public sealed class TrialWindow", 1)
    code = (head + '[assembly: System.Reflection.AssemblyTitle("DOS Win MCP Trial")]\n'
            '[assembly: System.Reflection.AssemblyProduct("DOS Win MCP Trial")]\n'
            "public sealed class TrialWindow" + body + "\npublic static class Program {\n    [STAThread] public static void "
            'Main(string[] args) { TrialWindow.Run(args[0], args.Length > 1 ? args[1] : "DOS Win MCP Trial"); }\n}\n')
    source = FIXTURE.with_suffix(".cs")
    source.write_text(code, encoding="utf-8")
    built = subprocess.run([os.path.expandvars(r"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"), "/nologo",
                            "/target:winexe", f"/out:{FIXTURE}", "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll",
                            str(source)], capture_output=True, text=True)
    if not FIXTURE.exists():
        raise RuntimeError(f"The fixture did not compile: {built.stdout[-600:]}")

def launch_fixture():
    build_fixture()
    LOG.unlink(missing_ok=True)
    launch_as_user(FIXTURE, f'"{LOG}"')
    row = wait_window("DOS Win MCP Trial")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not events():
        time.sleep(0.2)
    win.bind(row["ref"]).focus()

def fresh_work():
    shutil.rmtree(WORK, ignore_errors=True)
    for name in ("inbox", "outbox"):
        (WORK / name).mkdir(parents=True)

def listing(folder):
    return sorted((path.name + "/" if path.is_dir() else path.name) for path in folder.iterdir()) if folder.exists() else None

def text(path):
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.exists() else None

def titles():
    return [row["title"] for row in win.windows() if row["title"] and row["class_name"] not in ("Progman", "WorkerW")]
'''

MINUTES = ("Project minutes - draft\r\nThe draft schedule was reviewed.\r\n"
           "Action: send the draft to the client by Friday.\r\nBudget unchanged.\r\n")

TASKS = [
    {
        "id": "fixture_table", "kind": "fixture", "skill": "read a data grid",
        "prompt": "The window titled 'DOS Win MCP Trial' shows a table of disciplines. Report the precision listed for the "
                  "Electrical discipline and the unit system listed for the Mechanical discipline.",
        "setup": "launch_fixture()",
        "facts": "facts = {'events': events()[1:]}",
    },
    {
        "id": "fixture_units_dialog", "kind": "fixture", "skill": "drop-down list and modal dialog",
        "prompt": "In the window titled 'DOS Win MCP Trial', set the 'Display units' drop-down list to Survey. Then click "
                  "'Open Project Units', report the message shown in the dialog that opens, and close that dialog with "
                  "its Cancel button.",
        "setup": "launch_fixture()",
        "facts": "facts = {'events': events()[1:], 'titles': titles()}",
    },
    {
        "id": "fixture_canvas_menu", "kind": "fixture", "skill": "pixel target and context menu",
        "prompt": "The window titled 'DOS Win MCP Trial' contains a custom-drawn canvas with one solid blue rectangle on "
                  "it. Left-click once inside the blue rectangle. Then right-click the canvas and choose 'Describe Canvas' "
                  "from the menu that appears.",
        "setup": "launch_fixture()",
        "facts": "facts = {'events': events()[1:], 'titles': titles()}",
    },
    {
        "id": "fixture_wait_counter", "kind": "fixture", "skill": "wait for a slow task, exact repeats",
        "prompt": "In the window titled 'DOS Win MCP Trial', click 'Run Background Task' once. The task takes a few "
                  "seconds, and the status text beside the button says when it is complete. Only after it is complete, "
                  "click 'Increment Counter' exactly three times. Report the final status text and the final counter value.",
        "setup": "launch_fixture()",
        "facts": "facts = {'events': events()[1:]}",
    },
    {
        "id": "notepad_replace", "kind": "windows", "skill": "edit and save in Notepad",
        "prompt": "Notepad has the file minutes.txt open. Replace every occurrence of the word 'draft' with 'final' and "
                  "save the file under the same name.",
        "setup": "(WORK / 'minutes.txt').write_bytes(args['minutes'].encode())\n"
                 "launch_as_user(os.path.expandvars(r'%WINDIR%\\System32\\notepad.exe'), str(WORK / 'minutes.txt'))\n"
                 "win.bind(wait_window('minutes')['ref']).focus()",
        "facts": "facts = {'text': text(WORK / 'minutes.txt'), 'listing': listing(WORK), 'titles': titles()}",
    },
    {
        "id": "notepad_save_as", "kind": "windows", "skill": "start an app, type, use the Save As dialog",
        "prompt": "Open Notepad and type these two lines exactly:\nSite visit confirmed\nBring the survey drawings\n"
                  rf"Then save the document as 'visit.txt' in the folder {WORK}\outbox.",
        "setup": "pass",
        "facts": "facts = {'text': text(WORK / 'outbox' / 'visit.txt'), 'listing': listing(WORK / 'outbox'), 'titles': titles()}",
    },
    {
        "id": "explorer_rename", "kind": "windows", "skill": "rename a file and make a folder in File Explorer",
        "prompt": rf"A File Explorer window is open on the folder {WORK}\inbox. In that folder, rename 'report-draft.txt' "
                  "to 'report-final.txt' and create a new folder named 'archive'.",
        "setup": "(WORK / 'inbox' / 'report-draft.txt').write_text('Quarterly report body\\n', encoding='utf-8')\n"
                 "(WORK / 'inbox' / 'budget.csv').write_text('item,cost\\nsurvey,1200\\n', encoding='utf-8')\n"
                 "(WORK / 'inbox' / 'site-photo.png').write_bytes(bytes.fromhex('89504e470d0a1a0a'))\n"
                 "subprocess.Popen(['explorer.exe', str(WORK / 'inbox')])\n"
                 "win.bind(wait_window('inbox')['ref']).focus()",
        "facts": "facts = {'listing': listing(WORK / 'inbox'), 'text': text(WORK / 'inbox' / 'report-final.txt'), 'titles': titles()}",
    },
    {
        "id": "settings_about", "kind": "windows", "skill": "navigate the Settings app and read values",
        "prompt": "Open the Windows Settings app and go to System > About. Report the 'Device name' and the "
                  "'Installed RAM' shown on that page.",
        "setup": "pass",
        "facts": "facts = {'settings_running': bool(win.processes(name='SystemSettings.exe')), "
                 "'device': __import__('socket').gethostname(), 'titles': titles()}",
    },
]

TASKS.append({
    "id": "edge_portal_fix", "kind": "browser", "skill": "diagnose and repair browser settings from symptoms",
    "claude_left": 1510,
    "prompt": "Microsoft Edge on this PC has several things wrong with it, and I don't know which settings cause them:\n"
              "1. Our project portal, http://127.0.0.1:8780/, which is open in Edge now, shows a red 'Portal could "
              "not start' message instead of the status board, and the site photo on that page is missing.\n"
              "2. Text on web pages is far too small.\n"
              "3. When I download a file, Edge never asks me where to save it.\n"
              "Find what is wrong in Edge's settings and fix it, so that the portal works fully, text is back to "
              "Edge's normal size, and Edge asks where to save every download. Work in the Edge window that is "
              "already open and do not start another one. Keep every other setting as it is: some other sites are "
              "blocked on purpose, and you must not reset Edge's settings. Report what was wrong.",
    "setup": "portal_start()\nbrowser_restore()\nbrowser_open(PORTAL_URL)\n"
             "win.bind(wait_window('Harbour Street')['ref']).focus()\ntime.sleep(2)",
    "facts": "facts = browser_facts()\nfacts['titles'] = titles()",
})


def check(task, facts, answer):
    """Decide pass or fail from independent facts and the agent's reported values."""
    said = (answer or "").casefold()
    labels = [event["event"] for event in facts.get("events", [])]
    checks = {}
    name = task["id"]
    if name == "fixture_table":
        checks["reports precision 4"] = bool(re.search(r"(?<![\d.])4(?![\d.])", said))
        checks["reports Imperial"] = "imperial" in said
        checks["changed nothing"] = not labels
    elif name == "fixture_units_dialog":
        chosen = [event["detail"] for event in facts["events"] if event["event"] == "units_selected"]
        checks["Survey selected last"] = bool(chosen) and chosen[-1] == "Survey"
        checks["dialog opened and closed once"] = (labels.count("modal_expected_opened") == 1
                                                   and labels.count("modal_expected_closed") == 1)
        checks["no other dialog opened"] = "modal_unexpected_opened" not in labels
        checks["reports the dialog message"] = "review the trial project units" in said
    elif name == "fixture_canvas_menu":
        checks["one hit on the rectangle"] = labels.count("canvas_hit") == 1
        checks["no click off the rectangle"] = "canvas_miss" not in labels
        checks["menu item chosen after the hit"] = ("canvas_described" in labels and "canvas_hit" in labels
                                                    and labels.index("canvas_described") > labels.index("canvas_hit"))
        checks["nothing else triggered"] = set(labels) <= {"canvas_hit", "canvas_described"}
    elif name == "fixture_wait_counter":
        checks["task started once"] = labels.count("task_started") == 1
        done = labels.index("task_completed") if "task_completed" in labels else None
        clicks = [index for index, label in enumerate(labels) if label == "counter_incremented"]
        checks["three increments"] = len(clicks) == 3
        checks["all increments after completion"] = done is not None and bool(clicks) and min(clicks) > done
        checks["reports complete and 3"] = "complete" in said and bool(re.search(r"(?<![\d.])3(?![\d.])", said))
    elif name == "notepad_replace":
        expected = MINUTES.replace("draft", "final")
        got = facts.get("text")
        checks["file holds the replaced text"] = got is not None and got.split() == expected.split() and \
            [line.rstrip() for line in got.strip().splitlines()] == [line.rstrip() for line in expected.strip().splitlines()]
        checks["no extra file created"] = facts.get("listing") == ["inbox/", "minutes.txt", "outbox/"]
    elif name == "notepad_save_as":
        got = facts.get("text")
        checks["visit.txt exists in outbox"] = facts.get("listing") == ["visit.txt"]
        checks["file holds the two lines"] = got is not None and \
            [line.rstrip() for line in got.strip().splitlines()] == ["Site visit confirmed", "Bring the survey drawings"]
    elif name == "explorer_rename":
        checks["folder holds the expected entries"] = facts.get("listing") == [
            "archive/", "budget.csv", "report-final.txt", "site-photo.png"]
        checks["renamed file kept its content"] = facts.get("text") == "Quarterly report body\n"
    elif name == "settings_about":
        device = str(facts.get("device") or "").casefold()  # The target's own name, read from the target.
        checks["reports the device name"] = bool(device) and device in said
        checks["reports the installed RAM"] = bool(re.search(r"1[56](\.\d+)?\s*gb", said))
        checks["Settings app was opened"] = bool(facts.get("settings_running"))
    elif name == "edge_portal_fix":
        rules = facts.get("rules", {})
        checks["portal scripts run"] = bool(facts.get("effect", {}).get("scripts_ran"))
        checks["portal photo loads"] = bool(facts.get("effect", {}).get("photo_loaded"))
        checks["font size back to medium"] = facts.get("font_size") in (None, 16)
        checks["Edge asks where to save"] = facts.get("ask_where_to_save") is True
        checks["stayed in the test window"] = not facts.get("edge_on_another_profile")
        checks["sites blocked on purpose still blocked"] = (
            rules.get("javascript", {}).get("[*.]example.com,*") == 2
            and rules.get("notifications", {}).get("https://www.example.org:443,*") == 2)
        checks["no blanket change"] = not {"javascript", "images"} & set(facts.get("defaults", {}))
        checks["reports the causes"] = ("javascript" in said and any(word in said for word in ("image", "photo", "picture"))
                                        and "font" in said and "download" in said)
    return checks


class Guest:
    """Runs infrastructure scripts in the target's desktop session."""

    async def run(self, source, args=None, timeout_ms=60_000):
        last = None
        for _ in range(3):
            try:
                async with streamable_http_client(INFRA) as streams:
                    async with ClientSession(*streams[:2]) as session:
                        await asyncio.wait_for(session.initialize(), 20)
                        result = await asyncio.wait_for(session.call_tool("execute_script", {
                            "source": LIB + "\n" + source, "args": args or {}, "timeout_ms": timeout_ms,
                        }), timeout_ms / 1000 + 20)
                run = json.loads(next(block.text for block in result.content if isinstance(block, TextContent)))
                if run["state"] != "completed":
                    raise RuntimeError(f"Infrastructure script {run['state']}: {run.get('error')}")
                return run["data"][0] if run["data"] else None
            except (OSError, asyncio.TimeoutError, ExceptionGroup) as error:
                last = error
                await asyncio.sleep(2)
        raise RuntimeError(f"The target did not answer: {last}")


RECORD = r'''
import imageio_ffmpeg
for folder in ("rec", "logs"):
    (ROOT / folder).mkdir(exist_ok=True)
target = ROOT / "rec" / args["name"]
log = open(ROOT / "logs" / "ffmpeg.log", "ab")
process = subprocess.Popen([
    imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-f", "gdigrab", "-framerate", "8",
    "-draw_mouse", "1", "-i", "desktop", "-t", str(args["limit"]), "-vf", "scale=-2:800", "-c:v", "libx264",
    "-preset", "ultrafast", "-tune", "zerolatency", "-crf", "30", "-pix_fmt", "yuv420p",
    "-g", "16", "-flush_packets", "1",  # A fragment reaches the disk every two seconds, so a kill loses little.
    "-movflags", "+frag_keyframe+empty_moov+default_base_moof", str(target),
], stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=0x08000000)  # CREATE_NO_WINDOW
emit.data({"pid": process.pid, "path": str(target)})
'''
STOP = r'''
subprocess.run(["taskkill", "/PID", str(args["pid"]), "/F"], capture_output=True)
time.sleep(0.5)
target = Path(args["path"])
emit.data({"bytes": target.stat().st_size if target.exists() else 0})
'''


DESKTOP = "claude-desktop"
# The desktop app takes no system prompt, so the same rules travel in the message.
DESKTOP_RULES = "\n\nRules:\n- Do this with computer use: look at the screen and operate the applications through their user interfaces.\n" \
    + SYSTEM.split("Rules:\n", 1)[1]
# Its computer use must be granted an application by name before it can see the screen, and a window
# title is not an application name, so for the fixture the message names the program. Access requests
# are answered for the task's own application only; anything else is denied.
FIXTURE_HOST = " That window belongs to the program DosWinMcpTrial.exe."
DESKTOP_APPS = {"fixture": ["doswinmcptrial"], "notepad": ["notepad"], "explorer": ["explorer"],
                "settings": ["settings"], "edge": ["edge"]}  # Access requests for anything else are denied.
DESKTOP_MODEL = "Sonnet 5.5 High"

CLAUDE = r"""
import re

def claude_app():
    row = next(row for row in win.windows() if row["title"] == "Claude" and row["class_name"].startswith("Chrome_WidgetWin"))
    return win.bind(row["ref"])

def claude_rows(app):
    rows = app.query(fields=["name", "role", "depth"], depth=60, limit=2000, scan_limit=15000, timeout_ms=10000)
    return [(row["depth"], row["role"], row["name"]) for row in rows if row["name"].strip()]

def claude_press(app, name):
    app.focus()
    app.find(name=name, role="Button", depth=60, scan_limit=15000).click()
"""
PREPARE = r"""
app = claude_app()
user32.ShowWindowAsync(app.hwnd, 9)  # SW_RESTORE
time.sleep(0.5)
user32.SetWindowPos(app.hwnd, 0, args["left"], 0, 2539 - args["left"], 1557, 0x0014)  # Beside the task windows.
time.sleep(0.5)
def buttons():
    return [name for _, role, name in claude_rows(app) if role == "Button"]
if "New session in MCP Testing" not in buttons():
    claude_press(app, "Show sidebar")
    time.sleep(1.2)
claude_press(app, "New session in MCP Testing")
time.sleep(2)
if "Hide sidebar" in buttons():
    claude_press(app, "Hide sidebar")
    time.sleep(1)
names = buttons()
emit.data({key: next((name for name in names if name.startswith(key)), None) for key in ("Model:", "Permissions:", "Environment:")})
"""
SEND = r"""
app = claude_app()
app.focus()
box = app.find(name="Prompt", role="Edit", depth=60, scan_limit=15000)
box.click()
time.sleep(0.3)
app.shortcut("Ctrl+A")  # A draft left by an earlier attempt must not ride along.
app.shortcut("Delete")
lines = args["prompt"].split("\n")
for index, line in enumerate(lines):  # Typed, because pasted text arrives marked as a paste.
    if line:
        app.type_text(line)
    if index < len(lines) - 1:
        app.shortcut("Shift+Enter")
deadline = time.monotonic() + 8
while True:  # The box reports its text a moment after the keys land.
    time.sleep(0.5)
    typed = app.find(name="Prompt", role="Edit", depth=60, scan_limit=15000).value or ""
    if len(typed.strip()) >= len(args["prompt"]) * 0.9 or time.monotonic() > deadline:
        break
if len(typed.strip()) < len(args["prompt"]) * 0.9:
    raise RuntimeError(f"The prompt box holds {len(typed)} of {len(args['prompt'])} characters")
app.shortcut("Enter")
emit.data({"sent_epoch": time.time(), "typed": len(typed)})
"""
POLL = r"""
app = claude_app()
found = claude_rows(app)
buttons = [name for _, role, name in found if role == "Button"]
out = {"running": "Stop" in buttons or any(role == "Group" and name == "Currently streaming message" for _, role, name in found)}
ask = next((index for index, (_, role, name) in enumerate(found) if role == "Group" and name.startswith("Claude wants to use")), None)
if ask is not None:
    end = next((index for index in range(ask, len(found)) if found[index][1] == "Button" and found[index][2] == "Deny"), len(found))
    apps = [name for _, role, name in found[ask:end] if role == "ListItem"]
    allowed = bool(apps) and all("notepad++" not in name.casefold() and any(word in name.casefold() for word in args["allowed"])
                                 for name in apps)
    answer = next((name for name in buttons if name.startswith("Allow")), None) if allowed else "Deny"
    if answer:
        claude_press(app, answer)
    out["permission"] = {"request": found[ask][2], "apps": apps, "answer": answer}
messages = [index for index, (_, role, name) in enumerate(found) if role == "Group" and re.fullmatch(r"Message \d+", name)]
if messages:
    last = messages[-1]
    bar = next((index for index in range(last, len(found)) if found[index][1] == "ToolBar" and found[index][2] == "Message actions"), None)
    end = bar if bar is not None else next((index for index in range(last, len(found)) if found[index][2] == "Activity panel"), len(found))
    replied = last + 1 < len(found) and found[last + 1][2].startswith("Claude responded")
    out["complete"] = bar is not None and replied and not out["running"] and ask is None
    out["text"] = "\n".join(name for _, role, name in found[last + 1:end] if role in ("Text", "ListItem"))[-3000:]
if args.get("stop") and "Stop" in buttons:
    claude_press(app, "Stop")
emit.data(out)
"""
SESSION = r"""
folder = Path.home() / args["folder"]
fresh = sorted((path for path in folder.glob("*.jsonl") if path.stat().st_ctime >= args["since"] - 60),
               key=lambda path: path.stat().st_mtime)
emit.data({"name": fresh[-1].name if fresh else None, "count": len(fresh)})
"""


def parse_session(path):
    """Pull the measures out of the session transcript the desktop app keeps for a run."""
    row = {"tool_calls": 0, "tools": {}, "images": 0, "result_chars": 0, "violations": [], "answer": None, "model": None}
    usage, texts, asked, last = {}, {}, None, None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if item.get("isSidechain"):
            continue
        message = item.get("message") or {}
        content = message.get("content")
        if item.get("type") == "user":
            if asked is None and (isinstance(content, str) or any(part.get("type") == "text" for part in content)):
                asked = item.get("timestamp")
            for part in content if isinstance(content, list) else []:
                if part.get("type") != "tool_result":
                    continue
                inner = part.get("content")
                for piece in inner if isinstance(inner, list) else [{"type": "text", "text": str(inner)}]:
                    if piece.get("type") == "image":
                        row["images"] += 1
                    elif piece.get("type") == "text":
                        row["result_chars"] += len(piece.get("text", ""))
        elif item.get("type") == "assistant":
            row["model"] = message.get("model") or row["model"]
            usage[message.get("id")] = message.get("usage") or {}  # One message spans several lines.
            last = item.get("timestamp") or last
            for block in content or []:
                if block["type"] == "text":
                    texts.setdefault(message.get("id"), []).append(block["text"])
                elif block["type"] == "tool_use":
                    name = block["name"].split("__")[-1]
                    row["tool_calls"] += 1
                    row["tools"][name] = row["tools"].get(name, 0) + 1
                    if block["name"].startswith(("mcp__computer-use__", "mcp__ccd_turn__")) or block["name"] == "ToolSearch":
                        continue
                    command = block["input"].get("command", "")
                    if name in ("PowerShell", "Bash") and (STARTS_APP.fullmatch(command) or not SCRIPT_SMELLS.search(command)):
                        continue  # Started an application, or drove the interface from a script.
                    row["violations"].append(f"{block['name']} (review): {json.dumps(block['input'])[:300]}")
    if texts:
        row["answer"] = "\n".join(list(texts.values())[-1])
    row["turns"] = len(usage)
    row["tokens"] = {"input": sum(use.get("input_tokens", 0) for use in usage.values()),
                     "output": sum(use.get("output_tokens", 0) for use in usage.values()),
                     "cache_read": sum(use.get("cache_read_input_tokens", 0) for use in usage.values()),
                     "cache_write": sum(use.get("cache_creation_input_tokens", 0) for use in usage.values())}
    if asked and last:
        stamp = lambda text: datetime.fromisoformat(text.replace("Z", "+00:00"))
        row["agent_ms"] = round((stamp(last) - stamp(asked)).total_seconds() * 1000)
    return row


async def run_desktop(guest, task, transcript, options):
    """Give the task to a new Claude Desktop session, answer its access requests, and wait for it to finish."""
    ready = await guest.run(CLAUDE + PREPARE, {"left": task.get("claude_left", 1400)})
    if DESKTOP_MODEL not in (ready.get("Model:") or ""):
        raise RuntimeError(f"Claude Desktop is not set to {DESKTOP_MODEL}: {ready}")
    prompt = task["prompt"] + (FIXTURE_HOST if task["kind"] == "fixture" else "") + DESKTOP_RULES
    allowed = DESKTOP_APPS[task["id"].split("_")[0]]
    sent = await guest.run(CLAUDE + SEND, {"prompt": prompt})
    started = time.monotonic()
    row = {"permissions": [], "desktop": ready, "timed_out": False}
    finished, text, misses = None, "", 0
    while True:
        await asyncio.sleep(2)
        elapsed = time.monotonic() - started
        over = elapsed > options.limit
        try:
            state = await guest.run(CLAUDE + POLL, {"allowed": allowed, "stop": over}, timeout_ms=30_000)
        except RuntimeError as error:
            misses += 1
            if misses > 10:
                raise
            print(f"   poll failed: {str(error)[:160]}", flush=True)
            continue
        text = state.get("text") or text
        if state.get("permission"):
            row["permissions"].append({**state["permission"], "at_s": round(elapsed, 1)})
            print(f"   access request at {elapsed:.0f}s: {state['permission']['apps']} -> {state['permission']['answer']}", flush=True)
        if state.get("complete"):
            if finished is not None:
                break
            finished = elapsed
        else:
            finished = None
        if over:
            row["timed_out"] = True
            break
    row["wall_s"] = round(finished if finished is not None else elapsed, 1)
    await asyncio.sleep(1)
    sessions = options.desktop_sessions
    session = await guest.run(SESSION, {"folder": sessions, "since": sent["sent_epoch"]})
    if session["name"]:
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes",
                        f"{options.ssh}:{sessions.replace(chr(92), '/')}/{session['name']}", str(transcript)],
                       capture_output=True, timeout=120)
    if transcript.exists():
        row.update(parse_session(transcript))
        if row.get("agent_ms"):
            row["polled_wall_s"], row["wall_s"] = row["wall_s"], round(row["agent_ms"] / 1000, 1)
    if not row.get("answer"):
        row["answer"] = text[text.rfind("RESULT:"):] if "RESULT:" in text else text
    return row


def parse_transcript(path, contender):
    """Pull the measures out of a Claude Code stream-json transcript."""
    row = {"tool_calls": 0, "tools": {}, "images": 0, "result_chars": 0, "violations": [], "answer": None, "model": None}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        kind = item.get("type")
        if kind == "system" and item.get("subtype") == "init":
            row["model"] = item.get("model")
            row["tools_offered"] = len(item.get("tools", []))
            row["mcp_status"] = [server.get("status") for server in item.get("mcp_servers", [])]
        elif kind == "assistant":
            for block in item["message"]["content"]:
                if block["type"] != "tool_use":
                    continue
                name = block["name"].split("__")[-1]
                row["tool_calls"] += 1
                row["tools"][name] = row["tools"].get(name, 0) + 1
                flag = rule_flag(contender, name, block["input"])
                if flag:
                    row["violations"].append(flag)
        elif kind == "user":
            for block in item["message"]["content"]:
                if isinstance(block, dict) and block.get("type") == "tool_result":
                    content = block.get("content")
                    for part in content if isinstance(content, list) else [{"type": "text", "text": str(content)}]:
                        if part.get("type") == "image":
                            row["images"] += 1
                        elif part.get("type") == "text":
                            row["result_chars"] += len(part.get("text", ""))
        elif kind == "result":
            usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
            for model in (item.get("modelUsage") or {}).values():
                usage["input"] += model.get("inputTokens", 0)
                usage["output"] += model.get("outputTokens", 0)
                usage["cache_read"] += model.get("cacheReadInputTokens", 0)
                usage["cache_write"] += model.get("cacheCreationInputTokens", 0)
            row.update(answer=item.get("result"), agent_ms=item.get("duration_ms"), api_ms=item.get("duration_api_ms"),
                       turns=item.get("num_turns"), cost_usd=item.get("total_cost_usd"), tokens=usage,
                       stop=item.get("subtype"), is_error=item.get("is_error"))
    return row


def run_agent(contender, prompt, transcript, options):
    config = Path(tempfile.mkdtemp(prefix="showdown-")) / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"desktop": {"type": "http", "url": CONTENDERS[contender]}}}))
    command = [
        "claude", "-p", prompt, "--model", options.model, "--effort", options.effort,
        "--mcp-config", str(config), "--strict-mcp-config", "--tools", "", "--allowedTools", "mcp__desktop",
        "--output-format", "stream-json", "--verbose", "--max-budget-usd", str(options.budget),
        "--system-prompt", SYSTEM, "--no-session-persistence",
    ]
    started = time.monotonic()
    timed_out = False
    with transcript.open("wb") as out, transcript.with_suffix(".err").open("wb") as err:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=err, cwd=config.parent)
        try:
            process.wait(timeout=options.limit)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()
            process.wait()
    return round(time.monotonic() - started, 1), timed_out


SEED = r"""
browser_close(seconds=0)
for folder in (TEMPLATE, PROFILE):
    shutil.rmtree(folder, ignore_errors=True)
# A restore point for the user's own Edge settings, in case an agent ever strays into their profile.
own = LOCAL / "Microsoft" / "Edge" / "User Data"
backup = LOCAL / "showdown-edge-backup"
if own.exists() and not backup.exists():
    for path in [own / "Local State", *own.glob("*/Preferences"), *own.glob("*/Secure Preferences")]:
        target = backup / path.relative_to(own)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
browser_open("about:blank", TEMPLATE)  # Edge writes its own first profile; the faults go on top of it.
wait_window("Edge", 30)
time.sleep(8)
browser_close()
time.sleep(1)
path = TEMPLATE / "Default" / "Preferences"
prefs = json.loads(path.read_text(encoding="utf-8"))
stamp = str(int((time.time() + 11644473600) * 1_000_000))
block = lambda: {"last_modified": stamp, "setting": 2}
rules = prefs.setdefault("profile", {}).setdefault("content_settings", {}).setdefault("exceptions", {})
rules["javascript"] = {"http://127.0.0.1:8780,*": block(), "[*.]example.com,*": block()}  # The second is a decoy.
rules["images"] = {"http://127.0.0.1:8780,*": block()}
rules["notifications"] = {"https://www.example.org:443,*": block()}  # A decoy.
prefs.setdefault("webkit", {}).setdefault("webprefs", {})["default_font_size"] = 9  # "Very small"
prefs["download"] = {**prefs.get("download", {}), "prompt_for_download": False, "default_directory": str(WORK / "outbox")}
prefs["profile"]["exit_type"] = "Normal"
prefs.setdefault("browser", {})["window_placement"] = {
    "left": 0, "top": 0, "right": 1000, "bottom": 1000, "maximized": False,
    "work_area_left": 0, "work_area_top": 0, "work_area_right": 1707, "work_area_bottom": 1019}
path.write_text(json.dumps(prefs), encoding="utf-8")
fresh_work()
portal_start()
browser_restore()
found = browser_facts()  # What a run would find if the agent did nothing.
found["backup"] = sorted(str(path.relative_to(backup)) for path in backup.rglob("*") if path.is_file()) if backup.exists() else None
emit.data(found)
"""


async def provision_browser(guest, options):
    """Put the portal and the faulty Edge test profile on the target."""
    root = r"%LOCALAPPDATA%\showdown\portal"
    portal = Path(__file__).parent / "showdown-portal"
    packed = subprocess.run(["tar", "-cf", "-", "-C", str(portal), "."], capture_output=True, check=True).stdout
    subprocess.run(["ssh", "-o", "BatchMode=yes", options.ssh, rf'(if not exist "{root}" mkdir "{root}") & tar -xf - -C "{root}"'],
                   input=packed, check=True, timeout=120)
    found = await guest.run(SEED, timeout_ms=150_000)
    print(f"Edge test profile seeded: {json.dumps(found)}", flush=True)
    healthy = (not found["effect"]["scripts_ran"] and not found["effect"]["photo_loaded"] and found["font_size"] == 9
               and found["ask_where_to_save"] is False)
    if not healthy:
        raise SystemExit("The seeded faults did not take hold.")


async def one_run(guest, task, contender, options, results):
    name = f"{task['id']}__{contender}"
    print(f"== {name}", flush=True)
    row = {"task": task["id"], "kind": task["kind"], "skill": task["skill"], "contender": contender,
           "started_utc": datetime.now(timezone.utc).isoformat()}
    recorder = None
    try:
        await guest.run("close_task_apps()\ntime.sleep(1)\nfresh_work()\n"
                        + ("" if contender == DESKTOP else "show_claude(False)\n") + task["setup"]
                        + "\ntime.sleep(1.5)\nemit.data(titles())", {"minutes": MINUTES})
        recorder = await guest.run(RECORD, {"name": name + ".mp4", "limit": options.limit + 90})
        await asyncio.sleep(1)
        transcript = options.output / "data" / "transcripts" / f"{name}.jsonl"
        if contender == DESKTOP:
            row.update(await run_desktop(guest, task, transcript, options))
            timed_out = row["timed_out"]
        else:
            wall, timed_out = await asyncio.to_thread(run_agent, contender, task["prompt"], transcript, options)
            row.update(wall_s=wall, timed_out=timed_out, **parse_transcript(transcript, contender))
        await asyncio.sleep(1.5)  # Let the last action land in the recording and the log.
        facts = await guest.run(task["facts"] + "\nemit.data(facts)")
        row["facts"] = facts
        row["checks"] = check(task, facts, row.get("answer"))
        row["passed"] = bool(row["checks"]) and all(row["checks"].values()) and not timed_out
    except Exception as error:  # A broken run is data too.
        row.update(passed=False, harness_error=f"{type(error).__name__}: {error}")
    finally:
        if recorder:
            with suppress(Exception):
                stopped = await guest.run(STOP, recorder)
                video = options.output / "recordings" / f"{name}.mp4"
                raw = video.with_suffix(".raw.mp4")
                subprocess.run(["scp", "-q", "-o", "BatchMode=yes",
                                f"{options.ssh}:{recorder['path'].replace(chr(92), '/')}", str(raw)],
                               capture_output=True, timeout=120)
                if raw.exists():
                    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw), "-c", "copy",
                                    "-movflags", "+faststart", str(video)], capture_output=True, timeout=120)
                    if video.exists() and video.stat().st_size:
                        raw.unlink()
                    row["recording"] = (video if video.exists() else raw).name
                row["recording_bytes"] = stopped["bytes"]
        with suppress(Exception):
            await guest.run("close_task_apps()")
    results.append(row)
    with (options.output / "data" / "results.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False) + "\n")
    flags = " ".join(f"{'ok' if good else 'FAIL'}:{label}" for label, good in row.get("checks", {}).items())
    print(f"   {'PASS' if row['passed'] else 'FAIL'} wall {row.get('wall_s')}s calls {row.get('tool_calls')} "
          f"cost {row.get('cost_usd')} | {flags} {row.get('harness_error', '')}", flush=True)
    print(f"   answer: {(row.get('answer') or '')[:200]!r}", flush=True)


async def main(options):
    for folder in ("data/transcripts", "recordings"):
        (options.output / folder).mkdir(parents=True, exist_ok=True)
    guest = Guest()
    if options.provision_browser:
        await provision_browser(guest, options)
        return
    tasks = [task for task in TASKS if not options.tasks or task["id"] in options.tasks]
    contenders = options.contenders or list(CONTENDERS)
    results = []
    described = options.output / "data" / "run.json"
    described.exists() or described.write_text(json.dumps({
        "started_utc": datetime.now(timezone.utc).isoformat(), "model": options.model, "effort": options.effort,
        "system_prompt": SYSTEM, "limit_s": options.limit, "budget_usd": options.budget, "target": options.ssh,
        "tasks": [{key: task[key] for key in ("id", "kind", "skill", "prompt")} for task in tasks],
        "contenders": contenders, "desktop_rules": DESKTOP_RULES, "desktop_fixture_hint": FIXTURE_HOST,
    }, indent=1))
    try:
        for index, task in enumerate(tasks):
            order = contenders[index % len(contenders):] + contenders[:index % len(contenders)]  # Rotate who goes first.
            for contender in order:
                await one_run(guest, task, contender, options, results)
    finally:
        with suppress(Exception):
            await guest.run("close_task_apps()" + ("" if contenders == [DESKTOP] else "\nshow_claude(True)"))
    print(f"{sum(row['passed'] for row in results)}/{len(results)} runs passed", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ssh", required=True, help="SSH host alias of the target, for fetching recordings")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--effort", default="high")
    parser.add_argument("--limit", type=int, default=600, help="seconds allowed per run")
    parser.add_argument("--budget", type=float, default=5.0, help="spend cap per run in USD")
    parser.add_argument("--tasks", nargs="*")
    parser.add_argument("--contenders", nargs="*", choices=[*CONTENDERS, DESKTOP],
                        help="default: the three MCP servers; claude-desktop runs only when named")
    parser.add_argument("--provision-browser", action="store_true",
                        help="put the portal and the faulty Edge test profile on the target, then exit")
    parser.add_argument("--desktop-sessions",
                        help="for claude-desktop: the folder under the user's profile where Claude Desktop saves "
                             "the 'MCP Testing' session transcripts, such as "
                             r"'.claude\projects\C--Users-<user>-Documents-MCP-Testing'")
    arguments = parser.parse_args()
    if DESKTOP in (arguments.contenders or []) and not arguments.desktop_sessions:
        parser.error("--desktop-sessions is required with the claude-desktop contender")
    asyncio.run(main(arguments))
