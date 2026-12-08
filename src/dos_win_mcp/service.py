"""Start, stop and inspect the desktop service, and choose whether it starts at sign-in.

The service is the per-user scheduled task `dos-win-mcp-<user SID>-<port>`, which runs `serve` in the signed-in
desktop session. The decisions about the task are plain functions of its XML, so they can be tested anywhere;
`TaskScheduler` applies them through the Windows Task Scheduler.
"""
from __future__ import annotations

import base64
import json
import ntpath
import re
import socket
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from contextlib import contextmanager

from . import __version__, control
from .paths import install_mode, log_path, state_dir

TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
_N = {"t": TASK_NS}
ET.register_namespace("", TASK_NS)

# The same bootstrap as 0.2.0 wrote, byte for byte, so that an existing task is recognised and not rewritten.
BOOTSTRAP = """\
import os
import sys
import traceback

log = open(sys.argv[1], 'a', encoding='utf-8', buffering=1)
sys.stdout = sys.__stdout__ = sys.stderr = sys.__stderr__ = log
sys.stdin = sys.__stdin__ = open(os.devnull, encoding='utf-8')
try:
    from dos_win_mcp.server import main

    sys.argv[1:] = ['serve', '--port', sys.argv[2]]
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)"""

# 0.2.0 wrote the arguments without -I; both forms are recognised, and new or updated tasks get -I.
_ARGUMENTS = re.compile(r"""^(?:-I )?-c "exec\(__import__\('base64'\)\.b64decode\('([A-Za-z0-9+/=]+)'\)\)" "([^"]*)" (\d+)$""")


class ServiceError(Exception):
    def __init__(self, code, message, **extra):
        super().__init__(message)
        self.code, self.message, self.extra = code, message, extra

    def result(self):
        return {"ok": False, "error": self.code, "message": self.message, **self.extra}


# Task definition, as plain functions of its XML

def task_name(sid, port):
    return f"dos-win-mcp-{sid}-{port}"


def bootstrap_arguments(log, port):
    """The task's arguments. -I keeps the working directory, PYTHONPATH and user site-packages out of
    sys.path, so a file planted in a writable folder cannot be imported by a task that may run elevated."""
    encoded = base64.b64encode(BOOTSTRAP.encode("utf-8")).decode("ascii")
    return f'-I -c "exec(__import__(\'base64\').b64decode(\'{encoded}\'))" "{log}" {port}'


def pythonw_beside(executable):
    """The windowless interpreter beside `executable`, in the same installation or virtual environment."""
    folder = ntpath.dirname(executable)
    return ntpath.join(folder, "pythonw.exe")


def _same_path(left, right):
    return bool(left and right) and ntpath.normcase(ntpath.normpath(left)) == ntpath.normcase(ntpath.normpath(right))


def _parse(xml):
    # The XML Task Scheduler hands back declares UTF-16, which a Python string must not carry.
    return ET.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", xml))


def _text(element, path, default=None):
    found = element.find(path, _N)
    return found.text.strip() if found is not None and found.text is not None else default


def parse_task(xml):
    """The parts of a task definition that the decisions below look at."""
    root = _parse(xml)
    execs = root.findall("t:Actions/t:Exec", _N)
    first = execs[0] if execs else None
    triggers = []
    for trigger in root.findall("t:Triggers/t:LogonTrigger", _N):
        triggers.append({"user": _text(trigger, "t:UserId"),
                         "enabled": (_text(trigger, "t:Enabled", "true").lower() == "true")})
    return {
        "command": _text(first, "t:Command") if first is not None else None,
        "arguments": _text(first, "t:Arguments", "") if first is not None else None,
        "working_directory": _text(first, "t:WorkingDirectory") if first is not None else None,
        "actions": len(root.findall("t:Actions/*", _N)),
        "run_level": _text(root, "t:Principals/t:Principal/t:RunLevel", "LeastPrivilege"),
        "user_id": _text(root, "t:Principals/t:Principal/t:UserId"),
        "logon_triggers": triggers,
    }


