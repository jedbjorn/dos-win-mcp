import json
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
            gui=SimpleNamespace(GetCursorPos=lambda: (50, 50)), error=OSError,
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
        self.assertEqual(provider.client.ConnectionTimeout, 100)
        self.assertEqual(provider.client.TransactionTimeout, 100)

    def test_foreground_fallback_detaches_after_second_attachment_fails(self):
        native = desktop._Native.__new__(desktop._Native)
        native.gui = SimpleNamespace(GetForegroundWindow=lambda: 90)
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
        native.request_foreground(self.window, desktop._deadline(1000))
        self.assertEqual(attached, [(1, 3, True), (1, 2, True), (1, 3, False)])


if __name__ == "__main__":
    unittest.main()
