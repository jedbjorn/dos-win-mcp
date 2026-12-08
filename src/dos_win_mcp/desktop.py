"""Windows desktop discovery, UI Automation and verified foreground input."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from functools import lru_cache
from itertools import islice
import math
import secrets
import sys
import time


class DesktopError(RuntimeError):
    def __init__(self, message, **details):
        super().__init__(message)
        self.details = details


class DesktopUnavailable(DesktopError):
    pass


class StaleWindowError(DesktopError):
    pass


class StaleElementError(DesktopError):
    pass


class InputTargetError(DesktopError):
    pass


class AmbiguousWindowError(DesktopError):
    pass


class AmbiguousElementError(DesktopError):
    pass


class ElementNotFoundError(DesktopError):
    pass


class WaitTimeoutError(DesktopError):
    pass


class UIAError(DesktopError):
    pass


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("usage", wintypes.DWORD),
        ("pid", wintypes.DWORD),
        ("default_heap_id", ctypes.c_size_t),
        ("module_id", wintypes.DWORD),
        ("threads", wintypes.DWORD),
        ("parent_pid", wintypes.DWORD),
        ("base_priority", wintypes.LONG),
        ("flags", wintypes.DWORD),
        ("exe", wintypes.WCHAR * 260),
    ]


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG),
        ("data", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("extra", ctypes.c_size_t),
    ]


class _KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("key", wintypes.WORD), ("scan", wintypes.WORD),
        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class _InputData(ctypes.Union):
    _fields_ = [("mouse", _MouseInput), ("keyboard", _KeyboardInput)]


class _Input(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("kind", wintypes.DWORD), ("data", _InputData)]


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD), ("flags", wintypes.DWORD),
        ("active", wintypes.HWND), ("focus", wintypes.HWND), ("capture", wintypes.HWND),
        ("menu_owner", wintypes.HWND), ("move_size", wintypes.HWND), ("caret", wintypes.HWND),
        ("caret_rect", wintypes.RECT),
    ]


class _CursorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD), ("cursor", wintypes.HANDLE),
                ("position", wintypes.POINT)]


def _mouse(flags, data=0):
    return _Input(kind=0, mouse=_MouseInput(data=data, flags=flags))


def _keyboard(key, scan=0, flags=0):
    return _Input(kind=1, keyboard=_KeyboardInput(key=key, scan=scan, flags=flags))


_WINDOW_PROPERTY = "dos-win-mcp.window-identity.1"
_WINDOW_IDENTITY_FIELDS = ("hwnd", "pid", "thread_id", "class_name", "marker")


class _Native:
    def __init__(self):
        if sys.platform != "win32":
            raise DesktopUnavailable("The interactive desktop requires Windows.")
        import pywintypes
        import win32gui
        import win32process
        import win32ts

        self.error = pywintypes.error
        self.gui = win32gui
        self.process = win32process
        self.terminal = win32ts
        user = ctypes.WinDLL("user32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        dwm = ctypes.WinDLL("dwmapi", use_last_error=True)

        def function(dll, name, result, *args):
            native = getattr(dll, name)
            native.restype, native.argtypes = result, args
            return native

        handle, dword, boolean = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
        self.set_dpi = function(user, "SetThreadDpiAwarenessContext", handle, handle)
        self.get_prop = function(user, "GetPropW", handle, handle, wintypes.LPCWSTR)
        self.set_prop = function(user, "SetPropW", boolean, handle, wintypes.LPCWSTR, handle)
        self.related_window = function(user, "GetWindow", handle, handle, wintypes.UINT)
        self.top_window = function(user, "GetTopWindow", handle, handle)
        self.thread_info = function(user, "GetGUIThreadInfo", boolean, dword, ctypes.POINTER(_GuiThreadInfo))
        self.set_foreground = function(user, "SetForegroundWindow", boolean, handle)
        self.attach_input = function(user, "AttachThreadInput", boolean, dword, dword, boolean)
        self.send_message = function(
            user, "SendMessageTimeoutW", ctypes.c_ssize_t, handle, wintypes.UINT,
            wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
        )
        self.show_window = function(user, "ShowWindowAsync", boolean, handle, ctypes.c_int)
        self.cursor_info = function(user, "GetCursorInfo", boolean, ctypes.POINTER(_CursorInfo))
        load_cursor = function(user, "LoadCursorW", handle, handle, ctypes.c_void_p)
        # IDC_WAIT. Windows shows IDC_APPSTARTING for seconds after any process starts, a script worker included.
        self.wait_cursor = load_cursor(None, 32514)
        self.cursor = function(user, "SetCursorPos", boolean, ctypes.c_int, ctypes.c_int)
        self.system_metric = function(user, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
        self.open_desktop = function(user, "OpenInputDesktop", handle, dword, boolean, dword)
        self.close_desktop = function(user, "CloseDesktop", boolean, handle)
        self.window_station = function(user, "GetProcessWindowStation", handle)
        self.thread_desktop = function(user, "GetThreadDesktop", handle, dword)
        self.object_info = function(
            user, "GetUserObjectInformationW", boolean,
            handle, ctypes.c_int, ctypes.c_void_p, dword, ctypes.POINTER(dword),
        )
        self.send_input = function(
            user, "SendInput", wintypes.UINT, wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int,
        )
        self.thread_id = function(kernel, "GetCurrentThreadId", dword)
        self.snapshot = function(kernel, "CreateToolhelp32Snapshot", handle, dword, dword)
        self.process_first = function(
            kernel, "Process32FirstW", boolean, handle, ctypes.POINTER(_ProcessEntry),
        )
        self.process_next = function(
            kernel, "Process32NextW", boolean, handle, ctypes.POINTER(_ProcessEntry),
        )
        self.close_handle = function(kernel, "CloseHandle", boolean, handle)
        self.dwm_attribute = function(
            dwm, "DwmGetWindowAttribute", wintypes.LONG,
            handle, dword, ctypes.c_void_p, dword,
        )

    def dpi(self):
        # Per Monitor v2 keeps Win32 and UIA bounds aligned with captured pixels.
        if not self.set_dpi(ctypes.c_void_p(-4)):
            raise DesktopUnavailable("Per-monitor DPI awareness could not be enabled.")

    def object_name(self, handle):
        name, needed = ctypes.create_unicode_buffer(256), wintypes.DWORD()
        if handle and self.object_info(handle, 2, name, ctypes.sizeof(name), ctypes.byref(needed)):
            return name.value
        return None

    def handles(self):
        handles = []
        self.gui.EnumWindows(lambda hwnd, _: handles.append(hwnd) or True, None)
        return handles

    def z_order(self):
        hwnd, seen = self.top_window(None), set()
        while hwnd and hwnd not in seen:
            yield hwnd
            seen.add(hwnd)
            hwnd = self.related_window(hwnd, 2)  # GW_HWNDNEXT

    def gui_focus(self):
        info = _GuiThreadInfo(size=ctypes.sizeof(_GuiThreadInfo))
        if self.thread_info(0, ctypes.byref(info)):
            return info
        return None

    def request_foreground(self, window, deadline):
        if self.set_foreground(window.hwnd):
            return
        self._share_foreground_input(window, deadline)
        if _foreground(self) not in (0, None, window.hwnd) and time.monotonic() < deadline:
            # Windows lifts its foreground lock for a process that has just sent input. A zero-pixel
            # move reaches no application, and works where the foreground thread refuses to attach
            # (a console, an elevated or a hidden window).
            self.dispatch([_mouse(0x0001)])  # MOUSEEVENTF_MOVE
            self.set_foreground(window.hwnd)

    def _share_foreground_input(self, window, deadline):
        foreground = _foreground(self)
        if not foreground or foreground == window.hwnd:
            return
        try:
            foreground_thread, _ = self.process.GetWindowThreadProcessId(foreground)
        except self.error:
            return

        # Sharing an input queue with an unresponsive app can block activation.
        for hwnd in (foreground, window.hwnd):
            budget = min(100, math.floor((deadline - time.monotonic()) * 1000))
            ignored = ctypes.c_size_t()
            if budget <= 0 or not self.send_message(hwnd, 0, 0, 0, 3, budget, ctypes.byref(ignored)):
                return  # WM_NULL with SMTO_BLOCK | SMTO_ABORTIFHUNG

        # Share both queues briefly so activation can cross process boundaries.
        source_thread = self.thread_id()
        target_thread = window.validate()["thread_id"]
        thread_ids = dict.fromkeys((foreground_thread, target_thread))
        attached = []
        try:
            for thread in thread_ids:
                if thread != source_thread:
                    if time.monotonic() >= deadline or not self.attach_input(source_thread, thread, True):
                        return
                    attached.append(thread)
            window.validate()
            if time.monotonic() < deadline and _foreground(self) == foreground:
                self.set_foreground(window.hwnd)
        finally:
            for thread in reversed(attached):
                self.attach_input(source_thread, thread, False)

    def session_state(self):
        wts = self.terminal
        try:
            return wts.WTSQuerySessionInformation(
                wts.WTS_CURRENT_SERVER_HANDLE, wts.WTS_CURRENT_SESSION, wts.WTSConnectState,
            )
        except self.error as error:
            raise DesktopUnavailable("Windows could not report the interactive session state.") from error

    def visible(self, hwnd):
        if not self.gui.IsWindowVisible(hwnd):
            return False
        cloaked = wintypes.DWORD()
        self.dwm_attribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return not cloaked.value

    def responsive(self, hwnd, budget_ms=150):
        """Whether the window's thread answers a message within the budget."""
        ignored = ctypes.c_size_t()
        return bool(self.send_message(hwnd, 0, 0, 0, 3, budget_ms, ctypes.byref(ignored)))  # WM_NULL

    def busy_pointer(self):
        """Return where the pointer is while it shows a wait cursor, else None."""
        info = _CursorInfo(size=ctypes.sizeof(_CursorInfo))
        if self.cursor_info(ctypes.byref(info)) and info.flags & 1 and info.cursor == self.wait_cursor:
            return info.position.x, info.position.y
        return None

    def on_screen_bounds(self, hwnd):
        bounds = wintypes.RECT()
        if self.dwm_attribute(hwnd, 9, ctypes.byref(bounds), ctypes.sizeof(bounds)) == 0:
            return bounds.left, bounds.top, bounds.right, bounds.bottom
        return self.gui.GetWindowRect(hwnd)

    def describe(self, hwnd):
        try:
            thread_id, pid = self.process.GetWindowThreadProcessId(hwnd)
            return {
                "hwnd": hwnd,
                "pid": pid,
                "thread_id": thread_id,
                "title": self.gui.GetWindowText(hwnd),
                "class_name": self.gui.GetClassName(hwnd),
                "owner_hwnd": self.related_window(hwnd, 4),  # GW_OWNER
                "visible": self.visible(hwnd),
                "minimized": bool(self.gui.IsIconic(hwnd)),
            }
        except self.error:
            if self.gui.IsWindow(hwnd):
                raise
            return None

    def processes(self):
        snapshot = self.snapshot(2, 0)  # TH32CS_SNAPPROCESS
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        entry = _ProcessEntry(size=ctypes.sizeof(_ProcessEntry))
        result = []
        try:
            valid = self.process_first(snapshot, ctypes.byref(entry))
            while valid:
                result.append({"pid": entry.pid, "parent_pid": entry.parent_pid, "name": entry.exe})
                valid = self.process_next(snapshot, ctypes.byref(entry))
            if ctypes.get_last_error() not in (0, 18):  # ERROR_NO_MORE_FILES
                raise ctypes.WinError(ctypes.get_last_error())
            return result
        finally:
            self.close_handle(snapshot)

    def dispatch(self, events):
        if not events:
            return
        array = (_Input * len(events))(*events)
        sent = self.send_input(len(events), array, ctypes.sizeof(_Input))
        if sent != len(events):
            raise DesktopError("Windows accepted only part of the input batch.", sent=sent, total=len(events))