def action_is_current(task, command, port):
    """Whether a task already runs `serve` on `port` with the interpreter `command`.

    The run level and the triggers do not matter here: an existing working task is not rewritten for them.
    """
    if task["actions"] != 1 or not _same_path(task["command"], command):
        return False
    match = _ARGUMENTS.match(task["arguments"] or "")
    if not match or int(match.group(3)) != port:
        return False
    try:
        source = base64.b64decode(match.group(1), validate=True).decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return False
    return "from dos_win_mcp.server import main" in source and "'serve'" in source


def plan_start(task, command, port, elevated):
    """What to do to the task before starting it.

    register: there is no task. reuse: it already runs this installation. update: point it at this
    installation, keeping its run level and triggers. stale: it points elsewhere but was registered with
    administrator rights, which this caller lacks, so it is started as it is.
    """
    if task is None:
        return "register"
    if action_is_current(task, command, port):
        return "reuse"
    if task["run_level"] == "HighestAvailable" and not elevated:
        return "stale"
    return "update"


def _sub(parent, tag, text=None):
    element = ET.SubElement(parent, f"{{{TASK_NS}}}{tag}")
    if text is not None:
        element.text = text
    return element


def new_task_xml(command, arguments, working_directory, sid, elevated, logon_user=None):
    """A task like the one 0.2.0 registered, with a logon trigger for `logon_user` when given."""
    root = ET.Element(f"{{{TASK_NS}}}Task", {"version": "1.3"})
    _sub(_sub(root, "RegistrationInfo"), "Description",
         "Runs the dos-win-mcp desktop service in the signed-in session.")
    principal = _sub(_sub(root, "Principals"), "Principal", None)
    principal.set("id", "Author")
    _sub(principal, "UserId", sid)
    _sub(principal, "LogonType", "InteractiveToken")
    _sub(principal, "RunLevel", "HighestAvailable" if elevated else "LeastPrivilege")
    settings = _sub(root, "Settings")
    for tag, text in (("MultipleInstancesPolicy", "IgnoreNew"), ("DisallowStartIfOnBatteries", "false"),
                      ("StopIfGoingOnBatteries", "false"), ("ExecutionTimeLimit", "PT0S"),
                      ("AllowStartOnDemand", "true"), ("Enabled", "true")):
        _sub(settings, tag, text)
    _sub(root, "Triggers")
    actions = _sub(root, "Actions")
    actions.set("Context", "Author")
    exec_ = _sub(actions, "Exec")
    _sub(exec_, "Command", command)
    _sub(exec_, "Arguments", arguments)
    _sub(exec_, "WorkingDirectory", working_directory)
    xml = ET.tostring(root, encoding="unicode")
    return set_logon_trigger(xml, logon_user, True) if logon_user else xml


def set_action(xml, command, arguments, working_directory):
    """The same task with its one action replaced; principal, settings and triggers are kept."""
    root = _parse(xml)
    actions = root.find("t:Actions", _N)
    if actions is None:
        actions = _sub(root, "Actions")
        actions.set("Context", "Author")
    for child in list(actions):
        actions.remove(child)
    exec_ = _sub(actions, "Exec")
    _sub(exec_, "Command", command)
    _sub(exec_, "Arguments", arguments)
    _sub(exec_, "WorkingDirectory", working_directory)
    return ET.tostring(root, encoding="unicode")


def _applies(trigger_user, names):
    """Whether a logon trigger fires for this user: one for any user, or one naming this user."""
    if not trigger_user:
        return True
    wanted = {name.lower() for name in names if name}
    short = trigger_user.lower().rsplit("\\", 1)[-1]
    return trigger_user.lower() in wanted or short in {name.rsplit("\\", 1)[-1] for name in wanted if "\\" in name}


