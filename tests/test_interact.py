from copy import deepcopy
from io import BytesIO
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from dos_win_mcp import interact, vision
from dos_win_mcp.desktop import InputTargetError, StaleElementError, StaleWindowError, UIAError


class MemoryContext:
    def __init__(self):
        self.records, self.blobs = {}, {}

    def observe(self, action, effect=False):
        pass

    def put(self, kind, value):
        ref = f"{kind}-{len(self.records)}"
        self.records[kind, ref] = deepcopy(value)
        return ref

    def get(self, kind, ref):
        return deepcopy(self.records[kind, ref])

    def put_blob(self, data):
        ref = f"blob-{hash(data)}"
        self.blobs[ref] = data
        return ref

    def get_blob(self, ref):
        return self.blobs[ref]


class Control:
    """Stands in for both a scanned control reading and the live element behind it."""

    def __init__(self, window, role, name, bounds, parents=(), **fields):
        self.window, self.role, self.name, self.parents = window, role, name, parents
        self.fields = {"role": role, "name": name, "bounds": list(bounds), "visible": True, "enabled": True,
                       "automation_id": "", **fields}
        self.patterns = set()
        self.slow = False

    @property
    def ancestors(self):
        return [SimpleNamespace(read=lambda field, role=role: role) for role in self.parents]

    def read(self, field):
        return self.fields.get(field)

    def _center(self, timeout_ms):
        left, top, right, bottom = self.fields["bounds"]
        return (left + right) // 2, (top + bottom) // 2

    def click(self, **options):
        self.window.desk.log.append(("click", self.name, options))
        self.window.desk.on_click(self)
        return {"status": "dispatched"}

    def hover(self):
        self.window.desk.log.append(("hover", self.name))
        return {"status": "dispatched"}

    def _pattern(self, action, *args):
        if self.slow:
            raise UIAError("The UI Automation action exceeded the provider deadline.") from interact._ProviderDeadline()
        if action not in self.patterns:
            raise UIAError("The control does not support the requested UI Automation pattern.", patterns=[action])
        self.window.desk.log.append((action, self.name, *args))
        return {"status": "dispatched"}

    def toggle(self):
        return self._pattern("toggle")

    def set_value(self, value):
        return self._pattern("set_value", value)

    def invoke(self):
        return self._pattern("invoke")


class Rows(list):
    incomplete_reason = None


class Clock:
    """Fake time. Sleeping advances it and runs whatever was scheduled to happen meanwhile."""

    def __init__(self):
        self.ms, self.events = 0, []

    def monotonic(self):
        return self.ms / 1000

    def sleep(self, seconds):
        self.ms += round(seconds * 1000)
        for event in [event for event in self.events if event[0] <= self.ms]:
            self.events.remove(event)
            event[1]()

    def at(self, ms, happen):
        self.events.append((ms, happen))


class Window:
    def __init__(self, desk, ref, hwnd, title, rectangle, pid=1):
        self.desk, self.ref, self.hwnd, self.title, self.rectangle, self.pid = desk, ref, hwnd, title, rectangle, pid
        self.identity = {"hwnd": hwnd}
        self.controls, self.dialogs, self.closed, self.covered = [], [], False, False

    def add(self, role, name, bounds, **fields):
        control = Control(self, role, name, bounds, **fields)
        self.controls.append(control)
        return control

    def validate(self):
        if self.closed:
            raise StaleWindowError("The bound window closed or was replaced.")
        return {"hwnd": self.hwnd, "title": self.title, "class_name": "Test"}

    def bounds(self):
        return self.rectangle

    def popup_snapshot(self):
        return []

    def _popups(self):
        return []

    def _dialog_rows(self):
        return [{"ref": dialog.ref, "title": dialog.title} for dialog in self.dialogs]

    def _root(self, backend, deadline):
        return self

    def _ref(self, reading):
        return f"{self.ref}/{reading.name}"

    def element(self, ref):
        for control in self.controls:
            if self._ref(control) == ref:
                return control
        raise StaleElementError("The referenced control moved, closed or was replaced.")

    def focus(self):
        self.validate()
        if self.desk.foreground != self.hwnd:  # Focusing the foreground window does nothing.
            self.desk.log.append(("focus", self.title))
            self.desk.foreground = self.hwnd

    def click(self, x, y, *, frame_id=None, **options):
        if self.covered:
            raise InputTargetError("Another visible window overlaps the intended point.")
        self.desk.log.append(("point", x, y, options))
        return {"state": "sent"}

    def shortcut(self, chord):
        self.desk.log.append(("key", chord))
        self.desk.keyed.append((self.title, chord))
        self.desk.on_key(chord)

    def query(self, *, name, fields, limit, timeout_ms):
        self.validate()
        return Rows([{"name": control.name} for control in self.controls if name(control.name)][:limit])

    def type_text(self, text):
        self.desk.log.append(("type", text))
        self.desk.keyed.append((self.title, text))