@lru_cache(maxsize=1)
def _native():
    return _Native()


def assert_interactive():
    """Raise if this worker cannot access the active Windows input desktop."""
    native = _native()
    native.dpi()
    station = native.object_name(native.window_station())
    if station is None or station.casefold() != "winsta0":
        raise DesktopUnavailable("The worker is outside the interactive Windows window station.")
    state = native.session_state()
    if state != native.terminal.WTSActive:
        raise DesktopUnavailable("The interactive Windows session is disconnected or unavailable.", session_state=state)
    current = native.object_name(native.thread_desktop(native.thread_id()))
    active = native.open_desktop(0, False, 1)  # DESKTOP_READOBJECTS
    if not active:
        raise DesktopUnavailable("The Windows input desktop is locked or unavailable.")
    try:
        active_name = native.object_name(active)
        if current is None or active_name is None or current.casefold() != active_name.casefold():
            raise DesktopUnavailable("The Windows input desktop is locked or unavailable.", desktop=active_name)
    finally:
        native.close_desktop(active)


def _matches(value, expected):
    if isinstance(expected, str) and isinstance(value, str):
        return value.casefold() == expected.casefold()
    if callable(expected):
        return bool(expected(value))
    return value == expected


_TOOLTIP_CLASSES = frozenset({"tooltips_class32"})


def _foreground(native):
    """Return the top-level window that holds the foreground.

    UI Automation focus on a background application can leave one of its child controls
    as the foreground window. The application is active all the same.
    """
    hwnd = native.gui.GetForegroundWindow()
    return native.gui.GetAncestor(hwnd, 2) if hwnd else hwnd  # GA_ROOT