def autostart_enabled(task, names):
    return bool(task) and any(trigger["enabled"] and _applies(trigger["user"], names)
                              for trigger in task["logon_triggers"])


def set_logon_trigger(xml, user, on, names=()):
    """Add an enabled logon trigger for `user`, or remove every logon trigger that fires for this user."""
    root = _parse(xml)
    triggers = root.find("t:Triggers", _N)
    if triggers is None:
        triggers = ET.Element(f"{{{TASK_NS}}}Triggers")
        # Triggers come before Settings or Actions in the schema's order of elements.
        anchor = next((index for index, child in enumerate(root)
                       if child.tag in (f"{{{TASK_NS}}}Principals", f"{{{TASK_NS}}}Settings",
                                        f"{{{TASK_NS}}}Actions")), len(root))
        root.insert(anchor, triggers)
    names = tuple(names) + ((user,) if user else ())
    if on:
        for trigger in triggers.findall("t:LogonTrigger", _N):
            if _applies(_text(trigger, "t:UserId"), names):
                enabled = trigger.find("t:Enabled", _N)
                if enabled is not None:
                    enabled.text = "true"
                break
        else:
            trigger = _sub(triggers, "LogonTrigger")
            _sub(trigger, "Enabled", "true")
            _sub(trigger, "UserId", user)
    else:
        for trigger in triggers.findall("t:LogonTrigger", _N):
            if _applies(_text(trigger, "t:UserId"), names):
                triggers.remove(trigger)
    return ET.tostring(root, encoding="unicode")


# Windows

class TaskScheduler:
    """The Windows Task Scheduler through its COM interface."""

    STATES = {0: "unknown", 1: "disabled", 2: "queued", 3: "ready", 4: "running"}
    NOT_FOUND = (-2147024894, -2147024893)  # HRESULTs for a missing file or path
    ACCESS_DENIED = -2147024891

    def __init__(self):
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        self._com_error = pythoncom.com_error
        self._service = win32com.client.Dispatch("Schedule.Service")
        self._service.Connect()
        self._folder = self._service.GetFolder("\\")

    @staticmethod
    def _codes(exc):
        """The HRESULTs of a COM error; through IDispatch the real one is in excepinfo."""
        codes = {exc.hresult}
        if exc.excepinfo and len(exc.excepinfo) > 5 and exc.excepinfo[5] is not None:
            codes.add(exc.excepinfo[5])
        return codes

    def _denied(self, exc):
        return self.ACCESS_DENIED in self._codes(exc)

    def get(self, name):
        try:
            task = self._folder.GetTask(name)
        except self._com_error as exc:
            if self._codes(exc) & set(self.NOT_FOUND):
                return None
            raise
        return {"xml": task.Xml, "state": self.STATES.get(task.State, "unknown"),
                "last_result": task.LastTaskResult & 0xFFFFFFFF}

    def register(self, name, xml):
        try:
            # 6 = create or update; 3 = run only when the user is signed in, with their own token.
            self._folder.RegisterTask(name, xml, 6, None, None, 3, None)
        except self._com_error as exc:
            if self._denied(exc):
                raise ServiceError("needs_admin", "The task was registered with administrator rights, so only "
                                   "an elevated prompt can change it.") from exc
            raise ServiceError("task_failed", f"Task Scheduler refused the task: {exc}") from exc

    def run(self, name):
        try:
            self._folder.GetTask(name).Run(None)
        except self._com_error as exc:
            raise ServiceError("start_failed", f"Task Scheduler could not start the task: {exc}") from exc

    def stop(self, name):
        try:
            self._folder.GetTask(name).Stop(0)
        except self._com_error as exc:
            if self._denied(exc):
                raise ServiceError("needs_admin", "The service runs with administrator rights. "
                                   "Stop it from an elevated prompt.") from exc
            raise ServiceError("stop_failed", f"Task Scheduler could not stop the task: {exc}") from exc

    def delete(self, name):
        try:
            self._folder.DeleteTask(name, 0)
        except self._com_error as exc:
            if self._codes(exc) & set(self.NOT_FOUND):
                return
            if self._denied(exc):
                raise ServiceError("needs_admin", "The task was registered with administrator rights, so only "
                                   "an elevated prompt can remove it.") from exc
            raise ServiceError("task_failed", f"Task Scheduler could not remove the task: {exc}") from exc


