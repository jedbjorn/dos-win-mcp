import json
from functools import partial
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from dos_win_mcp import desktop


class MemoryContext:
    def __init__(self):
        self.observations = []
        self.storage = {}

    def observe(self, action, effect=False):
        self.observations.append((action, effect))

    def put(self, kind, value):
        ref = f"{kind}-{len(self.storage)}"
        self.storage[kind, ref] = json.dumps(value, sort_keys=True)
        return ref

    def get(self, kind, ref):
        return json.loads(self.storage[kind, ref])


class DesktopTest(unittest.TestCase):
    def setUp(self):
        self.context = MemoryContext()
        self.app = desktop.Desktop(self.context)
        self.row = {"hwnd": 10, "title": "Fixture", "pid": 1, "thread_id": 2, "class_name": "Test",
                    "owner_hwnd": None, "visible": True, "minimized": False}
        self.marker = None
        self.rectangle = (0, 0, 200, 200)
        self.clicks = []
        self.native = SimpleNamespace(
            describe=lambda hwnd: self.row.copy(), dpi=lambda: None, handles=lambda: [10],
            get_prop=lambda hwnd, name: self.marker, set_prop=self.set_prop,
            on_screen_bounds=lambda hwnd: self.rectangle, dispatch=self.clicks.append,
            gui=SimpleNamespace(GetCursorPos=lambda: (50, 50), GetForegroundWindow=lambda: 10,
                                GetAncestor=lambda hwnd, kind: hwnd), error=OSError,
        )
        stub = patch.object(desktop, "_native", return_value=self.native)
        self.addCleanup(stub.stop)
        stub.start()
        self.window = self.app.bind(title="fixture")

    def set_prop(self, hwnd, name, marker):
        self.marker = marker
        return True

    def test_existing_reference_rebinds_across_workers_and_rejects_recycled_handle(self):
        fresh_worker = desktop.Desktop(self.context)
        self.assertEqual(fresh_worker.bind(self.window.ref).identity, self.window.identity)
        self.assertEqual(fresh_worker.windows()[0]["ref"], self.window.ref)
        self.marker = None
        replacement = fresh_worker.windows()[0]
        self.assertNotEqual(replacement["ref"], self.window.ref)
        with self.assertRaises(desktop.StaleWindowError):
            fresh_worker.bind(self.window.ref)

    def test_hover_geometry_checks_precede_effect(self):
        with patch.object(self.window, "_pointer", side_effect=lambda *point: setattr(self, "rectangle", (2, 0, 202, 200))):
            with self.assertRaises(desktop.InputTargetError):
                self.window.dispatch_click(50, 50, expected_bounds=(0, 0, 200, 200))
        self.assertEqual(self.clicks, [])
        self.assertFalse(any(effect for _, effect in self.context.observations))
        with patch.object(self.window, "_pointer"):
            self.window.dispatch_click(50, 50, expected_bounds=self.rectangle)
        self.assertEqual(self.context.observations[-1], ("window.click", True))
        self.assertEqual([item.mouse.flags for item in self.clicks[0]], [2, 4])
        with patch.object(self.window, "_pointer"):
            self.window.click(50, 50, button="right")
            self.window.click(50, 50, double=True)
            with self.assertRaises(ValueError):
                self.window.click(50, 50, button="side")
        self.assertEqual([[item.mouse.flags for item in batch] for batch in self.clicks[1:]],
                         [[8, 16], [2, 4, 2, 4]])

    def desktop_with_popups(self):
        """A foreground window with an owned menu, a combo list, a tooltip and unrelated windows."""
        menu = {**self.row, "hwnd": 20, "title": "", "class_name": "#32768", "owner_hwnd": 10}
        combo_list = {**self.row, "hwnd": 30, "title": "", "class_name": "ComboLBox"}
        tooltip = {**self.row, "hwnd": 40, "title": "", "class_name": "tooltips_class32", "owner_hwnd": 10}
        document = {**self.row, "hwnd": 50, "title": "Second document"}
        other_app = {**self.row, "hwnd": 60, "title": "Other", "thread_id": 9, "pid": 9}
        dialog = {**self.row, "hwnd": 70, "title": "Units", "class_name": "#32770", "owner_hwnd": 10}
        rows = {row["hwnd"]: row for row in (self.row, menu, combo_list, tooltip, document, other_app, dialog)}
        styles = {10: (0x00C00000, 0), 20: (0x00800000, 0x189), 30: (0x00800000, 0x88),
                  40: (0, 0x88), 50: (0x00C00000, 0), 60: (0, 0x80), 70: (0, 0)}
        frames = {10: (0, 0, 200, 200), 20: (10, 20, 90, 120), 30: (100, 180, 190, 260)}
        native = self.native
        native.handles = lambda: list(rows)
        native.describe = lambda hwnd: dict(rows[hwnd])
        native.visible = lambda hwnd: rows[hwnd]["visible"]
        native.related_window = lambda hwnd, relation: rows[hwnd]["owner_hwnd"]
        native.on_screen_bounds = lambda hwnd: frames.get(hwnd, (300, 300, 400, 400))
        native.z_order = lambda: [30, 20, 40, 70, 60, 10, 50]
        native.gui_focus = lambda: None
        native.gui.GetWindowLong = lambda hwnd, field: styles[hwnd][field == -20]
        native.gui.IsWindowEnabled = lambda hwnd: True
        native.gui.IsIconic = lambda hwnd: False
        native.gui.GetAncestor = lambda hwnd, kind: hwnd
        return rows

    def test_popups_are_the_transient_windows_of_the_foreground_host(self):
        self.desktop_with_popups()
        popups = self.window.popups()
        self.assertEqual([(row["hwnd"], row["bounds"]) for row in popups],
                         [(20, [10, 20, 90, 120]), (30, [100, 180, 190, 260])])
        self.assertTrue(all(row["ref"] for row in popups))
        self.assertEqual(self.window.popup_snapshot(), [[20, 10, 20, 90, 120], [30, 100, 180, 190, 260]])
        self.assertEqual([row["hwnd"] for row in self.window.owned_dialogs()], [70])
        self.assertEqual([row["hwnd"] for row in self.window.wait_for_popup(timeout_ms=100)], [20, 30])

    def test_pointer_input_reaches_an_open_popup_of_the_foreground_window(self):
        self.desktop_with_popups()
        hit = {}
        self.native.gui.WindowFromPoint = lambda point: hit["hwnd"]
        with patch.object(desktop, "assert_interactive"):
            for hwnd, point in ((10, (150, 50)), (20, (50, 50)), (30, (150, 220))):
                hit["hwnd"] = hwnd
                self.window.verify_input_target(*point)
            hit["hwnd"] = 60  # another application's tool window
            with self.assertRaises(desktop.InputTargetError):
                self.window.verify_input_target(350, 350)
            hit["hwnd"] = 10  # the menu still covers this point of the host
            with self.assertRaises(desktop.InputTargetError) as covered:
                self.window.verify_input_target(50, 50)
            self.assertEqual(covered.exception.details["hit_hwnd"], 20)
            self.native.gui_focus = lambda: SimpleNamespace(capture=60)
            with self.assertRaises(desktop.InputTargetError):
                self.window.verify_input_target(150, 50)
            self.native.gui_focus = lambda: SimpleNamespace(capture=30)  # an open combo list captures the mouse
            hit["hwnd"] = 30
            self.window.verify_input_target(150, 220)

            menu = self.app.bind(next(row["ref"] for row in self.window.popups() if row["hwnd"] == 20))
            hit["hwnd"] = 20
            menu.verify_input_target(50, 50)
            hit["hwnd"] = 10
            with self.assertRaises(desktop.InputTargetError):
                menu.verify_input_target(150, 50)
            self.native.gui.GetForegroundWindow = lambda: 60
            with self.assertRaises(desktop.InputTargetError):
                self.window.verify_input_target()
            # UI Automation focus can leave a child control of the window as the foreground window.
            self.native.gui.GetForegroundWindow = lambda: 11
            self.native.gui.GetAncestor = lambda hwnd, kind: 10 if hwnd == 11 else hwnd
            self.native.gui_focus = lambda: None
            self.window.verify_input_target()

    def test_element_pointer_verbs_use_the_control_centre(self):
        element = desktop.Element(self.window, "element-1", object())
        calls = []
        with patch.object(element, "_read", return_value=[10, 20, 31, 41]), \
                patch.object(self.window, "dispatch_click", side_effect=lambda *a, **k: calls.append((a, k)) or {}), \
                patch.object(self.window, "dispatch_hover", side_effect=lambda *a: calls.append((a, "hover")) or {}):
            self.assertEqual(element.click(button="right", double=True), {"element_ref": "element-1"})
            element.hover()
        self.assertEqual(calls, [((20, 30), {"button": "right", "double": True}), ((20, 30), "hover")])
        with patch.object(element, "_read", return_value=[0, 0, 0, 0]):
            with self.assertRaises(desktop.InputTargetError):
                element.click()

    def test_expand_and_collapse_use_the_expand_collapse_pattern(self):
        done = []
        pattern = SimpleNamespace(Expand=lambda: done.append("expand"), Collapse=lambda: done.append("collapse"))
        automation = SimpleNamespace(pattern=lambda element, name, deadline: pattern if name == "ExpandCollapse" else None,
                                     call=lambda deadline, function, *args: function(*args))
        element = desktop.Element(self.window, "element-1", object())
        with patch.object(desktop, "_uia", return_value=automation), patch.object(desktop, "assert_interactive"):
            self.assertEqual(element.expand()["status"], "dispatched")
            element.collapse()
            with self.assertRaises(desktop.UIAError):
                element.toggle()
        self.assertEqual(done, ["expand", "collapse"])
        self.assertEqual(self.context.observations[-1], ("element.collapse", True))

    def test_owned_dialogs_skip_no_activate_tooltips(self):
        tooltip = {**self.row, "hwnd": 20, "title": "", "owner_hwnd": 10}
        dialog = {**self.row, "hwnd": 30, "title": "Project Units", "class_name": "#32770", "owner_hwnd": 10}
        rows = {10: self.row, 20: tooltip, 30: dialog}
        self.native.handles = lambda: rows.keys()
        self.native.describe = rows.get
        self.native.visible = lambda hwnd: rows[hwnd]["visible"]
        self.native.related_window = lambda hwnd, relation: rows[hwnd]["owner_hwnd"]
        self.native.gui.GetWindowLong = lambda hwnd, field: 0x08000000 if hwnd == 20 else 0
        self.assertEqual([row["hwnd"] for row in self.window.owned_dialogs()], [30])
        self.assertEqual([row["hwnd"] for row in self.app.windows()], [10, 20, 30])

    def test_query_page_and_incomplete_scan(self):
        class Reading:
            def __init__(self, value):
                self.value = value

            def matches(self, selectors):
                return True

            def read(self, field):
                return self.value

        automation = SimpleNamespace(walk=lambda *args: map(Reading, ["one", "two", "three"]))
        with patch.object(desktop, "_uia", return_value=automation), patch.object(self.window, "_root"):
            first = self.window.query(fields=["name"], limit=2)
            second = self.window.query(fields=["name"], limit=2, offset=first.next_offset)
            incomplete = self.window.query(fields=["name"], scan_limit=1)

        self.assertEqual(first.page(), {"rows": [{"name": "one"}, {"name": "two"}], "offset": 0,
                                       "visited": 3, "truncated": True, "next_offset": 2,
                                       "incomplete_reason": None})
        self.assertEqual(second, [{"name": "three"}])
        self.assertFalse(second.truncated)
        self.assertEqual(incomplete.incomplete_reason, "scan_limit")
        self.assertIsNone(incomplete.next_offset)

    def test_reference_without_runtime_id_rebinds_by_name(self):
        class Control:
            def __init__(self, name, runtime_id):
                self.CurrentName, self.runtime_id = name, runtime_id
                self.CurrentControlType, self.CurrentAutomationId, self.CurrentClassName = 50011, "", ""

            def GetRuntimeId(self):
                return self.runtime_id

        menu = [Control("Describe Canvas", ()), Control("Reset Counter", ()), Control("Units", (7, 1))]
        walker = SimpleNamespace(
            GetFirstChildElement=lambda parent: menu[0],
            GetNextSiblingElement=lambda item: (menu[menu.index(item) + 1:] or [None])[0],
        )
        automation = SimpleNamespace(walker=walker, role_ids={50011: "MenuItem"}, scanned=None, listed=None,
                                     described=None, call=lambda deadline, function, *args: function(*args))
        automation.children = partial(desktop._UIAutomation.children, automation)

        def walk(root, deadline, depth):
            return (desktop._ControlReading(automation, item, deadline, index, ()) for index, item in enumerate(menu))

        automation.walk = walk
        with patch.object(desktop, "_uia", return_value=automation), patch.object(self.window, "_root"):
            refs = [row["ref"] for row in self.window.query(fields=["ref"])]
            self.assertIs(self.window.element(refs[1])._element, menu[1])
            self.assertIs(self.window.element(refs[2])._element, menu[2])
            menu[1].CurrentName = "Rename Counter"
            with self.assertRaises(desktop.StaleElementError):
                self.window.element(refs[1])
            menu[2].runtime_id = ()
            with self.assertRaises(desktop.StaleElementError):
                self.window.element(refs[2])

    def test_a_scan_reads_each_level_in_one_provider_call_and_falls_back_to_single_calls(self):
        calls = []

        class Control:
            """A control that answers a cache request for its children, as a provider does."""

            def __init__(self, name, role, children=(), value=None, rejects=False):
                self.name, self.role, self.kids, self.value, self.rejects = name, role, list(children), value, rejects
                self.CurrentName, self.CurrentControlType = name, role
                self.CurrentAutomationId, self.CurrentClassName, self.CurrentIsEnabled = name.lower(), "", True
                self.CachedName, self.CachedControlType, self.CachedIsOffscreen = name, role, False
                self.CachedAutomationId, self.CachedClassName, self.CachedIsEnabled = name.lower(), "", True
                self.CachedBoundingRectangle = SimpleNamespace(left=1, top=2, right=3, bottom=4)

            def BuildUpdatedCache(self, request):
                calls.append((request, self.name))
                if self.rejects:
                    error = OSError("The provider does not build caches")
                    error.hresult = -2147467263  # E_NOTIMPL
                    raise error
                return self

            def GetCachedChildren(self):
                return SimpleNamespace(Length=len(self.kids), GetElement=self.kids.__getitem__) if self.kids else None

            def GetCachedPropertyValue(self, property_id):
                return (7, self.role)

            def GetCachedPropertyValueEx(self, property_id, ignore_default):
                return self.value if property_id == 30045 else object()

            def GetRuntimeId(self):
                calls.append(("live", self.name))
                return (7, self.role)

        def tree(rejects=False):
            items = [Control(f"Item {index}", 50007) for index in range(3)]
            return Control("Root", 50032, [Control("Toolbar", 50021, [Control("Save", 50000)]),
                                           Control("List", 50008, items, rejects=rejects),
                                           Control("Name", 50004, value="draft")])

        def provider():
            automation = desktop._UIAutomation.__new__(desktop._UIAutomation)
            automation.client, automation.timeout_ms, automation.com_error = SimpleNamespace(), None, OSError
            automation.role_ids = {50000: "Button", 50004: "Edit", 50007: "ListItem", 50008: "List", 50021: "ToolBar"}
            automation.scanned, automation.listed, automation.described = "scan", "list", "describe"
            automation.walker = SimpleNamespace(
                GetFirstChildElement=lambda parent: calls.append(("first", parent.name)) or (parent.kids or [None])[0],
                GetNextSiblingElement=lambda item: calls.append(("next", item.name)) or next(
                    (group[group.index(item) + 1:] or [None])[0] for group in groups if item in group),
            )
            return automation

        root = tree()
        groups = [root.kids, root.kids[0].kids, root.kids[1].kids]
        automation = provider()
        names = [(len(reading.ancestors), reading.read("role"), reading.read("name"), reading.read("bounds"))
                 for reading in automation.walk(root, desktop._deadline(5000), 12)]
        self.assertEqual([row[:3] for row in names], [
            (0, "ToolBar", "Toolbar"), (1, "Button", "Save"), (0, "List", "List"), (1, "ListItem", "Item 0"),
            (1, "ListItem", "Item 1"), (1, "ListItem", "Item 2"), (0, "Edit", "Name")])
        self.assertEqual(names[0][3], [1, 2, 3, 4])
        self.assertEqual({request for request, _ in calls}, {"scan"})  # No property was read on its own.
        self.assertEqual(len(calls), 8)  # One call for each control and the root, to read its children.

        with patch.object(desktop, "_uia", return_value=automation), patch.object(self.window, "_root",
                                                                                  return_value=root):
            del calls[:]
            page = self.window.query(role="Edit", fields=["ref", "value", "enabled"])
            self.assertEqual([(row["value"], row["enabled"]) for row in page], [("draft", True)])
            self.assertEqual([call for call in calls if call[0] != "scan"], [("describe", "Name")])
            item = self.window.query(name="Item 2", fields=["ref"])[0]["ref"]
            del calls[:]
            self.assertIs(self.window.element(item)._element, root.kids[1].kids[2])
            self.assertEqual(calls, [("list", "Root"), ("list", "List"), ("describe", "Item 2")])

            # A provider that rejects the batched read is walked one control at a time, with the same result.
            root.kids[1].rejects = True
            del calls[:]
            self.assertEqual([row["name"] for row in self.window.query(role="ListItem", fields=["name"])],
                             ["Item 0", "Item 1", "Item 2"])
            self.assertIn(("first", "List"), calls)
            self.assertNotIn(("scan", "Name"), calls)  # Single calls from the rejection onwards.

    def test_uia_does_not_request_an_unsupported_timeout(self):
        provider = desktop._UIAutomation.__new__(desktop._UIAutomation)
        provider.client = SimpleNamespace()
        provider.com_error = OSError
        provider.timeout_ms = None
        with patch.object(desktop.time, "monotonic", return_value=0):
            with self.assertRaises(desktop._ProviderDeadline):
                provider.call(0.025, self.fail)
            self.assertIsNone(provider.timeout_ms)
            self.assertEqual(provider.call(0.1, lambda: "ready"), "ready")
            self.assertEqual(provider.client.ConnectionTimeout, 250)
            self.assertEqual(provider.client.TransactionTimeout, 250)
            # A slow provider may spend the caller's whole budget on a single call.
            provider.call(4.9, lambda: "ready")
        self.assertEqual(provider.client.ConnectionTimeout, 5000)
        self.assertEqual(provider.client.TransactionTimeout, 5000)

    def test_foreground_fallback_detaches_after_second_attachment_fails(self):
        native = desktop._Native.__new__(desktop._Native)
        native.gui = SimpleNamespace(GetForegroundWindow=lambda: 90, GetAncestor=lambda hwnd, kind: hwnd)
        native.set_foreground = lambda hwnd: False
        native.process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (3, 5))
        native.send_message = lambda *args: True
        native.thread_id = lambda: 1
        native.error = OSError
        attached = []

        def attach(source, target, enabled):
            attached.append((source, target, enabled))
            return target != 2

        native.attach_input = attach
        sent, requests = [], []
        native.set_foreground = lambda hwnd: requests.append(hwnd) and False
        native.send_input = lambda count, events, size: sent.append(events[0].mouse.flags) or count
        native.request_foreground(self.window, desktop._deadline(1000))
        self.assertEqual(attached, [(1, 3, True), (1, 2, True), (1, 3, False)])
        # A refused attachment falls back to a zero-pixel move that lifts the foreground lock.
        self.assertEqual((sent, requests), ([1], [10, 10]))


if __name__ == "__main__":
    unittest.main()