class Desk:
    """A desktop with a main window, a dialog it can open, and a patch of pixels a click can change."""

    def __init__(self):
        self.context, self.log, self.lit, self.caret, self.hung, self.pointer = MemoryContext(), [], False, False, False, None
        self.main = Window(self, "main", 10, "Trial", (100, 100, 500, 400))
        self.dialog = Window(self, "dialog", 20, "Project Units", (200, 150, 400, 300))
        self.windows_by_ref = {"main": self.main, "dialog": self.dialog}
        self.foreground = 10
        self.screen = (0, 0, 1920, 1080)
        self.keyed = []  # Which window each key chord and typed text went to

    def on_key(self, chord):
        pass

    def bind(self, ref):
        window = self.windows_by_ref[ref]
        window.validate()
        return window

    def _focused_window(self):
        window = next((item for item in self.windows_by_ref.values() if item.hwnd == self.foreground), None)
        return {"hwnd": window.hwnd, "ref": window.ref, "pid": window.pid} if window else None

    def windows(self):
        return [{"hwnd": window.hwnd, "ref": window.ref, "title": window.title, "class_name": "Test", "pid": 1,
                 "owner_hwnd": None, "minimized": False}
                for window in self.windows_by_ref.values() if not window.closed]

    def on_click(self, control):
        if control.name == "Light":
            self.lit = True
        elif control.name == "Open Project Units":
            self.main.dialogs, self.foreground = [self.dialog], 20
        elif control.name == "Cancel":
            self.dialog.closed, self.main.dialogs, self.foreground = True, [], 10

    def grab(self, box):
        image = Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "#202020")
        if self.lit:  # A 20 by 10 patch at screen (300, 200)
            image.paste("#ffffff", (300 - box[0], 200 - box[1], 320 - box[0], 210 - box[1]))
        if self.caret:  # A 2 by 16 text caret at screen (150, 300)
            image.paste("#ffffff", (150 - box[0], 300 - box[1], 152 - box[0], 316 - box[1]))
        return image