def _popup_rows(host_hwnd, host_thread=None):
    """Describe the open menus, drop-down lists and similar transient windows of a host window.

    A popup shares the host's GUI thread, has no title bar and leaves the foreground with
    the host. It is either owned by the host or an unowned tool window such as a combo box list.
    """
    native = _native()
    if host_thread is None:
        host = native.describe(host_hwnd) if host_hwnd else None
        if host is None:
            return []
        host_thread = host["thread_id"]
    foreground = _foreground(native)
    rows = []
    for hwnd in native.handles():
        if hwnd in (host_hwnd, foreground) or not native.visible(hwnd):
            continue
        row = native.describe(hwnd)
        if row is None or row["minimized"] or row["thread_id"] != host_thread:
            continue
        if row["class_name"] == "#32770" or row["class_name"] in _TOOLTIP_CLASSES:
            continue
        try:
            style = native.gui.GetWindowLong(hwnd, -16)  # GWL_STYLE
            extended = native.gui.GetWindowLong(hwnd, -20)  # GWL_EXSTYLE
            bounds = native.on_screen_bounds(hwnd)
        except native.error:
            continue  # The candidate can close during enumeration.
        if style & 0x00C00000 == 0x00C00000 or extended & 0x20:  # WS_CAPTION, WS_EX_TRANSPARENT
            continue
        owner, seen = row["owner_hwnd"], set()
        while owner and owner != host_hwnd and owner not in seen:
            seen.add(owner)
            owner = native.related_window(owner, 4)  # GW_OWNER
        if owner != host_hwnd and (row["owner_hwnd"] or not extended & 0x08000080):
            continue  # Unowned popups are WS_EX_TOOLWINDOW or WS_EX_NOACTIVATE.
        if bounds[2] > bounds[0] and bounds[3] > bounds[1]:
            rows.append({**row, "bounds": list(bounds)})
    return rows


class Desktop:
    def __init__(self, context):
        self.context = context
        self._window_refs = {}

    def processes(self, *, name=None):
        self.context.observe("desktop.processes")
        return [row for row in _native().processes() if name is None or _matches(row["name"], name)]

    def _record(self, row):
        native = _native()
        hwnd = row["hwnd"]
        marker = native.get_prop(hwnd, _WINDOW_PROPERTY)
        if not marker:
            marker = secrets.randbits(31) + 1
            if not native.set_prop(hwnd, _WINDOW_PROPERTY, marker):
                # UIPI can prevent tagging an elevated window. Discovery is still useful.
                return {**row, "ref": None}
        identity = {key: row[key] for key in _WINDOW_IDENTITY_FIELDS[:-1]}
        identity["marker"] = marker
        key = tuple(identity.values())
        if key not in self._window_refs:
            self._window_refs[key] = self.context.put("window", identity)
        return {**row, "ref": self._window_refs[key]}

    def windows(self, *, title=None, pid=None, include_hidden=False, include_owned=True):
        self.context.observe("desktop.windows")
        native = _native()
        rows = []
        for hwnd in native.handles():
            row = native.describe(hwnd)
            if row is None:
                continue
            if (not include_hidden and not row["visible"]) or (not include_owned and row["owner_hwnd"]):
                continue
            if pid is not None and row["pid"] != pid:
                continue
            if title is None or _matches(row["title"], title):
                rows.append(self._record(row))
        return rows

    def bind(self, ref=None, *, title=None, pid=None):
        self.context.observe("desktop.bind")
        if ref is None:
            if title is None and pid is None:
                raise ValueError("Pass a window reference or at least one selector.")
            candidates = self.windows(title=title, pid=pid)
            if len(candidates) != 1:
                if candidates:
                    raise AmbiguousWindowError("Several windows matched the selector.", candidates=candidates)
                raise StaleWindowError("No window matched the selector.", candidates=[])
            ref = candidates[0]["ref"]
            if ref is None:
                raise InputTargetError("Windows did not allow a stable reference for this window.", candidates=candidates)
        elif title is not None or pid is not None:
            raise ValueError("Pass a window reference or selectors.")
        window = Window(self, ref, self.context.get("window", ref))
        window.validate()
        self._window_refs[tuple(window.identity[key] for key in _WINDOW_IDENTITY_FIELDS)] = ref
        return window

    def focused_window(self):
        self.context.observe("desktop.focused_window")
        return self._focused_window()

    def _focused_window(self):
        native = _native()
        hwnd = _foreground(native)
        row = native.describe(hwnd) if hwnd else None
        if row is None:
            return None
        focus = native.gui_focus()
        return {**self._record(row), "focus_hwnd": focus.focus if focus and focus.active == hwnd else None}

    def capture(self, **kwargs):
        from .vision import capture

        assert_interactive()
        return capture(self.context, **kwargs)

    def observe(self, window=None, **options):
        """List the windows, or look at one: a numbered screenshot and the list of its controls."""
        from .interact import observe

        assert_interactive()
        return observe(self, window, **options)

    def act(self, action=None, **options):
        """Do one thing, or several `steps`, to controls, points or a window seen in an observation, then look again."""
        from .interact import act

        assert_interactive()
        return act(self, action, **options)

    def wait(self, until="settled", **options):
        """Wait for the screen to change, settle, or show a window or text, then look. Says if it happened."""
        from .interact import wait

        assert_interactive()
        return wait(self, until, **options)

    def frame(self, frame_id, *, clean=False):
        from .vision import frame

        return frame(self.context, frame_id, clean=clean)

    def start_recording(self, *, fps=10, max_seconds=120, region=None):
        from .recording import start

        return start(self.context, fps=fps, max_seconds=max_seconds, region=region)

    def stop_recording(self, recording_id):
        from .recording import stop

        return stop(self.context, recording_id)

    def recording_status(self, recording_id):
        from .recording import status

        return status(self.context, recording_id)


_UIA_CALL_MS = 1000
_UIA_MIN_TIMEOUT_MS = 50
_BATCH_MS = 1000  # The most one batched read may take before the scan goes back to single calls.
_SLOW_BATCH_MS = 400
# UI Automation property ids. A scan reads the first four for every control in one call per parent.
_SCANNED = {"role": 30003, "name": 30005, "bounds": 30001, "visible": 30022}
_DESCRIBED = {**_SCANNED, "runtime_id": 30000, "automation_id": 30011, "class_name": 30012, "enabled": 30010,
              "value": (30045, 30047, 30093),  # Value, RangeValue, LegacyIAccessible
              "selected": 30079, "toggle_state": 30086, "expand_state": 30070}
_QUERY_MS = 2500
_DEFAULT_FIELDS = ("ref", "name", "role", "automation_id", "bounds")
_UIA_PROPERTIES = {
    "name": "CurrentName",
    "automation_id": "CurrentAutomationId",
    "class_name": "CurrentClassName",
    "enabled": "CurrentIsEnabled",
    "focused": "CurrentHasKeyboardFocus",
    "focusable": "CurrentIsKeyboardFocusable",
    "hwnd": "CurrentNativeWindowHandle",
    "pid": "CurrentProcessId",
}
_STATE_FIELDS = ("enabled", "visible", "focused", "focusable", "selected", "toggle_state", "expand_state")
_EXPAND_STATES = ("collapsed", "expanded", "partial", "leaf")
_SELECTOR_FIELDS = ("name", "role", "automation_id", "class_name") + _STATE_FIELDS
_FIELDS = frozenset(_DEFAULT_FIELDS + _SELECTOR_FIELDS + (
    "value", "patterns", "hwnd", "pid", "depth", "ancestry", "state",
))