def windows_identity():
    """(SID, DOMAIN\\name) of the current user."""
    import win32api
    import win32con
    import win32security

    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    sid = win32security.ConvertSidToStringSid(win32security.GetTokenInformation(token, win32security.TokenUser)[0])
    return sid, win32api.GetUserNameEx(win32con.NameSamCompatible)


def listening_pid(port):
    """The process listening on an IPv4 TCP `port` of this machine, or None.

    Windows answers a connection to a closed loopback port only after about two seconds of retries, so the
    listener table is read instead.
    """
    import ctypes
    from ctypes import wintypes

    class Row(ctypes.Structure):
        _fields_ = [(name, wintypes.DWORD) for name in
                    ("state", "local_addr", "local_port", "remote_addr", "remote_port", "pid")]

    iphlpapi = ctypes.WinDLL("iphlpapi")
    size = wintypes.DWORD(0)
    for _ in range(4):
        buffer = ctypes.create_string_buffer(size.value or 1)
        # AF_INET, TCP_TABLE_OWNER_PID_LISTENER
        code = iphlpapi.GetExtendedTcpTable(buffer, ctypes.byref(size), False, socket.AF_INET, 3, 0)
        if code == 0:
            break
        if code != 122:  # ERROR_INSUFFICIENT_BUFFER
            raise OSError(code, "GetExtendedTcpTable failed")
    else:
        raise OSError(122, "GetExtendedTcpTable kept growing")
    count = wintypes.DWORD.from_buffer(buffer).value
    rows = (Row * count).from_buffer(buffer, ctypes.sizeof(wintypes.DWORD))
    for row in rows:
        if socket.ntohs(row.local_port & 0xFFFF) == port:
            return row.pid
    return None


