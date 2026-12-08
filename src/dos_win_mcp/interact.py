"""Numbered observations of a window, and single actions on what an observation shows."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import io
import re
import time

from PIL import Image, ImageChops

from . import vision
from .desktop import (
    InputTargetError, StaleElementError, StaleWindowError, UIAError, Window,
    _deadline, _foreground, _native, _popup_rows, _ProviderDeadline, _uia,
)


ACTIONS = (
    "click", "double_click", "right_click", "middle_click", "hover", "scroll", "set_text", "type", "key",
    "select", "toggle", "expand", "collapse", "invoke", "focus",
)
AFTER = ("full", "changed", "text", "none")
UNTIL = ("settled", "changed", "window", "closed", "text", "gone")
_UNMET = {"changed": "unchanged", "window": "no_window", "closed": "window_open", "text": "text_absent",
          "gone": "text_present"}
_POINTER = {
    "click": {}, "double_click": {"double": True},
    "right_click": {"button": "right"}, "middle_click": {"button": "middle"},
}
_STEP = ("action", "mark", "x", "y", "text", "keys", "amount", "horizontal", "until")
_MAX_STEPS = 30
_NEEDS_MARK = frozenset({"set_text", "select", "toggle", "expand", "collapse", "invoke"})
_ROLES = frozenset({
    "Button", "CheckBox", "ComboBox", "DataItem", "Document", "Edit", "Hyperlink", "ListItem", "MenuItem",
    "RadioButton", "Slider", "Spinner", "SplitButton", "TabItem", "TreeItem",
})
_CHROME = frozenset({"TitleBar", "ScrollBar"})  # Caption buttons and scroll arrows crowd every list.
_VALUED = frozenset({"ComboBox", "DataItem", "Document", "Edit", "Slider", "Spinner"})
_SELECTABLE = frozenset({"DataItem", "ListItem", "RadioButton", "TabItem", "TreeItem"})
_EXPANDABLE = frozenset({"ComboBox", "MenuItem", "SplitButton", "TreeItem"})
_TOGGLES = {0: "off", 1: "on", 2: "mixed"}
_SLOW = "The control did not answer in time. The action may still have taken effect."
# A WPF item container without a name of its own reports its .NET type, such as Autodesk.Windows.RibbonButton.
_TYPE_NAME = re.compile(r"[A-Z]\w+(\.[A-Z]\w+)+")


def _display(data):
    """Say so when the guest display is too small for vision to work on."""
    left, top, right, bottom = vision._desktop_bounds()
    if right - left < 1920 or bottom - top < 1080:
        data["warning"] = f"The guest display is {right - left}x{bottom - top}, below the 1920x1080 minimum."
    return data


@dataclass(frozen=True)
class Observation:
    """What a script emits after looking: `emit.data(o.data)` and, when present, `emit.image(o.frame)`."""
    data: dict
    frame: vision.Capture | None = None


def _clip(text, limit=60):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _detail(reading, role):
    """Describe the state a person would read off the control."""
    parts = []
    if role in _VALUED:
        value = reading.read("value")
        if value not in (None, ""):
            parts.append(f'= "{_clip(value)}"')
    flags = []
    if not reading.read("enabled"):
        flags.append("disabled")
    if role == "CheckBox":
        flags.append(_TOGGLES.get(reading.read("toggle_state"), ""))
    if role in _SELECTABLE and reading.read("selected"):
        flags.append("selected")
    if role in _EXPANDABLE and reading.read("expand_state") in ("expanded", "collapsed"):
        flags.append(reading.read("expand_state"))
    flags = [flag for flag in flags if flag]
    if flags:
        parts.append(f"({', '.join(flags)})")
    return " ".join(parts)


def _survey(desktop, app, crop, roles, limit, deadline, popups_only=False, scan_limit=4000):
    """List the visible controls of a window and its popups that fall inside the frame.

    Popups come first. They are small, and they are what the last action opened.
    """
    backend = _uia()
    hosts = []
    for popup in app._popups():
        record = desktop._record(popup)
        if record["ref"] is not None:
            hosts.append(desktop.bind(record["ref"]))
    if not popups_only:
        hosts.append(app)
    found, seen, visited, incomplete = [], set(), 0, None
    for host in hosts:
        try:
            for reading in backend.walk(host._root(backend, deadline), deadline, 32):
                visited += 1
                if visited > scan_limit:
                    incomplete = "scan_limit"
                    break
                role = reading.read("role")
                if role not in roles or any(parent.read("role") in _CHROME for parent in reading.ancestors):
                    continue
                if role == "Button" and reading.ancestors and reading.ancestors[-1].read("role") == "ComboBox":
                    continue  # The drop-down arrow duplicates its combo box.
                if _TYPE_NAME.fullmatch(reading.read("name") or ""):
                    continue
                bounds = reading.read("bounds")
                if not reading.read("visible") or min(vision._size(vision._intersection(tuple(bounds), crop))) <= 0:
                    continue
                key = (role, reading.read("name"), tuple(bounds))
                if key not in seen:  # An open menu's items appear under both the window and the popup.
                    seen.add(key)
                    found.append((host, reading))
        except _ProviderDeadline:
            incomplete = "provider_timeout"
        except (StaleElementError, StaleWindowError):
            incomplete = incomplete or "changed_during_scan"
        if incomplete in ("provider_timeout", "scan_limit"):
            break
    rows = []
    describe_by = max(deadline, time.monotonic() + 2)  # Whatever the scan found still gets described.
    for host, reading in found[:limit]:
        reading.deadline = describe_by
        role = reading.read("role")
        try:
            rows.append({
                "ref": host._ref(reading), "window": host.ref, "role": role,
                "name": reading.read("name") or reading.read("automation_id") or "",
                "bounds": reading.read("bounds"), "detail": _detail(reading, role),
            })
        except _ProviderDeadline:
            incomplete = "provider_timeout"
            break
        except StaleElementError:
            incomplete = incomplete or "changed_during_scan"
    return rows, max(0, len(found) - len(rows)), incomplete


def _native_region(app, region):
    """A region is given in pixels of the window's whole image. Return it in the window's own pixels."""
    if region is None:
        return None
    left, top, right, bottom = vision._pixel_integers(region, 4, "region")
    shown = vision._size(vision._intersection(vision._desktop_bounds(), tuple(app.bounds())))
    factor = vision.look_scale(shown, vision._window_dpi(app))
    return [round(value / factor) for value in (left, top, right, bottom)]


def _desktop_view(desktop, image):
    native = _native()
    foreground = _foreground(native)
    windows = []
    for row in desktop.windows():
        if row["class_name"] in ("Progman", "WorkerW") or not (row["title"] or row["hwnd"] == foreground):
            continue
        entry = {"ref": row["ref"], "title": row["title"], "class_name": row["class_name"], "pid": row["pid"]}
        if row["hwnd"] == foreground:
            entry["foreground"] = True
        if row["owner_hwnd"]:
            entry["owned"] = True
        if row["minimized"]:
            entry["minimized"] = True
        windows.append(entry)
    data = _display({"outcome": "observed", "windows": windows})
    if not image:
        return Observation(data)
    frame = vision.capture(desktop.context, fit="look")
    return Observation({**data, "image": frame.metadata["dimensions"]}, frame)


def _window_view(desktop, app, *, region=None, image=True, marks=True, limit=80, roles=None, scan_ms=4000,
                 popups_only=False):
    """Capture one window with its controls numbered. Returns the data and the full frame.

    The whole window is sent at the size a display at 100% scaling would show it. A `region`, in
    pixels of that image, is sent with the pixels of the screen. `popups_only` skips the window's own controls, for a window whose last scan ran out of time.
    """
    native = _native()
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        raise ValueError("limit must be a nonnegative integer.")
    chosen = frozenset(roles) if roles else (_ROLES if image else _ROLES | {"Text"})
    note = {"region": list(region) if region is not None else None, "marks": bool(marks),
            "limit": limit, "roles": sorted(roles) if roles else None, "slow": bool(popups_only)}
    deadline = _deadline(scan_ms)  # One scan budget, however often the window has to be captured.
    for attempt in range(2):
        row = app.validate()
        part = _native_region(app, region)
        crop = vision._capture_bounds(vision._desktop_bounds(), tuple(app.bounds()), part, app.popup_snapshot())
        rows, more, incomplete = (_survey(desktop, app, crop, chosen, limit, deadline, popups_only)
                                  if limit else ([], 0, None))
        note["slow"] = bool(popups_only or incomplete == "provider_timeout")
        if popups_only:
            incomplete = "slow_window"
        try:
            frame = vision.capture(desktop.context, app, region=part, marks=rows, note=note,
                                   fit="look" if part is None else "detail")
            break
        except RuntimeError:  # The window moved or a popup closed between the scan and the grab.
            if attempt:
                raise
            time.sleep(0.1)
    metadata = frame.metadata
    window = {"ref": app.ref, "title": row["title"], "class_name": row["class_name"]}
    foreground = _foreground(native)
    if foreground != app.hwnd and not any(popup["hwnd"] == app.hwnd for popup in _popup_rows(foreground)):
        window["foreground"] = False
    if not native.gui.IsWindowEnabled(app.hwnd):
        window["enabled"] = False
    data = {
        "outcome": "observed", "window": window, "frame_id": metadata["frame_id"],
        "image": metadata["dimensions"],
        "controls": [" ".join(filter(None, (str(entry["number"]), entry["role"], f'"{_clip(entry["name"])}"',
                                           entry.get("detail")))) for entry in metadata["legend"]],
    }
    if more:
        data["more_controls"] = more
    if incomplete:
        data["incomplete"] = incomplete
    if metadata["popups"]:
        data["popups"] = len(metadata["popups"])
    dialogs = [{"ref": dialog["ref"], "title": dialog["title"]} for dialog in app._dialog_rows()]
    if dialogs:
        data["dialogs"] = dialogs
    if not marks and metadata["marked"]:
        frame = vision.Capture(vision.frame(desktop.context, metadata["frame_id"], clean=True).png, metadata)
    return _display(data), frame


def _front(app):
    """Bring a window to the foreground, unless it is an open popup of the foreground window."""
    if not any(popup["hwnd"] == app.hwnd for popup in _popup_rows(_foreground(_native()))):
        app.focus()


def observe(desktop, window=None, *, region=None, image=None, marks=True, limit=80, roles=None,
            focus=True, scan_ms=4000) -> Observation:
    """Look at the desktop (its windows) or at one window (a numbered screenshot and its controls).

    A window is brought to the foreground first, so that nothing covers it in the screenshot.
    """
    desktop.context.observe("desktop.observe")
    if window is None:
        return _desktop_view(desktop, bool(image))
    app = window if isinstance(window, Window) else desktop.bind(window)
    if focus:
        try:
            _front(app)
        except InputTargetError:
            pass  # A window disabled by its dialog still shows what is on screen.
    image = True if image is None else bool(image)
    data, frame = _window_view(desktop, app, region=region, image=image, marks=marks, limit=limit,
                               roles=roles, scan_ms=scan_ms)
    if not image:
        data.pop("image")
    return Observation(data, frame if image else None)


def _pattern(call):
    """Run a UI Automation pattern action. Say whether it ran, is unsupported, or did not answer."""
    try:
        call()
        return "done"
    except UIAError as error:
        if "patterns" in error.details:
            return "unsupported"
        if isinstance(error.__cause__, _ProviderDeadline):
            return "slow"  # A handler that opens a modal window answers only once it closes.
        raise


def _alive(window):
    try:
        window.validate()
        return True
    except StaleWindowError:
        return False


def _settle(settle_ms, pause=0.1, poll=0.08):
    """Wait until the foreground window and its popups stop changing."""
    native = _native()
    end = time.monotonic() + settle_ms / 1000
    time.sleep(min(pause, settle_ms / 1000))
    last = None
    while True:
        foreground = _foreground(native)
        state = (foreground, tuple(sorted(row["hwnd"] for row in _popup_rows(foreground))))
        if state == last or time.monotonic() >= end:
            return
        last = state
        time.sleep(poll)


def _now():
    return round(time.monotonic() * 1000)


class _Watch:
    """Follows a window for change: its pixels, its popups, the foreground window, and whether it is busy.

    Once the window closes, or another window takes the foreground, that window is followed too.
    """

    def __init__(self, desktop, app, region=None):
        self.desktop, self.app, self.native = desktop, app, _native()
        try:
            self.region = _native_region(app, region) if app is not None else None
        except StaleWindowError:
            self.region = None
        self.start = self.active = _now()  # `active` is the last moment of change or busyness.
        self.changed, self.fronts = False, {}
        self.shape, self.image = self._sample()
        self.busy = self._busy()

    def _sample(self):
        display = vision._desktop_bounds()
        foreground = _foreground(self.native)
        box, popups, alive = None, (), False
        try:
            if self.app is not None:
                popups = tuple(map(tuple, self.app.popup_snapshot()))
                box = vision._capture_bounds(display, tuple(self.app.bounds()), self.region, popups)
                alive = True
        except StaleWindowError:
            popups = ()
        except ValueError:  # A minimized window has no pixels.
            alive = True
        front = self.desktop._focused_window() if self.region is None or not alive else None
        if front and front["ref"] is not None and not (alive and front["hwnd"] == self.app.hwnd):
            try:
                if front["ref"] not in self.fronts:
                    self.fronts[front["ref"]] = self.desktop.bind(front["ref"])
                other = vision._intersection(display, tuple(self.fronts[front["ref"]].bounds()))
                if min(vision._size(other)) > 0:
                    box = other if box is None else (min(box[0], other[0]), min(box[1], other[1]),
                                                     max(box[2], other[2]), max(box[3], other[3]))
            except StaleWindowError:
                pass
        return (alive, foreground, popups, box), (vision._grab(box) if box else None)

    @staticmethod
    def _differ(first, second):
        """Whether two grabs differ by more than a blinking text caret."""
        if first is None or second is None:
            return first is not second
        if first.size != second.size:
            return True
        box = ImageChops.difference(first.convert("RGB"), second.convert("RGB")).getbbox()
        return bool(box) and not (box[2] - box[0] <= 4 and box[3] - box[1] <= 64)

    def since(self, context, frame_id):
        """Count what already differs from an earlier frame of the window as change."""
        record = context.get("frame", frame_id)
        box, pixels = self.shape[3], vision._native(record)
        if pixels is None or box is None or self.image is None:
            return
        shared = vision._intersection(tuple(record["crop"]), box)
        if min(vision._size(shared)) <= 0:
            self.changed = True  # The window moved off where the frame saw it.
            return
        with Image.open(io.BytesIO(context.get_blob(pixels))) as earlier:
            origin = record["crop"]
            then = earlier.crop((shared[0] - origin[0], shared[1] - origin[1],
                                 shared[2] - origin[0], shared[3] - origin[1]))
            now = self.image.crop((shared[0] - box[0], shared[1] - box[1], shared[2] - box[0], shared[3] - box[1]))
            self.changed = self.changed or self._differ(then, now)

    def poll(self):
        shape, image = self._sample()
        now = _now()
        if shape != self.shape or self._differ(self.image, image):
            self.changed, self.active = True, now
        self.shape, self.image = shape, image
        self.busy = self._busy()
        if self.busy:
            self.active = now

    def _busy(self):
        """Say why the watched windows are not ready for input, if they are not."""
        alive, foreground, _, box = self.shape
        handles = dict.fromkeys(filter(None, (self.app.hwnd if alive else None, foreground)))
        if not all(self.native.responsive(hwnd) for hwnd in handles):
            return "not_responding"
        pointer = self.native.busy_pointer()
        if pointer and box and box[0] <= pointer[0] < box[2] and box[1] <= pointer[1] < box[3]:
            return "busy_cursor"
        return None

    def until(self, happened, timeout_ms, quiet_ms, interrupted=None, poll_ms=100):
        """Poll until `happened()` has been true and the screen has then been quiet for `quiet_ms`.

        Returns the wait report: whether the condition was met, how long it took, whether anything
        changed, and on a timeout what was still going on. A quiet screen on which `interrupted()`
        holds ends the wait early, unmet.
        """
        deadline, seen, cut = self.start + timeout_ms, False, False
        while True:
            if not seen and happened():
                seen = True
                self.poll()  # The condition often arrives with a change the last poll was too early for.
            now = _now()
            quiet = not self.busy and now - self.active >= quiet_ms
            met = seen and quiet
            cut = not seen and quiet and interrupted is not None and bool(interrupted())
            if met or cut or now >= deadline:
                break
            # Look again at the moment the screen will have been quiet for long enough, if that is sooner.
            due = self.active + quiet_ms - now
            time.sleep(max(10, min(poll_ms, deadline - now, due if due > 0 else poll_ms)) / 1000)
            self.poll()
        report = {"met": met, "ms": now - self.start, "changed": self.changed}
        if not met:
            report["still"] = (seen and (self.busy or "changing")) or None
        if cut:
            report["interrupted"] = True
        return report


def _limits(timeout_ms, quiet_ms):
    for name, value, most in (("timeout_ms", timeout_ms, 300000), ("quiet_ms", quiet_ms, 10000)):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= most:
            raise ValueError(f"{name} must be an integer from 0 to {most}. Call wait again to keep waiting.")


def _titled(desktop, title, foreground):
    """Bind the open window whose title contains the text, preferring the foreground one."""
    needle = title.casefold()
    rows = [row for row in desktop.windows() if row["ref"] is not None and needle in row["title"].casefold()]
    rows.sort(key=lambda row: row["hwnd"] != foreground)
    for row in rows:
        try:
            return desktop.bind(row["ref"])
        except StaleWindowError:
            continue
    return None


def _shows(app, text):
    """Whether a control name in the window contains the text. None when the scan could not tell."""
    needle = text.casefold()
    try:
        found = app.query(name=lambda value: needle in (value or "").casefold(), fields=("name",), limit=1,
                          timeout_ms=2000)
    except StaleWindowError:
        return False
    except (StaleElementError, UIAError):
        return None
    return True if found else (None if found.incomplete_reason else False)


def wait(desktop, until="settled", *, frame_id=None, window=None, title=None, text=None, region=None,
         timeout_ms=30000, quiet_ms=400, after="full") -> Observation:
    """Wait for something to happen on screen, then look. The reply says whether it happened.

    Every condition also waits for the screen to go quiet: no pixel or popup change, a responsive
    window and no wait cursor for `quiet_ms`. `settled` is that alone. `changed` needs a change first,
    measured from `frame_id` when one is given. `window` needs an open window whose title contains
    `title`, `closed` needs the window gone, and `text` or `gone` need a control name containing `text`
    to be present or absent. Those four end early, with outcome `interrupted`, when another window
    takes the foreground instead: an error dialog is an answer too.
    """
    context = desktop.context
    context.observe("desktop.wait")
    if until not in UNTIL:
        raise ValueError(f"until must be one of {', '.join(UNTIL)}.")
    if after not in AFTER:
        raise ValueError(f"after must be one of {', '.join(AFTER)}.")
    _limits(timeout_ms, quiet_ms)
    if until == "window" and not title:
        raise ValueError("until=window needs title, a part of the window title to wait for.")
    if until in ("text", "gone") and not text:
        raise ValueError(f"until={until} needs text, a part of a control name to wait for.")
    record = context.get("frame", frame_id) if frame_id is not None else None
    reference = window or (record["metadata"]["target"] if record else None)
    note = dict((record or {}).get("note") or {})
    before = _foreground(_native())
    app = None
    if isinstance(reference, Window):
        app = reference
    elif reference is not None:
        try:
            app = desktop.bind(reference)
        except StaleWindowError:
            pass  # Already closed. Whatever holds the foreground is watched.
    elif until == "window":
        app = _titled(desktop, title, before)  # Already open. Follow it from the start.
    else:
        front = desktop._focused_window()
        if front is None or front["ref"] is None:
            raise ValueError("Pass a window or a frame_id. No window holds the foreground.")
        app = desktop.bind(front["ref"])
    if region is not None:
        note["region"] = list(region)
    watch = _Watch(desktop, app, region)
    if frame_id is not None:
        watch.since(context, frame_id)
    elif app is not None and after != "none" and until != "window":
        try:  # Keep what the window looked like, so that the reply can show what changed.
            note = {"region": note.get("region"), "marks": True, "limit": 80, "roles": None, "slow": False}
            frame_id = vision.capture(context, app, region=_native_region(app, region),
                                      note=note).metadata["frame_id"]
        except (RuntimeError, ValueError, StaleWindowError):
            pass
    found, checked = [], [None, None]

    def shown():
        if checked[0] is None or _now() - checked[0] >= 400:  # A control scan is slow. Pixels are polled in between.
            checked[1] = _shows(app, text) if app is not None and _alive(app) else False
            checked[0] = _now()
        return checked[1]

    def happened():
        if until == "settled":
            return True
        if until == "changed":
            return watch.changed
        if until == "closed":
            return app is None or not _alive(app)
        if until == "window":
            found[:] = [_titled(desktop, title, watch.shape[1])]
            if found[0] is not None:
                watch.app = found[0]
            return found[0] is not None
        return shown() is (until == "text")

    def interrupted():
        front = watch.shape[1]
        return bool(front) and front != before and not (app is not None and front == app.hwnd)

    report = watch.until(happened, timeout_ms, quiet_ms,
                         interrupted if until not in ("settled", "changed") else None)
    cut = report.pop("interrupted", False)
    report = {"until": until, **report, **({"still": report["still"] or _UNMET[until]} if not report["met"] else {})}
    result = {"outcome": "done" if report["met"] else "interrupted" if cut else "timeout", "wait": report}
    if after == "none":
        return Observation(result)
    if until == "window" and found and found[0] is not None:
        app, frame_id, note = found[0], None, {}
    return _look_again(desktop, app, before, frame_id, note, result, after)


def _step(step, frame_id):
    """Check one step of an act call before anything is sent, and fill in what it leaves out."""
    if not isinstance(step, Mapping):
        raise ValueError("A step is an object with an action and its target.")
    if unknown := sorted(set(step).difference(_STEP)):
        raise ValueError(f"A step takes {', '.join(_STEP)}, not {', '.join(unknown)}.")
    step = {key: step.get(key) for key in _STEP}
    action, mark, pointed = step["action"], step["mark"], step["x"] is not None
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}.")
    if step["until"] not in (None, "settled", "changed"):
        raise ValueError("until must be settled or changed. Use wait for the other conditions.")
    if (step["x"] is None) != (step["y"] is None):
        raise ValueError("Pass both x and y, as pixels of the frame image.")
    if (mark is not None or pointed) and frame_id is None:
        raise ValueError("A mark or a point needs the frame_id it was seen in.")
    if mark is not None and pointed:
        raise ValueError("Pass a mark or a point.")
    if (action in _POINTER or action in ("hover", "scroll")) and mark is None and not pointed:
        raise ValueError(f"{action} needs a mark or a point.")
    if action in _NEEDS_MARK and mark is None:
        raise ValueError(f"{action} needs a mark.")
    if action in ("set_text", "type") and step["text"] is None:
        raise ValueError(f"{action} needs text.")
    if action == "key" and step["keys"] is None:
        raise ValueError("key needs keys, such as [\"Ctrl+S\"].")
    if action == "scroll" and step["amount"] is None:
        raise ValueError("scroll needs amount, in wheel notches. Negative scrolls down or right.")
    step["horizontal"] = bool(step["horizontal"])
    return step


def act(desktop, action=None, *, steps=None, frame_id=None, mark=None, x=None, y=None, window=None, text=None,
        keys=None, amount=None, horizontal=False, after="full", settle_ms=600, until=None, wait_ms=30000,
        quiet_ms=400) -> Observation:
    """Do one thing, or several `steps` in order, to marked controls, frame points or a window, then look again.

    `until` ("settled" or "changed") waits up to `wait_ms` for the effect of the action, or of the last
    step, before looking. A step may carry an `until` of its own. A step that cannot be sent, or whose
    `until` is not met, ends the call, and the steps after it are not sent. Key and type steps without
    a target follow the application's own windows: after a step opens its dialog, they go to the dialog.
    """
    context = desktop.context
    context.observe("desktop.act")
    if after not in AFTER:
        raise ValueError(f"after must be one of {', '.join(AFTER)}.")
    if until not in (None, "settled", "changed"):
        raise ValueError("until must be settled or changed. Use wait for the other conditions.")
    _limits(wait_ms, quiet_ms)
    batch = steps is not None
    if batch:
        if action is not None or any(value is not None for value in (mark, x, y, text, keys, amount)):
            raise ValueError("Pass steps, or one action with its target.")
        if isinstance(steps, (str, Mapping)) or not 1 <= len(steps) <= _MAX_STEPS:
            raise ValueError(f"steps is a list of 1 to {_MAX_STEPS} steps.")
        plan = [_step(step, frame_id) for step in steps]
    else:
        plan = [_step({"action": action, "mark": mark, "x": x, "y": y, "text": text, "keys": keys,
                       "amount": amount, "horizontal": horizontal}, frame_id)]
    plan[-1]["until"] = plan[-1]["until"] or until
    record = context.get("frame", frame_id) if frame_id is not None else None
    reference = window or (record["metadata"]["target"] if record else None)
    if reference is None:
        raise ValueError("Pass the frame_id of a window observation, or a window reference.")
    legend = {item["number"]: item for item in record["metadata"]["legend"]} if record else {}
    for step in plan:
        if step["mark"] is not None and step["mark"] not in legend:
            raise ValueError(f"The frame has no mark {step['mark']}.")
    note = dict((record or {}).get("note") or {})
    sent = []
    report = {"outcome": "done", "action": "steps", "sent": sent} if batch else {"outcome": "done",
                                                                                 "action": plan[0]["action"]}
    native = _native()
    app = before = None

    def finish(**outcome):
        report.update(outcome)
        if after == "none":
            return Observation(report)
        if (report["outcome"] == "done" or sent) and "wait" not in report:
            _settle(settle_ms)
        return _look_again(desktop, app, before, frame_id, note, report, after)

    def send(step, entry, host, first):
        """Send one step to `host`, the window its input goes to. Return why it was not sent, and its watch."""
        nonlocal before
        action, x, y = step["action"], step["x"], step["y"]
        element = owner = watch = result = None
        if entry is not None:
            try:
                owner = app if entry.get("window") in (None, app.ref) else desktop.bind(entry["window"])
                element = owner.element(entry["ref"])
            except (StaleWindowError, StaleElementError, UIAError) as error:
                return {"outcome": "changed", "reason": "control_changed", "detail": str(error)}, None

        def ready():
            nonlocal watch, before
            _front(host)
            if step["until"]:
                watch = _Watch(desktop, host)  # Measure change from after the window came forward.
            if first:
                before = _foreground(native)

        def patterned(name, fallback):
            outcome = _pattern(getattr(element, name))
            if outcome == "unsupported":
                return fallback()
            if outcome == "slow":
                report["note"] = _SLOW

        try:
            if step["until"] and (action in _NEEDS_MARK or action == "focus"):
                watch = _Watch(desktop, host)  # The others measure from after the window came forward.
            if action in _POINTER or action == "hover":
                ready()
                if element is not None:
                    result = element.hover() if action == "hover" else element.click(**_POINTER[action])
                else:
                    result = (host.hover(x, y, frame_id=frame_id) if action == "hover"
                              else host.click(x, y, frame_id=frame_id, **_POINTER[action]))
            elif action == "scroll":
                ready()
                if element is not None:
                    owner.scroll(*element._center(1000), step["amount"] * 120, horizontal=step["horizontal"])
                else:
                    result = vision.click(context, host, frame_id, x, y,
                                          scroll=(step["amount"] * 120, step["horizontal"]))
            elif action == "set_text":
                outcome = _pattern(lambda: element.set_value(step["text"]))
                if outcome == "unsupported":
                    ready()
                    element.click()
                    host.shortcut("Ctrl+A")
                    host.type_text(step["text"])
                elif outcome == "slow":
                    report["note"] = _SLOW
            elif action == "type":
                ready()
                if element is not None:
                    result = element.click()
                elif x is not None:
                    result = host.click(x, y, frame_id=frame_id)
                if result is None or result.get("state") != "changed":
                    host.type_text(step["text"])
            elif action == "key":
                ready()
                for chord in [step["keys"]] if isinstance(step["keys"], str) else list(step["keys"]):
                    host.shortcut(chord)
            elif action in ("select", "toggle"):
                patterned(action, lambda: (ready(), element.click()))
            elif action == "expand":
                patterned("expand", lambda: None if owner._popups() else (ready(), element.click()))
            elif action == "collapse":
                patterned("collapse", lambda: (ready(), host.shortcut("Escape")) if owner._popups() else None)
            elif action == "invoke":
                if patterned("invoke", lambda: True):
                    return {"outcome": "rejected", "detail": "The control has no Invoke pattern. Use click."}, watch
            elif action == "focus":
                host.focus()
        except InputTargetError as error:
            return {"outcome": "changed", "reason": "input_target_changed", "detail": str(error)}, watch
        except StaleWindowError:
            return {"outcome": "changed", "reason": "window_closed"}, watch
        except StaleElementError as error:
            return {"outcome": "changed", "reason": "control_changed", "detail": str(error)}, watch
        except UIAError as error:
            return {"outcome": "rejected", "detail": str(error)}, watch
        if isinstance(result, dict) and result.get("state") == "changed":
            return {"outcome": "changed", "reason": result["reason"],
                    **({"detail": result["detail"]} if "detail" in result else {})}, watch
        return None, watch

    try:
        app = desktop.bind(reference)
    except StaleWindowError:
        return finish(outcome="changed", reason="window_closed")
    current = app  # Where key and type steps go: the window, or the dialog of its application that opened since.
    for index, step in enumerate(plan):
        entry = legend.get(step["mark"])
        label = step["action"]
        if entry is not None:
            target = f'{entry["role"]} "{_clip(entry["name"])}"'
            label = f"{label} {target}"
            if not batch:
                report["target"] = target
        place = f"step {index + 1} of {len(plan)}"
        front = _foreground(native)
        if index == 0:
            before = front
        targeted = entry is not None or step["x"] is not None
        stopped, watch = send(step, entry, app if targeted else current, index == 0)
        if stopped:
            return finish(**stopped, **({"stopped": f"{place}: {label}"} if batch else {}))
        sent.append(label)
        if watch is not None:
            waited = watch.until(lambda: step["until"] == "settled" or watch.changed, wait_ms, quiet_ms)
            report["wait"] = {"until": step["until"], **waited,
                              **({} if waited["met"] else {"still": waited["still"] or _UNMET[step["until"]]})}
        if index == len(plan) - 1:
            break
        if watch is None:
            _settle(min(settle_ms, 300), 0.05, 0.05)
        elif not waited["met"]:
            return finish(stopped=f"after {place}: its wait was not met")
        report.pop("wait", None)
        # Follow the foreground to another window of the same application. Stop for anything else.
        now = desktop._focused_window()
        if now and now["hwnd"] not in (front, current.hwnd) and not any(
                popup["hwnd"] == current.hwnd for popup in _popup_rows(now["hwnd"])):
            try:
                if now["ref"] is None or now.get("pid") != current.pid:
                    raise StaleWindowError("Another application took the foreground.")
                current = desktop.bind(now["ref"])
            except StaleWindowError:
                return finish(outcome="changed", reason="foreground_changed",
                              stopped=f"after {place}: another application took the foreground")
    return finish()


def _look_again(desktop, app, before, frame_id, note, report, after):
    """Observe the window a model should look at next and say what changed."""
    native = _native()
    foreground = desktop._focused_window()
    alive = app is not None and _alive(app)
    target = app if alive else None
    moved = foreground is not None and foreground["ref"] is not None and (
        not alive or (foreground["hwnd"] not in (app.hwnd, before)
                      and not any(popup["hwnd"] == app.hwnd for popup in _popup_rows(foreground["hwnd"])))
        or (foreground["hwnd"] != app.hwnd and not native.gui.IsWindowEnabled(app.hwnd))
    )
    if moved:
        target = desktop.bind(foreground["ref"])
        if app is not None:
            report["previous_window"] = {"ref": app.ref, "closed": not alive}
    if target is None:
        return Observation({**report, **{key: value for key, value in _desktop_view(desktop, False).data.items()
                                         if key != "outcome"}})
    same = alive and target is app
    data, frame = _window_view(
        desktop, target, region=note.get("region") if same else None, marks=note.get("marks", True),
        limit=note.get("limit", 80), roles=note.get("roles"), popups_only=bool(same and note.get("slow")),
    )
    data = {**report, **{key: value for key, value in data.items() if key != "outcome"}}
    box = vision.changed_box(desktop.context, frame_id, data["frame_id"]) if same and frame_id else None
    if box is False:
        data["pixels_changed"] = False
    elif box:
        data["changed_region"] = list(box)
    if after == "text" or (after == "changed" and box is False):
        data.pop("image")
        return Observation(data)
    width, height = data["image"]
    if after == "changed" and box:
        left, top = max(0, box[0] - 32), max(0, box[1] - 32)
        right, bottom = min(width, max(box[2] + 32, left + 240)), min(height, max(box[3] + 32, top + 120))
        if (right - left) * (bottom - top) < 0.5 * width * height:
            part = vision.view(desktop.context, data["frame_id"], (left, top, right, bottom))
            if not note.get("marks", True):
                part = vision.Capture(vision.frame(desktop.context, part.metadata["frame_id"], clean=True).png,
                                      part.metadata)
            data.update(frame_id=part.metadata["frame_id"], image=part.metadata["dimensions"],
                        view=[left, top, right, bottom])
            data.pop("changed_region")
            return Observation(data, part)
    return Observation(data, frame)