def _deadline(timeout_ms):
    if not isinstance(timeout_ms, (int, float)) or not math.isfinite(timeout_ms) or timeout_ms <= 0:
        raise ValueError("timeout_ms must be a positive, finite number.")
    return time.monotonic() + timeout_ms / 1000


class _ProviderDeadline(Exception):
    pass


class _UIAutomation:
    def __init__(self):
        from pywinauto.uia_defines import IUIA, pattern_ids
        import comtypes

        definitions = IUIA()
        client = definitions.ui_automation_client
        # CUIAutomation8 allows setting deadlines for unresponsive providers.
        clsid = comtypes.GUID("{e22ad333-b25f-460c-83d0-0581107395c9}")
        self.client = comtypes.CoCreateInstance(
            clsid, interface=client.IUIAutomation2, clsctx=comtypes.CLSCTX_INPROC_SERVER,
        )
        self.walker = self.client.ControlViewWalker
        self.role_ids = definitions.known_control_type_ids
        self.pattern_ids = pattern_ids
        self.com_error = comtypes.COMError
        self.timeout_ms = None
        try:
            # Cache requests let the provider answer for many controls, or many properties, in one call.
            self.scanned = self._request(_SCANNED.values(), 2)  # TreeScope_Children
            self.listed = self._request((), 2)
            self.described = self._request(_DESCRIBED.values(), 1)  # TreeScope_Element
        except self.com_error:
            self.scanned = self.listed = self.described = None

    def _request(self, properties, scope):
        request = self.client.CreateCacheRequest()
        for entry in properties:
            for property_id in entry if isinstance(entry, tuple) else (entry,):
                request.AddProperty(property_id)
        request.TreeScope = scope
        request.TreeFilter = self.client.ControlViewCondition  # The view the walker shows.
        return request

    def call(self, deadline, function, *args):
        remaining_ms = math.floor((deadline - time.monotonic()) * 1000)
        # Windows rejects timeout settings below its minimum with E_INVALIDARG.
        if remaining_ms < _UIA_MIN_TIMEOUT_MS:
            raise _ProviderDeadline
        # One call may use the whole of the caller's remaining budget. The first call into a slow
        # provider such as Revit takes over two seconds. Round up to avoid resetting it per call.
        timeout_ms = math.ceil(remaining_ms / 250) * 250
        if timeout_ms != self.timeout_ms:
            self.client.ConnectionTimeout = timeout_ms
            self.client.TransactionTimeout = timeout_ms
            self.timeout_ms = timeout_ms
        try:
            return function(*args)
        except self.com_error as error:
            hresult = error.hresult & 0xFFFFFFFF
            if hresult in (0x80131505, 0x800705B4, 0x8001011F):
                raise _ProviderDeadline from error
            if hresult == 0x80040201:  # UIA_E_ELEMENTNOTAVAILABLE
                raise StaleElementError("The UI Automation element is no longer available.") from error
            raise UIAError("A UI Automation provider call failed.", hresult=f"0x{hresult:08X}") from error

    def pattern(self, element, name, deadline):
        pattern_id, interface = self.pattern_ids[name]
        try:
            pointer = self.call(deadline, element.GetCurrentPattern, pattern_id)
        except UIAError as error:
            if error.details.get("hresult") == "0x80040204":  # UIA_E_NOTSUPPORTED
                return None
            raise
        if pointer:
            return self.call(deadline, pointer.QueryInterface, interface)
        return None

    def _batch(self, parent, deadline, request, state):
        """Read the children of a control in one provider call. None when it has to be done singly.

        A provider that rejects the call, or takes long over it, is read one control at a time from
        then on: Revit needs seconds for a single answer, and a scan has to stop at its budget with
        what it reached.
        """
        started = time.monotonic()
        limit = min(deadline, started + _BATCH_MS / 1000)
        try:
            array = self.call(limit, parent.BuildUpdatedCache, request).GetCachedChildren()
            elements = [array.GetElement(index) for index in range(array.Length)] if array else []
        except _ProviderDeadline:
            if limit >= deadline:
                raise
            elements = None
        except (UIAError, self.com_error):
            elements = None
        if elements is None or time.monotonic() - started > _SLOW_BATCH_MS / 1000:
            state["batch"] = False
        return elements

    def children(self, parent, deadline, state, properties=True):
        """Yield the control-view children of an element, each with the fields its cache holds."""
        request = self.scanned if properties else self.listed
        if state["batch"] and request is not None:
            elements = self._batch(parent, deadline, request, state)
            if elements is not None:
                cached = frozenset(_SCANNED) if properties else frozenset()
                for element in elements:
                    yield element, cached
                return
        element = self.call(deadline, self.walker.GetFirstChildElement, parent)
        while element:
            yield element, frozenset()
            element = self.call(deadline, self.walker.GetNextSiblingElement, element)

    def walk(self, parent, deadline, max_depth, ancestors=(), state=None):
        if len(ancestors) == max_depth:
            return
        state = {"batch": True} if state is None else state
        for child_index, (element, cached) in enumerate(self.children(parent, deadline, state)):
            reading = _ControlReading(self, element, deadline, child_index, ancestors, cached)
            yield reading
            yield from self.walk(element, deadline, max_depth, (*ancestors, reading), state)


@lru_cache(maxsize=1)
def _uia():
    return _UIAutomation()