class InteractTest(unittest.TestCase):
    def setUp(self):
        self.desk = desk = Desk()
        main = desk.main
        main.add("Button", "Close", (460, 100, 500, 130)).parents = ("TitleBar",)
        self.light = main.add("Button", "Light", (120, 150, 220, 180))
        self.open = main.add("Button", "Open Project Units", (240, 150, 400, 180))
        self.wrap = main.add("CheckBox", "Wrap", (120, 200, 220, 220), toggle_state=1)
        self.units = main.add("ComboBox", "Units", (120, 240, 260, 262), value="Metric", expand_state="collapsed")
        main.add("Edit", "Hidden", (120, 300, 220, 320), visible=False)
        main.add("Text", "Counter: 0", (120, 340, 220, 360))
        main.add("Button", "Arrow", (240, 240, 260, 262)).parents = ("ComboBox",)
        main.add("DataItem", "Autodesk.Windows.RibbonButton", (120, 150, 220, 180))
        desk.dialog.add("Button", "Cancel", (300, 250, 380, 280))
        backend = SimpleNamespace(walk=lambda root, deadline, depth: iter(root.controls))
        native = SimpleNamespace(gui=SimpleNamespace(IsWindowEnabled=lambda hwnd: not (hwnd == 10 and main.dialogs)),
                                 responsive=lambda hwnd: not desk.hung, busy_pointer=lambda: desk.pointer)
        fakes = [
            patch.multiple(interact, _uia=lambda: backend, _native=lambda: native,
                           _foreground=lambda native: desk.foreground, _popup_rows=lambda hwnd, thread=None: []),
            patch.object(interact.time, "sleep"),
            patch.multiple(vision, _desktop_bounds=lambda: desk.screen, _window_dpi=lambda window: 96,
                           _grab=desk.grab),
        ]
        for fake in fakes:
            fake.start()
            self.addCleanup(fake.stop)

    def look(self, **options):
        return interact.observe(self.desk, "main", **options)

    def act(self, action, observation, name=None, **options):
        marks = {line.split('"')[1]: int(line.split()[0]) for line in observation.data.get("controls", [])}
        if name is not None:
            options["mark"] = marks[name]
        return interact.act(self.desk, action, frame_id=observation.data["frame_id"], **options)

    def test_window_observation_numbers_the_controls_a_person_can_use(self):
        seen = self.look()
        self.assertEqual(seen.data["controls"], [
            '1 Button "Light"', '2 Button "Open Project Units"', '3 CheckBox "Wrap" (on)',
            '4 ComboBox "Units" = "Metric" (collapsed)',
        ])
        self.assertEqual(seen.data["window"], {"ref": "main", "title": "Trial", "class_name": "Test"})
        self.assertEqual(seen.data["image"], [400, 300])  # Native pixels of the window, never resized
        self.assertNotIn("warning", seen.data)
        with Image.open(BytesIO(seen.frame.png)) as image:
            self.assertEqual(image.size, (400, 300))
        legend = self.desk.context.get("frame", seen.data["frame_id"])["metadata"]["legend"]
        self.assertEqual((legend[0]["ref"], legend[0]["window"]), ("main/Light", "main"))
        self.assertEqual(self.desk.log, [])  # Already in the foreground

        text_only = self.look(image=False, limit=2)
        self.assertIsNone(text_only.frame)
        self.assertEqual((len(text_only.data["controls"]), text_only.data["more_controls"]), (2, 3))
        self.assertNotIn("image", text_only.data)
        self.assertIn('5 Text "Counter: 0"', self.look(image=False).data["controls"])

    def test_observation_raises_a_background_window_and_flags_a_small_display(self):
        self.desk.foreground, self.desk.screen = 99, (0, 0, 1280, 720)
        seen = self.look()
        self.assertEqual(self.desk.log, [("focus", "Trial")])
        self.assertIn("1280x720", seen.data["warning"])
        listing = interact.observe(self.desk)
        self.assertEqual([(row["title"], row.get("foreground")) for row in listing.data["windows"]],
                         [("Trial", True), ("Project Units", None)])
        self.assertIn("1280x720", listing.data["warning"])

    def test_click_reports_the_changed_pixels_and_can_return_only_them(self):
        seen = self.look()
        full = self.act("click", seen, "Light")
        self.assertEqual((full.data["outcome"], full.data["target"]), ("done", 'Button "Light"'))
        self.assertEqual(full.data["changed_region"], [200, 100, 220, 110])
        self.assertEqual(full.data["image"], [400, 300])
        self.assertEqual(self.desk.log, [("click", "Light", {})])

        self.desk.lit = False
        part = self.act("click", self.look(), "Light", after="changed")
        self.assertEqual((part.data["view"], part.data["image"]), ([168, 68, 400, 188], [232, 120]))
        with Image.open(BytesIO(part.frame.png)) as image:
            self.assertEqual(image.size, (232, 120))
        # Marks and points of the partial view still address the window.
        again = self.act("right_click", part, "Wrap", after="changed")
        self.assertEqual(self.desk.log[-1], ("click", "Wrap", {"button": "right"}))
        self.assertIs(again.data["pixels_changed"], False)
        self.assertIsNone(again.frame)
        located, changed = vision.locate(self.desk.context, self.desk.main, part.data["frame_id"], 10, 10)
        self.assertEqual((located[0], changed), ((278, 178), None))

    def test_a_scaled_display_is_seen_at_its_100_percent_size_and_a_region_at_screen_pixels(self):
        with patch.object(vision, "_window_dpi", lambda window: 144):
            seen = self.look()
            self.assertEqual(seen.data["image"], [267, 200])  # 400 by 300 on screen, at 150% scaling
            with Image.open(BytesIO(seen.frame.png)) as image:
                self.assertEqual(image.size, (267, 200))
            record = self.desk.context.get("frame", seen.data["frame_id"])
            self.assertEqual(record["metadata"]["legend"][0]["bounds"], [13, 33, 81, 54])
            with Image.open(BytesIO(self.desk.context.get_blob(record["native"]))) as image:
                self.assertEqual(image.size, (400, 300))  # Kept to compare the next look against

            full = self.act("click", seen, "Light")
            self.assertEqual(full.data["changed_region"], [133, 66, 147, 74])  # In pixels of the image
            self.desk.lit = False
            part = self.act("click", self.look(), "Light", after="changed")
            self.assertEqual((part.data["view"], part.data["image"]), ([101, 34, 267, 154], [166, 120]))
            located, changed = vision.locate(self.desk.context, self.desk.main, part.data["frame_id"], 10, 10)
            self.assertEqual((located[0], changed), ((266, 166), None))

            self.desk.lit = False
            before = self.look()
            self.desk.lit = True
            waited = interact.wait(self.desk, "changed", frame_id=before.data["frame_id"], quiet_ms=0)
            self.assertEqual((waited.data["outcome"], waited.data["wait"]["changed"]), ("done", True))

            detail = self.look(region=[0, 0, 150, 100])  # A part of the image, as the screen shows it
            self.assertEqual(detail.data["image"], [225, 150])
            self.assertEqual(self.desk.context.get("frame", detail.data["frame_id"])["crop"], [100, 100, 325, 250])
            self.act("click", detail, x=30, y=60)
            self.assertEqual(self.desk.log[-1][:3], ("point", 30, 60))

    def test_no_look_holds_more_pixels_than_a_1080p_screen(self):
        self.desk.screen = (0, 0, 3840, 2160)
        self.desk.main.rectangle = (0, 0, 3840, 2160)
        seen = self.look(limit=0)
        self.assertEqual(seen.data["image"], [1920, 1080])
        self.assertEqual(self.look(limit=0, region=[0, 0, 960, 540]).data["image"], [1920, 1080])
        self.assertEqual(self.look(limit=0, region=[0, 0, 480, 270]).data["image"], [960, 540])

    def test_opening_and_closing_a_dialog_moves_the_observation_with_the_foreground(self):
        opened = self.act("click", self.look(), "Open Project Units")
        self.assertEqual(opened.data["window"]["title"], "Project Units")
        self.assertEqual(opened.data["controls"], ['1 Button "Cancel"'])
        self.assertEqual(opened.data["previous_window"], {"ref": "main", "closed": False})
        closed = self.act("click", opened, "Cancel", after="text")
        self.assertEqual((closed.data["window"]["title"], closed.data["previous_window"]),
                         ("Trial", {"ref": "dialog", "closed": True}))
        self.assertIsNone(closed.frame)
        blocked = self.look()
        self.desk.on_click(self.open)
        self.assertEqual(self.look(focus=False).data["dialogs"], [{"ref": "dialog", "title": "Project Units"}])
        self.assertIs(self.look(focus=False).data["window"]["enabled"], False)
        self.assertEqual(blocked.data["outcome"], "observed")

    def test_a_window_too_slow_to_scan_keeps_its_pixels_and_is_not_rescanned_after_each_action(self):
        slow = [0]

        def walk(root, deadline, depth):
            slow[0] += 1
            yield root.controls[1]
            raise interact._ProviderDeadline

        with patch.object(interact, "_uia", return_value=SimpleNamespace(walk=walk)):
            seen = self.look()
            self.assertEqual((seen.data["controls"], seen.data["incomplete"]), (['1 Button "Light"'], "provider_timeout"))
            self.assertEqual(seen.data["image"], [400, 300])
            after = self.act("click", seen, "Light")
            self.assertEqual((after.data["outcome"], after.data["controls"], after.data["incomplete"]),
                             ("done", [], "slow_window"))
            self.assertEqual(after.data["changed_region"], [200, 100, 220, 110])
            again = interact.act(self.desk, "click", frame_id=after.data["frame_id"], x=30, y=60)
            self.assertEqual(again.data["incomplete"], "slow_window")
        self.assertEqual(slow[0], 1)  # Only the first look walked the window.

    def clock(self):
        clock = Clock()
        fake = patch.object(interact, "time", clock)
        fake.start()
        self.addCleanup(fake.stop)
        return clock

    def test_wait_reports_whether_the_screen_changed_and_when_it_went_quiet(self):
        clock = self.clock()
        seen = self.look()
        quiet = interact.wait(self.desk, "settled", frame_id=seen.data["frame_id"])
        self.assertEqual((quiet.data["outcome"], quiet.data["wait"]),
                         ("done", {"until": "settled", "met": True, "ms": 400, "changed": False}))
        self.assertIs(quiet.data["pixels_changed"], False)

        nothing = interact.wait(self.desk, "changed", frame_id=seen.data["frame_id"], timeout_ms=3000)
        self.assertEqual((nothing.data["outcome"], nothing.data["wait"]), (
            "timeout", {"until": "changed", "met": False, "ms": 3000, "changed": False, "still": "unchanged"}))
        self.assertEqual(nothing.data["image"], [400, 300])  # A timeout still shows the screen.

        start = clock.ms
        clock.at(start + 1200, lambda: setattr(self.desk, "lit", True))
        lit = interact.wait(self.desk, "changed", frame_id=seen.data["frame_id"], after="changed")
        self.assertEqual((lit.data["outcome"], lit.data["wait"]["changed"]), ("done", True))
        self.assertEqual(lit.data["wait"]["ms"], 1600)  # The change, then 400 ms of quiet
        self.assertEqual(lit.data["view"], [168, 68, 400, 188])

        # What already differs from the frame the caller last saw counts as change.
        late = interact.wait(self.desk, "changed", frame_id=seen.data["frame_id"], after="none")
        self.assertEqual(late.data, {"outcome": "done", "wait": {"until": "changed", "met": True, "ms": 400,
                                                                  "changed": True}})

    def test_wait_ignores_a_blinking_caret_and_holds_while_the_window_is_busy(self):
        clock = self.clock()
        for tick in range(1, 40):
            clock.at(tick * 500, lambda: setattr(self.desk, "caret", not self.desk.caret))
        caret = interact.wait(self.desk, "settled", window="main", after="text")
        self.assertEqual((caret.data["wait"]["met"], caret.data["wait"]["ms"], caret.data["wait"]["changed"]),
                         (True, 400, False))

        self.desk.hung = True
        clock.at(clock.ms + 4000, lambda: setattr(self.desk, "hung", False))
        busy = interact.wait(self.desk, "settled", window="main", timeout_ms=2000, after="none")
        self.assertEqual(busy.data, {"outcome": "timeout", "wait": {
            "until": "settled", "met": False, "ms": 2000, "changed": False, "still": "not_responding"}})
        loaded = interact.wait(self.desk, "settled", window="main", after="none")
        self.assertEqual((loaded.data["outcome"], loaded.data["wait"]["ms"]), ("done", 2300))  # Last seen busy at 1900, then 400 ms of quiet

        self.desk.pointer = (300, 200)  # A wait cursor over the window
        spinning = interact.wait(self.desk, "settled", window="main", timeout_ms=1500, after="none")
        self.assertEqual(spinning.data["wait"]["still"], "busy_cursor")
        self.desk.pointer = (900, 900)  # A wait cursor elsewhere says nothing about this window.
        self.assertTrue(interact.wait(self.desk, "settled", window="main", after="none").data["wait"]["met"])

    def test_wait_follows_windows_opening_and_closing_and_text_coming_and_going(self):
        clock = self.clock()
        self.desk.dialog.closed = True
        absent = interact.wait(self.desk, "window", title="project units", timeout_ms=1000, after="none")
        self.assertEqual((absent.data["outcome"], absent.data["wait"]["still"]), ("timeout", "no_window"))

        def open_dialog():
            self.desk.dialog.closed = False
            self.desk.on_click(self.open)

        clock.at(clock.ms + 900, open_dialog)
        opened = interact.wait(self.desk, "window", title="project units")
        self.assertEqual((opened.data["outcome"], opened.data["window"]["title"], opened.data["controls"]),
                         ("done", "Project Units", ['1 Button "Cancel"']))
        self.assertEqual(opened.data["wait"]["ms"], 1300)  # Open at 900, quiet by 1300

        # A dialog that opens instead of what was waited for ends the wait, and is what the reply shows.
        self.desk.on_click(self.desk.dialog.controls[0])
        self.desk.dialog.closed = False
        clock.at(clock.ms + 450, lambda: self.desk.on_click(self.open))
        error = interact.wait(self.desk, "text", window="main", text="Export complete")
        self.assertEqual((error.data["outcome"], error.data["wait"]), ("interrupted", {
            "until": "text", "met": False, "ms": 900, "changed": True, "still": "text_absent"}))  # Seen at 500, quiet by 900
        self.assertEqual((error.data["window"]["title"], error.data["previous_window"]),
                         ("Project Units", {"ref": "main", "closed": False}))

        still_open = interact.wait(self.desk, "closed", window="dialog", timeout_ms=1000, after="none")
        self.assertEqual(still_open.data["wait"]["still"], "window_open")
        clock.at(clock.ms + 300, lambda: self.desk.on_click(self.desk.dialog.controls[0]))
        closed = interact.wait(self.desk, "closed", window="dialog")
        self.assertEqual((closed.data["outcome"], closed.data["window"]["title"]), ("done", "Trial"))
        self.assertEqual(closed.data["previous_window"], {"ref": "dialog", "closed": True})

        clock.at(clock.ms + 1000, lambda: self.desk.main.add("Text", "Export complete", (120, 370, 260, 390)))
        text = interact.wait(self.desk, "text", window="main", text="export COMPLETE", after="none")
        self.assertEqual((text.data["outcome"], text.data["wait"]["ms"]), ("done", 1200))  # Controls are read every 400 ms.
        present = interact.wait(self.desk, "gone", window="main", text="Export", timeout_ms=1000, after="none")
        self.assertEqual(present.data["wait"]["still"], "text_present")
        clock.at(clock.ms + 500, lambda: self.desk.main.controls.pop())
        self.assertTrue(interact.wait(self.desk, "gone", window="main", text="Export", after="none").data["wait"]["met"])

        for options in ({"until": "window"}, {"until": "text"}, {"until": "sometime"}, {"timeout_ms": 400000}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                interact.wait(self.desk, **{"window": "main", **options})

    def test_act_can_wait_for_its_own_effect(self):
        clock = self.clock()
        seen = self.look()
        self.desk.on_click = lambda control: clock.at(clock.ms + 2000, lambda: setattr(self.desk, "lit", True))
        lit = self.act("click", seen, "Light", until="changed")
        self.assertEqual((lit.data["outcome"], lit.data["wait"]),
                         ("done", {"until": "changed", "met": True, "ms": 2400, "changed": True}))  # Seen at 2000, quiet by 2400
        self.assertEqual(lit.data["changed_region"], [200, 100, 220, 110])

        self.desk.on_click = lambda control: None
        dud = self.act("click", lit, "Light", until="changed", wait_ms=1500, after="text")
        self.assertEqual((dud.data["outcome"], dud.data["wait"]["met"], dud.data["wait"]["still"]),
                         ("done", False, "unchanged"))
        with self.assertRaises(ValueError):
            self.act("click", dud, "Light", until="window")

    def test_steps_run_in_order_and_are_followed_by_one_observation(self):
        seen = self.look()
        self.units.patterns.add("set_value")
        marks = {line.split('"')[1]: int(line.split()[0]) for line in seen.data["controls"]}
        done = interact.act(self.desk, frame_id=seen.data["frame_id"], steps=[
            {"action": "set_text", "mark": marks["Units"], "text": "Survey"},
            {"action": "click", "mark": marks["Light"]},
            {"action": "key", "keys": ["Ctrl+S"]},
        ])
        self.assertEqual(self.desk.log, [("set_value", "Units", "Survey"), ("click", "Light", {}), ("key", "Ctrl+S")])
        self.assertEqual((done.data["outcome"], done.data["action"], done.data["sent"]),
                         ("done", "steps", ['set_text ComboBox "Units"', 'click Button "Light"', "key"]))
        self.assertNotIn("stopped", done.data)
        self.assertEqual(done.data["changed_region"], [200, 100, 220, 110])  # Against the frame the steps began from
        self.assertEqual(done.data["image"], [400, 300])

        # Nothing is sent when any step is malformed, or names a mark the frame does not have.
        del self.desk.log[:]
        for steps in ([{"action": "click", "mark": 1}, {"action": "type"}], [{"action": "click", "mark": 99}],
                      [{"action": "click", "mark": 1, "button": "left"}], [], "click",
                      [{"action": "key", "keys": ["Enter"], "until": "window"}]):
            with self.subTest(steps=steps), self.assertRaises(ValueError):
                interact.act(self.desk, frame_id=seen.data["frame_id"], steps=steps)
        with self.assertRaises(ValueError):
            interact.act(self.desk, "click", frame_id=seen.data["frame_id"], steps=[{"action": "click", "mark": 1}])
        self.assertEqual(self.desk.log, [])

    def test_key_and_type_steps_follow_the_dialog_that_an_earlier_step_opened(self):
        seen = self.look()
        self.desk.on_key = lambda chord: chord == "Escape" and self.desk.on_click(self.desk.dialog.controls[0])
        marks = {line.split('"')[1]: int(line.split()[0]) for line in seen.data["controls"]}
        done = interact.act(self.desk, frame_id=seen.data["frame_id"], steps=[
            {"action": "click", "mark": marks["Open Project Units"]},
            {"action": "type", "text": "Imperial"},
            {"action": "key", "keys": ["Escape"]},
            {"action": "key", "keys": ["Ctrl+S"]},
        ])
        self.assertEqual(self.desk.keyed, [("Project Units", "Imperial"), ("Project Units", "Escape"), ("Trial", "Ctrl+S")])
        self.assertEqual((done.data["outcome"], len(done.data["sent"]), done.data["window"]["title"]),
                         ("done", 4, "Trial"))

    def test_steps_stop_at_the_first_one_that_cannot_be_sent_or_whose_wait_is_not_met(self):
        clock = self.clock()
        seen = self.look()
        marks = {line.split('"')[1]: int(line.split()[0]) for line in seen.data["controls"]}
        click = lambda name, **more: {"action": "click", "mark": marks[name], **more}
        frame = seen.data["frame_id"]

        # Another application takes the foreground: the steps after it are not typed into it.
        mail = Window(self.desk, "mail", 30, "Mail", (600, 100, 900, 400), pid=2)
        self.desk.windows_by_ref["mail"] = mail
        self.desk.on_click = lambda control: setattr(self.desk, "foreground", 30)
        stolen = interact.act(self.desk, frame_id=frame, steps=[click("Light"), {"action": "type", "text": "secret"}])
        self.assertEqual((stolen.data["outcome"], stolen.data["reason"], stolen.data["sent"]),
                         ("changed", "foreground_changed", ['click Button "Light"']))
        self.assertIn("after step 1 of 2", stolen.data["stopped"])
        self.assertEqual((self.desk.keyed, stolen.data["window"]["title"]), ([], "Mail"))
        del self.desk.windows_by_ref["mail"]
        self.desk.foreground, self.desk.on_click = 10, lambda control: None

        # A control that is gone by the time its step comes.
        self.desk.main.controls.remove(self.wrap)
        stale = interact.act(self.desk, frame_id=frame, steps=[click("Light"), click("Wrap"), click("Light")])
        self.assertEqual((stale.data["outcome"], stale.data["reason"], stale.data["sent"], stale.data["stopped"]),
                         ("changed", "control_changed", ['click Button "Light"'], 'step 2 of 3: click CheckBox "Wrap"'))
        self.assertEqual(self.desk.log.count(("click", "Light", {})), 2)

        # A step can wait for its own effect before the next one is sent.
        del self.desk.log[:]
        self.desk.on_click = lambda control: clock.at(clock.ms + 1000, lambda: setattr(self.desk, "lit", True))
        waited = interact.act(self.desk, frame_id=frame, after="none", steps=[
            click("Light", until="changed"), {"action": "key", "keys": ["Enter"]}])
        self.assertEqual((waited.data["outcome"], len(waited.data["sent"]), self.desk.log[-1]), ("done", 2, ("key", "Enter")))
        self.assertNotIn("wait", waited.data)  # The reply's wait is that of the last step.
        self.desk.on_click = lambda control: None
        unmet = interact.act(self.desk, frame_id=frame, wait_ms=1000, after="none", until="settled", steps=[
            click("Light", until="changed"), {"action": "key", "keys": ["Tab"]}])
        self.assertEqual((unmet.data["outcome"], unmet.data["sent"], unmet.data["wait"]["still"]),
                         ("done", ['click Button "Light"'], "unchanged"))
        self.assertIn("after step 1 of 2", unmet.data["stopped"])
        self.assertNotEqual(self.desk.log[-1], ("key", "Tab"))
        last = interact.act(self.desk, frame_id=frame, after="none", until="settled", steps=[
            click("Light"), {"action": "key", "keys": ["Tab"]}])
        self.assertEqual(last.data["wait"], {"until": "settled", "met": True, "ms": 400, "changed": False})

    def test_stale_marks_and_covered_points_send_nothing(self):
        seen = self.look()
        with self.assertRaises(ValueError):
            interact.act(self.desk, "click", frame_id=seen.data["frame_id"], mark=99)
        with self.assertRaises(ValueError):
            interact.act(self.desk, "press", frame_id=seen.data["frame_id"], mark=1)
        self.desk.main.controls.remove(self.light)
        stale = self.act("click", seen, "Light")
        self.assertEqual((stale.data["outcome"], stale.data["reason"]), ("changed", "control_changed"))
        self.assertNotIn('"Light"', " ".join(stale.data["controls"]))
        self.desk.main.covered = True
        covered = interact.act(self.desk, "click", frame_id=seen.data["frame_id"], x=5, y=5, after="none")
        self.assertEqual((covered.data["outcome"], covered.data["reason"]), ("changed", "input_target_changed"))
        self.desk.main.closed, self.desk.foreground = True, 0
        gone = self.act("click", seen, "Wrap")
        self.assertEqual((gone.data["outcome"], gone.data["reason"]), ("changed", "window_closed"))
        self.assertEqual([row["title"] for row in gone.data["windows"]], ["Project Units"])
        self.assertEqual(self.desk.log, [])

    def test_pattern_actions_fall_back_to_input_and_never_repeat_a_slow_one(self):
        seen = self.look()
        self.assertEqual(self.act("toggle", seen, "Wrap", after="none").data["outcome"], "done")
        self.wrap.patterns.add("toggle")
        self.act("toggle", seen, "Wrap", after="none")
        self.act("set_text", seen, "Units", text="Imperial", after="none")
        self.assertEqual(self.desk.log, [
            ("click", "Wrap", {}), ("toggle", "Wrap"),
            ("click", "Units", {}), ("key", "Ctrl+A"), ("type", "Imperial"),
        ])
        del self.desk.log[:]
        self.units.slow = True
        slow = self.act("set_text", seen, "Units", text="Survey", after="none")
        self.assertEqual((slow.data["outcome"], self.desk.log), ("done", []))
        self.assertIn("did not answer", slow.data["note"])
        rejected = self.act("invoke", seen, "Light", after="none")
        self.assertEqual(rejected.data["outcome"], "rejected")
        keys = interact.act(self.desk, "key", window="main", keys=["Ctrl+S", "Enter"], after="none")
        typed = self.act("type", seen, text="abc", after="none")
        self.assertEqual((keys.data["outcome"], typed.data["outcome"]), ("done", "done"))
        self.assertEqual(self.desk.log, [("key", "Ctrl+S"), ("key", "Enter"), ("type", "abc")])


if __name__ == "__main__":
    unittest.main()