def probe(port, timeout=2.0):
    """The serverInfo of whatever answers MCP on the port, {} for something else, None when nothing listens."""
    if sys.platform == "win32":
        try:
            if listening_pid(port) is None:
                return None
        except OSError:
            pass  # Fall back to asking the port.
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "dos-win-mcp-cli", "version": __version__}}}).encode()
    call = urllib.request.Request(f"http://127.0.0.1:{port}/mcp", data=body, method="POST", headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(call, timeout=timeout) as response:
            text = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError:
        return {}
    except (ConnectionRefusedError, socket.timeout, TimeoutError):
        return None
    except urllib.error.URLError as exc:
        return None if isinstance(exc.reason, (ConnectionRefusedError, socket.timeout, TimeoutError)) else {}
    except OSError:
        return None
    # A JSON response, or the data line of an event stream.
    for candidate in [text] + [line[5:].strip() for line in text.splitlines() if line.startswith("data:")]:
        try:
            info = json.loads(candidate)["result"]["serverInfo"]
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(info, dict):
            return info
    return {}


def _elevated():
    return control._elevated()


@contextmanager
def start_lock(port, timeout=60.0):
    """One starter at a time per port, across processes.

    Claude Desktop starts every stdio server twice, so two `attach` relays can find the service down at the
    same moment. The second waits here, then finds the task running and only waits for the service.
    """
    path = state_dir() / f"start-{port}.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as handle:
        if sys.platform == "win32":
            import msvcrt

            deadline = time.monotonic() + timeout
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if time.monotonic() >= deadline:
                        raise ServiceError("busy", "Another dos-win-mcp command is starting the service.") from exc
                    time.sleep(0.1)
            try:
                yield
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


class Service:
    """Lifecycle of the desktop service on one port. Dependencies are injectable for tests."""

    def __init__(self, port, *, scheduler, identity, executable=sys.executable, elevated=None, probe=probe,
                 control_request=control.request, sleep=time.sleep, clock=time.monotonic, lock=start_lock):
        self.port = port
        self.lock = lock
        self.scheduler = scheduler
        self.sid, self.user = identity
        self.executable = executable
        self.elevated = _elevated() if elevated is None else elevated
        self.probe = probe
        self.control_request = control_request
        self.sleep = sleep
        self.clock = clock
        self.name = task_name(self.sid, port)

    @classmethod
    def for_windows(cls, port):
        if sys.platform != "win32":
            raise ServiceError("not_windows", "The service runs only on Windows.")
        return cls(port, scheduler=TaskScheduler(), identity=windows_identity())

    # Helpers

    def _task(self):
        found = self.scheduler.get(self.name)
        if found is None:
            return None
        return {**parse_task(found["xml"]), "xml": found["xml"], "state": found["state"],
                "last_result": found["last_result"]}

    def _names(self):
        return (self.user, self.sid, self.user.rsplit("\\", 1)[-1])

    def _command(self):
        return pythonw_beside(self.executable)

    def _expected(self):
        log = str(log_path(self.port))
        command = self._command()
        # The Python's own folder, not the user's writable state folder.
        return command, bootstrap_arguments(log, self.port), ntpath.dirname(command)

    def _running(self):
        info = self.probe(self.port)
        if info is None:
            return None
        return info if info.get("name") == "dos-win-mcp" else False

    def _log_tail(self, lines=5):
        try:
            text = log_path(self.port).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return " | ".join(line.strip() for line in text.strip().splitlines()[-lines:])

    # Commands

    def status(self):
        task = self._task()
        info = self._running()
        result = {"ok": True, "state": "stopped", "port": self.port, "pid": None, "version": None,
                  "autostart": autostart_enabled(task, self._names()),
                  # Until the service answers: whether the task asks for administrator rights.
                  "elevated": bool(task and task["run_level"] == "HighestAvailable"),
                  "task": self.name, "log": str(log_path(self.port)), "install_mode": install_mode()}
        if info:
            result.update(state="running", version=info.get("version") or None)
            try:
                live = self.control_request(self.port, "status")
            except control.Unavailable:
                result["detail"] = "The running service has no control interface; it is older than 0.3.0."
                if sys.platform == "win32":
                    try:
                        result["pid"] = listening_pid(self.port)
                    except OSError:
                        pass
            else:
                result.update(pid=live.get("pid"), version=live.get("version") or result["version"],
                              elevated=live.get("elevated"), paused=live.get("paused"))
        elif info is False:
            result["detail"] = f"Another program answers on port {self.port}."
        elif task and task["state"] in ("running", "queued"):
            result["state"] = "starting"
        return result

    def start(self, timeout=60.0):
        info = self._running()
        if info:
            return self.status()
        note = None
        with self.lock(self.port):
            info = self._running()  # Another starter may have finished while this one waited.
            if info:
                return self.status()
            if info is False:
                raise ServiceError("port_in_use", f"Another program answers on port {self.port}.")
            task = self._task()
            if task is None or task["state"] not in ("running", "queued"):
                if self._prepare(task) == "stale":
                    note = (f"The task runs {task['command']}, not this installation, and was registered with "
                            "administrator rights; run 'dos-win-mcp service start' once from an elevated prompt "
                            "to point it here.")
                self.scheduler.run(self.name)
        self._wait_until_ready(timeout)
        result = self.status()
        if note:
            result["detail"] = note
        return result

    def _prepare(self, task, logon=False):
        """Register or update the task as `plan_start` decides, and return the plan carried out."""
        command, arguments, workdir = self._expected()
        plan = plan_start(task, command, self.port, self.elevated)
        if plan == "register":
            state_dir().mkdir(parents=True, exist_ok=True)
            self.scheduler.register(self.name, new_task_xml(command, arguments, workdir, self.sid, self.elevated,
                                                            self.user if logon else None))
        elif plan == "update":
            try:
                self.scheduler.register(self.name, set_action(task["xml"], command, arguments, workdir))
            except ServiceError as exc:
                if exc.code != "needs_admin":
                    raise
                plan = "stale"
        return plan

    def _wait_until_ready(self, timeout):
        deadline = self.clock() + timeout
        grace = self.clock() + 5
        while True:
            if self._running():
                return
            now = self.clock()
            task = self._task()
            if now >= grace and (task is None or task["state"] not in ("running", "queued")):
                result = f"0x{task['last_result']:08X}" if task else "none"
                raise ServiceError("start_failed", f"The service exited while starting (task result {result}). "
                                   f"Confirm that {self.user} is signed in. Log: {self._log_tail()}",
                                   state="stopped")
            if now >= deadline:
                raise ServiceError("start_timeout", f"The service did not answer on port {self.port} within "
                                   f"{timeout:g} s. It may still be starting; check again with "
                                   f"'dos-win-mcp service status'.", state="starting")
            self.sleep(0.25)

    def stop(self, timeout=15.0):
        if self._running():
            try:
                self.control_request(self.port, "shutdown", "POST")
            except control.Unavailable:
                pass
            else:
                self._wait_until_closed(timeout)
        task = self._task()
        if task and task["state"] in ("running", "queued"):
            self.scheduler.stop(self.name)
        if self._running():
            self._wait_until_closed(5.0)
        if self._running():
            raise ServiceError("still_running", f"Something still answers as dos-win-mcp on port {self.port}. "
                               "It was not started by the task; close it where it runs.")
        return self.status()

    def _wait_until_closed(self, timeout):
        deadline = self.clock() + timeout
        while self._running() and self.clock() < deadline:
            self.sleep(0.25)

    def restart(self, timeout=60.0):
        self.stop()
        return self.start(timeout)

    def _cli_text(self, *words):
        """The CLI command that does `words` for this service, to show in a message."""
        port = [] if self.port == 8765 else ["--port", str(self.port)]
        return " ".join(["dos-win-mcp", "service", *words, *port])

    def _elevated_only(self, exc, *words):
        """A needs_admin error that names the command to run from an elevated prompt."""
        return ServiceError("needs_admin", f"{exc.message} Run '{self._cli_text(*words)}' once from an "
                            "elevated prompt (an administrator's SSH session is elevated).")

    def remove(self):
        """Stop the service and delete its task; what the uninstaller runs. A missing task is not an error."""
        self.stop()
        if self._task() is None:
            return {"ok": True, "removed": False, "task": self.name}
        try:
            self.scheduler.delete(self.name)
        except ServiceError as exc:
            if exc.code == "needs_admin":
                raise self._elevated_only(exc, "remove") from exc
            raise
        return {"ok": True, "removed": True, "task": self.name}

    def autostart(self, action):
        task = self._task()
        if action == "status":
            return {"ok": True, "autostart": autostart_enabled(task, self._names()), "task": self.name,
                    "changed": False}
        on = action == "on"
        if autostart_enabled(task, self._names()) == on:
            return {"ok": True, "autostart": on, "task": self.name, "changed": False}
        if task is None:
            # Only "on" reaches here without a task.
            self._prepare(None, logon=True)
        else:
            try:
                self.scheduler.register(self.name, set_logon_trigger(task["xml"], self.user, on, self._names()))
            except ServiceError as exc:
                if exc.code == "needs_admin":
                    raise self._elevated_only(exc, "autostart", action) from exc
                raise
        task = self._task()
        return {"ok": True, "autostart": autostart_enabled(task, self._names()), "task": self.name, "changed": True}