class _ControlReading:
    def __init__(self, backend, element, deadline, child_index, ancestors, cached=frozenset()):
        self.backend = backend
        self.element = element
        self.deadline = deadline
        self.child_index = child_index
        self.ancestors = ancestors
        self.cached = cached  # Fields the element already holds, read without a provider call.
        self.values = {}
        self.patterns = {}

    def prop(self, element, name):
        return self.backend.call(self.deadline, getattr, element, name)

    def describe(self):
        """Read everything a listed control is described by in one provider call, where it allows that."""
        request = self.backend.described
        if request is None or self.cached >= _DESCRIBED.keys():
            return
        try:
            self.element = self.backend.call(self.deadline, self.element.BuildUpdatedCache, request)
            self.cached = frozenset(_DESCRIBED)
        except UIAError:
            pass  # Each field is then read on its own.

    def _held(self, field):
        element = self.element
        if field == "role":
            role_id = element.CachedControlType
            return self.backend.role_ids.get(role_id, str(role_id))
        if field == "name":
            return element.CachedName
        if field == "bounds":
            rect = element.CachedBoundingRectangle
            return [rect.left, rect.top, rect.right, rect.bottom]
        if field == "visible":
            return not element.CachedIsOffscreen
        if field == "automation_id":
            return element.CachedAutomationId
        if field == "class_name":
            return element.CachedClassName
        if field == "enabled":
            return bool(element.CachedIsEnabled)
        if field == "runtime_id":
            return element.GetCachedPropertyValue(_DESCRIBED[field])
        if field == "value":
            # Without the pattern a provider answers with a marker object in place of a value.
            for property_id in _DESCRIBED[field]:
                value = element.GetCachedPropertyValueEx(property_id, True)
                if isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    return value
            return None
        value = element.GetCachedPropertyValueEx(_DESCRIBED[field], True)
        if field == "selected":
            return value if isinstance(value, bool) else None
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        return _EXPAND_STATES[value] if field == "expand_state" else value

    def pattern(self, name):
        if name not in self.patterns:
            self.patterns[name] = self.backend.pattern(self.element, name, self.deadline)
        return self.patterns[name]

    def read(self, field):
        if field not in self.values:
            self.values[field] = self._read(field)
        return self.values[field]

    def _read(self, field):
        if field in self.cached:
            try:
                return self._held(field)
            except (self.backend.com_error, IndexError):
                pass  # The cache does not hold it after all.
        if field in _UIA_PROPERTIES:
            value = self.prop(self.element, _UIA_PROPERTIES[field])
            return bool(value) if field in _STATE_FIELDS else value
        if field == "role":
            role_id = self.prop(self.element, "CurrentControlType")
            return self.backend.role_ids.get(role_id, str(role_id))
        if field == "visible":
            return not self.prop(self.element, "CurrentIsOffscreen")
        if field == "bounds":
            rect = self.prop(self.element, "CurrentBoundingRectangle")
            return [rect.left, rect.top, rect.right, rect.bottom]
        if field == "value":
            for name in ("Value", "RangeValue", "LegacyIAccessible"):
                pattern = self.pattern(name)
                if pattern:
                    return self.prop(pattern, "CurrentValue")
            return None
        if field == "patterns":
            return [name for name in self.backend.pattern_ids if self.pattern(name)]
        if field == "selected":
            pattern = self.pattern("SelectionItem")
            return bool(self.prop(pattern, "CurrentIsSelected")) if pattern else None
        if field == "toggle_state":
            pattern = self.pattern("Toggle")
            return self.prop(pattern, "CurrentToggleState") if pattern else None
        if field == "expand_state":
            pattern = self.pattern("ExpandCollapse")
            return _EXPAND_STATES[self.prop(pattern, "CurrentExpandCollapseState")] if pattern else None
        if field == "depth":
            return len(self.ancestors) + 1
        if field == "ancestry":
            return [
                {field: ancestor.read(field) for field in ("name", "role", "automation_id")}
                for ancestor in self.ancestors
            ]
        if field == "state":
            return {field: self.read(field) for field in _STATE_FIELDS}
        raise ValueError(f"Unknown control field {field!r}.")

    def matches(self, selectors):
        return all(_matches(self.read(key), value) for key, value in selectors.items())

    def identity(self):
        self.describe()
        runtime_id = None
        if "runtime_id" in self.cached:
            try:
                runtime_id = self._held("runtime_id")
            except self.backend.com_error:
                pass
        if runtime_id is None:
            runtime_id = self.backend.call(self.deadline, self.element.GetRuntimeId)
        identity = {
            "path": [ancestor.child_index for ancestor in self.ancestors] + [self.child_index],
            "runtime_id": list(runtime_id or ()),
            "role": self.read("role"),
            # A provider reports an empty text as either an empty string or nothing.
            "automation_id": self.read("automation_id") or "",
            "class_name": self.read("class_name") or "",
        }
        if not identity["runtime_id"]:
            # Some providers (WinForms menus, for one) issue no runtime ID. Their name stands in.
            identity["name"] = self.read("name")
        return identity


class QueryResult(list):
    def __init__(self, rows, *, offset, visited, truncated, next_offset, incomplete_reason):
        super().__init__(rows)
        self.offset = offset
        self.visited = visited
        self.truncated = truncated
        self.next_offset = next_offset
        self.incomplete_reason = incomplete_reason

    def page(self):
        return {
            "rows": list(self),
            "offset": self.offset,
            "visited": self.visited,
            "truncated": self.truncated,
            "next_offset": self.next_offset,
            "incomplete_reason": self.incomplete_reason,
        }


class Window:
    def __init__(self, desktop, ref, identity):
        self.desktop = desktop
        self.context = desktop.context
        self.ref = ref
        self.hwnd = identity["hwnd"]
        self._identity = dict(identity)

    @property
    def identity(self):
        return dict(self._identity)

    @property
    def pid(self):
        return self._identity["pid"]

    @property
    def title(self):
        return self.validate()["title"]

    def validate(self):
        native = _native()
        native.dpi()
        marker = self._identity["marker"]
        if native.get_prop(self.hwnd, _WINDOW_PROPERTY) != marker:
            raise StaleWindowError("The bound window closed or was replaced.", window_ref=self.ref, hwnd=self.hwnd)
        row = native.describe(self.hwnd)
        if (
            row is None
            or any(row[key] != self._identity[key] for key in ("pid", "thread_id", "class_name"))
            or native.get_prop(self.hwnd, _WINDOW_PROPERTY) != marker
        ):
            raise StaleWindowError("The bound window closed or was replaced.", window_ref=self.ref, hwnd=self.hwnd)
        return {**row, "ref": self.ref}

    def bounds(self):
        """Return the visible window frame in physical desktop pixels."""
        native = _native()
        self.validate()
        try:
            bounds = native.on_screen_bounds(self.hwnd)
        except native.error:
            self.validate()
            raise
        self.validate()
        return bounds

    def _popups(self):
        return _popup_rows(self.hwnd, self._identity["thread_id"])

    def popups(self):
        """List this window's open menus, drop-down lists and other transient popups."""
        self.context.observe("window.popups")
        self.validate()
        return [self.desktop._record(row) for row in self._popups()]

    def popup_snapshot(self):
        return sorted([row["hwnd"], *row["bounds"]] for row in self._popups())

    def _dialog_rows(self):
        native = _native()
        popups = {row["hwnd"] for row in self._popups()}
        rows = []
        for hwnd in native.handles():
            if hwnd == self.hwnd or hwnd in popups or not native.visible(hwnd):
                continue
            owner = native.related_window(hwnd, 4)  # GW_OWNER
            seen = set()
            while owner and owner != self.hwnd:
                if owner in seen:
                    break
                seen.add(owner)
                owner = native.related_window(owner, 4)
            if owner == self.hwnd:
                row = native.describe(hwnd)
                if row is None:
                    continue
                try:
                    extended_style = native.gui.GetWindowLong(hwnd, -20)  # GWL_EXSTYLE
                except native.error:
                    continue  # The candidate can close during enumeration.
                if row["class_name"] in _TOOLTIP_CLASSES:
                    continue
                if (extended_style & 0x08000000) and row["class_name"] != "#32770":  # WS_EX_NOACTIVATE
                    continue  # Tooltips and other mouse-only owned popups.
                rows.append(self.desktop._record(row))
        return rows

    def owned_dialogs(self):
        self.context.observe("window.owned_dialogs")
        self.validate()
        return self._dialog_rows()

    def capture(self, **kwargs):
        from .vision import capture

        assert_interactive()
        return capture(self.context, window=self, **kwargs)

    def observe(self, **options):
        """Look at this window: a numbered screenshot and the list of its controls."""
        return self.desktop.observe(self, **options)

    def wait(self, until="settled", **options):
        """Wait for this window to change, settle, close, or show text, then look. Says if it happened."""
        return self.desktop.wait(until, window=self, **options)

    def _root(self, backend, deadline):
        self.validate()
        return backend.call(deadline, backend.client.ElementFromHandle, self.hwnd)

    def _ref(self, reading):
        return self.context.put("element", {"window_identity": self._identity, **reading.identity()})

    def _scan(
        self, *, name=None, role=None, automation_id=None, state=None, ancestor=None,
        depth=12, limit=100, offset=0, scan_limit=2000, deadline, fields=None,
    ):
        if any(isinstance(n, bool) or not isinstance(n, int) for n in (depth, limit, offset, scan_limit)):
            raise ValueError("depth, limit, offset and scan_limit must be integers.")
        if not (0 <= depth <= 128 and limit > 0 and offset >= 0 and scan_limit > 0):
            raise ValueError("Expected depth in 0..128, a nonnegative offset and positive limits.")
        selectors = {key: value for key, value in (
            ("name", name), ("role", role), ("automation_id", automation_id),
        ) if value is not None}
        if state is not None:
            if unknown := set(state).difference(_STATE_FIELDS):
                raise ValueError(f"Unknown state selectors {sorted(unknown)}.")
            selectors.update(state)
        if isinstance(ancestor, str):
            ancestor = {"name": ancestor}
        if ancestor is not None and (unknown := set(ancestor).difference(_SELECTOR_FIELDS)):
            raise ValueError(f"Unknown ancestry selectors {sorted(unknown)}.")
        if fields is not None:
            if isinstance(fields, str):
                raise TypeError("fields must be a sequence of field names.")
            fields = tuple(fields)
            if unknown := set(fields).difference(_FIELDS):
                raise ValueError(f"Unknown control fields {sorted(unknown)}.")
        backend = _uia()
        rows = []
        visited = seen = 0
        more = False
        incomplete = None
        try:
            root = self._root(backend, deadline)
            for reading in backend.walk(root, deadline, depth):
                if visited == scan_limit:
                    incomplete = "scan_limit"
                    break
                visited += 1
                if not reading.matches(selectors):
                    continue
                if ancestor is not None and not any(item.matches(ancestor) for item in reading.ancestors):
                    continue
                if seen < offset:
                    seen += 1
                    continue
                if len(rows) == limit:
                    more = True
                    break
                if fields is None:
                    rows.append(Element(self, self._ref(reading), reading.element))
                else:
                    rows.append({field: self._ref(reading) if field == "ref" else reading.read(field)
                                 for field in fields})
        except _ProviderDeadline:
            incomplete = "provider_timeout"
        return QueryResult(
            rows, offset=offset, visited=visited, truncated=bool(more or incomplete),
            next_offset=offset + len(rows) if more else None, incomplete_reason=incomplete,
        )

    def query(self, *, fields=_DEFAULT_FIELDS, timeout_ms=_QUERY_MS, **selectors):
        self.context.observe("window.query")
        if fields is None:
            fields = _DEFAULT_FIELDS
        return self._scan(fields=fields, deadline=_deadline(timeout_ms), **selectors)

    def _find(self, deadline, *, depth=12, scan_limit=2000, **selectors):
        matches = self._scan(depth=depth, limit=2, scan_limit=scan_limit, deadline=deadline, **selectors)
        if len(matches) > 1:
            raise AmbiguousElementError("More than one control matched.", candidates=[item.ref for item in matches])
        if matches.incomplete_reason:
            raise UIAError("The control scan ended before uniqueness could be established.",
                           reason=matches.incomplete_reason, candidates=[item.ref for item in matches])
        return matches[0] if matches else None

    def find(self, *, timeout_ms=_QUERY_MS, **selectors):
        self.context.observe("window.find")
        match = self._find(_deadline(timeout_ms), **selectors)
        if match is None:
            raise ElementNotFoundError("No control matched the selectors.")
        return match

    def element(self, ref, *, timeout_ms=_QUERY_MS):
        self.context.observe("window.element")
        identity = self.context.get("element", ref)
        if identity["window_identity"] != self._identity:
            raise StaleElementError("The control reference belongs to a different window.", element_ref=ref)
        backend = _uia()
        deadline = _deadline(timeout_ms)
        try:
            parent = self._root(backend, deadline)
            ancestors = []
            state = {"batch": True}
            for child_index in identity["path"]:
                children = backend.children(parent, deadline, state, properties=False)
                child, cached = next(islice(children, child_index, None), (None, None))
                if not child:
                    break
                reading = _ControlReading(backend, child, deadline, child_index, tuple(ancestors), cached)
                parent = child
                ancestors.append(reading)
            else:
                actual = reading.identity()
                if all((identity.get(key) or "") == (value or "") for key, value in actual.items()):
                    return Element(self, ref, reading.element)
        except _ProviderDeadline as error:
            raise UIAError("The provider timed out while locating the control.", element_ref=ref) from error
        raise StaleElementError("The referenced control moved, closed or was replaced.", element_ref=ref)

    def _wait(self, expectation, timeout_ms, poll_ms, check):
        self.context.observe(f"window.wait_for_{expectation}")
        deadline = _deadline(timeout_ms)
        _deadline(poll_ms)
        while True:
            try:
                done, result = check(deadline)
                if done:
                    return result
            except (_ProviderDeadline, StaleElementError):
                pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise WaitTimeoutError(
                    f"Timed out waiting for {expectation.replace('_', ' ')}.",
                    window_ref=self.ref, expectation=expectation,
                    focus=self.desktop._focused_window(), owned_dialogs=self._dialog_rows(),
                )
            time.sleep(min(remaining, poll_ms / 1000))

    def wait_for_control(self, *, timeout_ms=3000, poll_ms=100, **selectors):
        def check(deadline):
            result = self._wait_find(deadline, selectors)
            return result is not None, result

        return self._wait("control", timeout_ms, poll_ms, check)

    def _wait_find(self, deadline, selectors):
        try:
            return self._find(deadline, **selectors)
        except UIAError as error:
            if error.details.get("reason") == "provider_timeout":
                raise _ProviderDeadline from error
            raise

    def wait_for_value(self, expected, *, timeout_ms=3000, poll_ms=100, **selectors):
        def check(deadline):
            control = self._wait_find(deadline, selectors)
            if control is None:
                return False, None
            value = control._read("value", deadline)
            return _matches(value, expected), value

        return self._wait("value", timeout_ms, poll_ms, check)

    def wait_for_owned_dialog(self, *, title=None, timeout_ms=3000, poll_ms=100):
        def check(_):
            self.validate()
            candidates = [row for row in self._dialog_rows() if title is None or _matches(row["title"], title)]
            if not candidates:
                return False, None
            foreground = _foreground(_native())
            active = next((row for row in candidates if row["hwnd"] == foreground), None)
            if active is not None:
                row = active
            elif len(candidates) == 1:
                row = candidates[0]
            else:
                raise AmbiguousWindowError("More than one owned window matched.", candidates=candidates)
            if row["ref"] is None:
                raise DesktopError("Windows would not allow an identity marker on the dialog.", window=row)
            return True, self.desktop.bind(row["ref"])

        return self._wait("owned_dialog", timeout_ms, poll_ms, check)

    def wait_for_popup(self, *, present=True, timeout_ms=3000, poll_ms=100):
        def check(_):
            self.validate()
            rows = self._popups()
            return bool(rows) == bool(present), [self.desktop._record(row) for row in rows]

        return self._wait("popup", timeout_ms, poll_ms, check)

    def wait_for_focus(self, *, focused=True, timeout_ms=3000, poll_ms=100, **selectors):
        def check(deadline):
            self.validate()
            active = _foreground(_native()) == self.hwnd
            if selectors and active:
                element = self._wait_find(deadline, selectors)
                active = element is not None and element._read("focused", deadline)
            return bool(active) == bool(focused), self.desktop._focused_window()

        return self._wait("focus", timeout_ms, poll_ms, check)

    def wait_for_disappearance(self, *, timeout_ms=3000, poll_ms=100, **selectors):
        def check(deadline):
            try:
                self.validate()
                if selectors:
                    return self._wait_find(deadline, selectors) is None, True
            except StaleWindowError:
                return True, True
            return False, None

        return self._wait("disappearance", timeout_ms, poll_ms, check)

    def verify_input_target(self, x=None, y=None):
        assert_interactive()
        row = self.validate()
        native = _native()
        foreground = _foreground(native)
        # An open menu or drop-down list takes pointer input while its host keeps the foreground.
        family = {foreground}
        if foreground and (foreground != self.hwnd or x is not None or y is not None):
            family.update(popup["hwnd"] for popup in _popup_rows(foreground))
        if (
            self.hwnd not in family or not row["visible"] or row["minimized"]
            or not native.gui.IsWindowEnabled(self.hwnd)
        ):
            raise InputTargetError(
                "The bound window is not the active, enabled foreground window.",
                window_ref=self.ref, foreground_hwnd=foreground,
            )
        if x is None and y is None:
            return
        x, y = _point(x, y)
        targets = family if foreground == self.hwnd else {self.hwnd}
        focus = native.gui_focus()
        if focus and focus.capture and native.gui.GetAncestor(focus.capture, 2) not in family:
            raise InputTargetError("A different window owns mouse capture.", window_ref=self.ref,
                                   capture_hwnd=focus.capture)
        hit = native.gui.WindowFromPoint((x, y))
        root = native.gui.GetAncestor(hit, 2) if hit else None  # GA_ROOT
        if root not in targets:
            raise InputTargetError(
                "The intended point belongs to a different window or is outside the target.",
                window_ref=self.ref, point=[x, y], hit_hwnd=hit,
            )
        # WindowFromPoint can skip disabled windows. Check the visible windows
        # above the target as well, so those overlays cannot receive a stale click.
        for hwnd in native.z_order():
            if hwnd == root:
                break
            if native.visible(hwnd) and not native.gui.IsIconic(hwnd):
                left, top, right, bottom = native.on_screen_bounds(hwnd)
                if left <= x < right and top <= y < bottom:
                    raise InputTargetError(
                        "Another visible window overlaps the intended point.",
                        window_ref=self.ref, point=[x, y], hit_hwnd=hwnd,
                    )
        self.validate()
        if _foreground(native) != foreground:
            raise InputTargetError("Foreground focus changed during hit testing.", window_ref=self.ref)

    def focus(self, *, timeout_ms=1000):
        deadline = _deadline(timeout_ms)
        assert_interactive()
        row = self.validate()
        native = _native()
        if not row["visible"] or not native.gui.IsWindowEnabled(self.hwnd):
            raise InputTargetError("The bound window cannot receive focus.", window_ref=self.ref)
        if row["minimized"] or native.gui.GetForegroundWindow() != self.hwnd:
            self.context.observe("window.focus", effect=True)
            if row["minimized"]:
                native.show_window(self.hwnd, 9)  # SW_RESTORE
            native.request_foreground(self, deadline)
        while _foreground(native) != self.hwnd or native.gui.IsIconic(self.hwnd):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise InputTargetError(
                    "Windows did not activate the bound window.", window_ref=self.ref,
                    foreground_hwnd=_foreground(native),
                )
            time.sleep(min(remaining, 0.02))
        self.verify_input_target()
        return self.validate()

    def _expect_bounds(self, expected_bounds):
        if expected_bounds is not None and tuple(expected_bounds) != self.bounds():
            raise InputTargetError("The target changed bounds before dispatch.", window_ref=self.ref)

    def _pointer(self, x, y):
        x, y = _point(x, y)
        self.verify_input_target(x, y)
        if not _native().cursor(x, y) or _native().gui.GetCursorPos() != (x, y):
            raise InputTargetError("Windows did not move the cursor to the intended point.", point=[x, y])
        self.verify_input_target(x, y)

    def dispatch_click(self, x, y, *, expected_bounds=None, button="left", double=False):
        if button not in _BUTTONS:
            raise ValueError(f"button must be one of {', '.join(_BUTTONS)}.")
        self.context.observe("window.click.verify")
        self._pointer(x, y)
        self._expect_bounds(expected_bounds)
        if _native().gui.GetCursorPos() != (x, y):
            raise InputTargetError("The pointer moved before dispatch.", point=[x, y])
        self.context.observe("window.click", effect=True)
        down, up = _BUTTONS[button]
        _native().dispatch([_mouse(down), _mouse(up)] * (2 if double else 1))
        return {"status": "dispatched", "screen": [x, y]}

    def dispatch_hover(self, x, y, *, expected_bounds=None):
        self.context.observe("window.hover.verify")
        x, y = _point(x, y)
        self.verify_input_target(x, y)
        self._expect_bounds(expected_bounds)
        self.context.observe("window.hover", effect=True)
        self._pointer(x, y)
        return {"status": "dispatched", "screen": [x, y]}

    def click(self, x, y, *, button="left", double=False, frame_id=None):
        if frame_id is not None:
            from .vision import click

            return click(self.context, self, frame_id, x, y, button=button, double=double)
        return self.dispatch_click(x, y, button=button, double=double)

    def hover(self, x, y, *, frame_id=None):
        if frame_id is not None:
            from .vision import click

            return click(self.context, self, frame_id, x, y, hover=True)
        return self.dispatch_hover(x, y)

    def scroll(self, x, y, delta, *, horizontal=False):
        if isinstance(delta, bool) or not isinstance(delta, int) or not -(2**31) <= delta < 2**31:
            raise ValueError("Wheel delta must be a signed 32-bit integer in Win32 wheel units.")
        self._pointer(x, y)
        if delta:
            self.context.observe("window.scroll", effect=True)
            _native().dispatch([_mouse(0x1000 if horizontal else 0x0800, delta & 0xFFFFFFFF)])
        return {"status": "dispatched", "screen": [x, y]}

    def drag(self, x, y, to_x, to_y):
        to_x, to_y = _point(to_x, to_y)
        self.verify_input_target(to_x, to_y)
        self._pointer(x, y)
        self.verify_input_target(to_x, to_y)
        native = _native()
        left, top, width, height = (native.system_metric(index) for index in (76, 77, 78, 79))
        if not (left <= to_x < left + width and top <= to_y < top + height):
            raise InputTargetError("The drag destination is outside the virtual screen.", point=[to_x, to_y])
        absolute_x = ((to_x - left) * 65536 + 32768) // width
        absolute_y = ((to_y - top) * 65536 + 32768) // height
        move = _Input(kind=0, mouse=_MouseInput(dx=absolute_x, dy=absolute_y, flags=0xC001))
        self.context.observe("window.drag", effect=True)
        native.dispatch([_mouse(0x0002), move, _mouse(0x0004)])
        return {"status": "dispatched", "screen": [to_x, to_y]}

    def type_text(self, text):
        if not isinstance(text, str):
            raise TypeError("text must be a string.")
        unicode_bytes = text.encode("utf-16-le")
        scans = [int.from_bytes(unicode_bytes[index:index + 2], "little")
                 for index in range(0, len(unicode_bytes), 2)]
        events = [_keyboard(0, scan, flags) for scan in scans for flags in (0x0004, 0x0006)]
        self.verify_input_target()
        if events:
            self.context.observe("window.type_text", effect=True)
            _native().dispatch(events)
        return {"status": "dispatched"}

    def shortcut(self, chord):
        events = _shortcut(chord)
        self.verify_input_target()
        self.context.observe("window.shortcut", effect=True)
        _native().dispatch(events)
        return {"status": "dispatched"}


def _point(x, y):
    if any(isinstance(n, bool) or not isinstance(n, int) or not -(2**31) <= n < 2**31 for n in (x, y)):
        raise ValueError("Screen coordinates must be signed 32-bit integers.")
    return x, y


_BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_MODIFIERS = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B}
_KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "escape": 0x1B, "esc": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
    "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E,
    **{f"f{index}": 0x6F + index for index in range(1, 25)},
    **{char.lower(): ord(char) for char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
}
_EXTENDED_KEYS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B}


def _shortcut(chord):
    if not isinstance(chord, str):
        raise TypeError("chord must be a string such as 'Ctrl+Shift+S'.")
    *modifiers, key = [part.strip().lower() for part in chord.split("+")]
    if key not in _KEYS or any(part not in _MODIFIERS for part in modifiers):
        raise ValueError("Pass one chord with optional Ctrl, Shift, Alt or Win modifiers.")
    if len(set(modifiers)) != len(modifiers):
        raise ValueError("Shortcut modifiers must be unique.")
    keys = [_MODIFIERS[name] for name in modifiers] + [_KEYS[key]]
    flags = [int(key in _EXTENDED_KEYS) for key in keys]
    downs = [_keyboard(key, flags=flag) for key, flag in zip(keys, flags)]
    ups = [_keyboard(key, flags=flag | 2) for key, flag in reversed(list(zip(keys, flags)))]
    return downs + ups


class Element:
    def __init__(self, window, ref, element):
        self.window = window
        self.ref = ref
        self._element = element

    def _read(self, field, deadline):
        self.window.validate()
        return _ControlReading(_uia(), self._element, deadline, 0, ()).read(field)

    def read(self, field, *, timeout_ms=_UIA_CALL_MS):
        if field not in _FIELDS - {"ref", "ancestry", "depth"}:
            raise ValueError(f"Unknown live control field {field!r}.")
        self.window.context.observe(f"element.read.{field}")
        try:
            return self._read(field, _deadline(timeout_ms))
        except _ProviderDeadline as error:
            raise UIAError("The control read exceeded the provider deadline.", element_ref=self.ref) from error

    @property
    def value(self):
        return self.read("value")

    @property
    def name(self):
        return self.read("name")

    @property
    def role(self):
        return self.read("role")

    def _perform(self, action, patterns, method, args=(), *, timeout_ms):
        assert_interactive()
        deadline = _deadline(timeout_ms)
        self.window.validate()
        backend = _uia()
        try:
            for pattern_name in patterns:
                pattern = backend.pattern(self._element, pattern_name, deadline)
                if pattern:
                    arguments = args
                    if action == "set_value":
                        convert = float if pattern_name == "RangeValue" else str
                        arguments = (convert(args[0]),)
                    self.window.validate()
                    self.window.context.observe(f"element.{action}", effect=True)
                    backend.call(deadline, getattr(pattern, method), *arguments)
                    return {"status": "dispatched", "element_ref": self.ref}
        except _ProviderDeadline as error:
            raise UIAError("The UI Automation action exceeded the provider deadline.", element_ref=self.ref) from error
        raise UIAError("The control does not support the requested UI Automation pattern.",
                       element_ref=self.ref, patterns=list(patterns))

    def invoke(self, *, timeout_ms=_UIA_CALL_MS):
        return self._perform("invoke", ("Invoke",), "Invoke", timeout_ms=timeout_ms)

    def select(self, *, timeout_ms=_UIA_CALL_MS):
        return self._perform("select", ("SelectionItem",), "Select", timeout_ms=timeout_ms)

    def toggle(self, *, timeout_ms=_UIA_CALL_MS):
        return self._perform("toggle", ("Toggle",), "Toggle", timeout_ms=timeout_ms)

    def set_value(self, value, *, timeout_ms=_UIA_CALL_MS):
        return self._perform("set_value", ("Value", "RangeValue"), "SetValue", (value,), timeout_ms=timeout_ms)

    def expand(self, *, timeout_ms=_UIA_CALL_MS):
        return self._perform("expand", ("ExpandCollapse",), "Expand", timeout_ms=timeout_ms)

    def collapse(self, *, timeout_ms=_UIA_CALL_MS):
        return self._perform("collapse", ("ExpandCollapse",), "Collapse", timeout_ms=timeout_ms)

    def _center(self, timeout_ms):
        self.window.context.observe("element.read.bounds")
        try:
            left, top, right, bottom = self._read("bounds", _deadline(timeout_ms))
        except _ProviderDeadline as error:
            raise UIAError("The control read exceeded the provider deadline.", element_ref=self.ref) from error
        if right <= left or bottom <= top:
            raise InputTargetError("The control has no on-screen area.", element_ref=self.ref)
        return (left + right) // 2, (top + bottom) // 2

    def click(self, *, button="left", double=False, timeout_ms=_UIA_CALL_MS):
        """Click the centre of the control with verified pointer input."""
        return {**self.window.dispatch_click(*self._center(timeout_ms), button=button, double=double),
                "element_ref": self.ref}

    def hover(self, *, timeout_ms=_UIA_CALL_MS):
        return {**self.window.dispatch_hover(*self._center(timeout_ms)), "element_ref": self.ref}

    def focus(self, *, timeout_ms=_UIA_CALL_MS):
        deadline = _deadline(timeout_ms)
        assert_interactive()
        self.window.validate()
        backend = _uia()
        self.window.context.observe("element.focus", effect=True)
        try:
            backend.call(deadline, self._element.SetFocus)
            while not self._read("focused", deadline):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _ProviderDeadline
                time.sleep(min(remaining, 0.02))
        except _ProviderDeadline as error:
            raise InputTargetError("The control did not gain keyboard focus before the deadline.",
                                   element_ref=self.ref) from error
        self.window.verify_input_target()
        return {"status": "focused", "element_ref": self.ref}
