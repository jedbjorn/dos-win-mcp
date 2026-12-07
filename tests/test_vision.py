from copy import deepcopy
from io import BytesIO
import unittest
from unittest.mock import patch

from PIL import Image

from dos_win_mcp import vision
from dos_win_mcp.desktop import InputTargetError, StaleWindowError


class MemoryContext:
    def __init__(self):
        self.records = {}
        self.blobs = {}

    def observe(self, action, effect=False):
        pass

    def put(self, kind, value):
        ref = f"{kind}-{len(self.records)}"
        self.records[kind, ref] = deepcopy(value)
        return ref

    def get(self, kind, ref):
        return deepcopy(self.records[kind, ref])

    def put_blob(self, data):
        ref = f"blob-{len(self.blobs)}"
        self.blobs[ref] = data
        return ref

    def get_blob(self, ref):
        return self.blobs[ref]


class FixtureWindow:
    def __init__(self):
        self.ref = "window-1"
        self.identity = {"hwnd": 123}
        self.rectangle = (-200, 100, 200, 400)
        self.dpi = 144
        self.closed = False
        self.covered = False
        self.popups = []
        self.clicks = []
        self.hovers = []

    def validate(self):
        if self.closed:
            raise StaleWindowError("The fixture closed")

    def bounds(self):
        return self.rectangle

    def popup_snapshot(self):
        return [list(popup) for popup in self.popups]

    def dispatch_click(self, x, y, *, expected_bounds, button="left", double=False):
        if self.covered or self.rectangle != expected_bounds:
            raise InputTargetError("The point is no longer available")
        self.clicks.append((x, y) if (button, double) == ("left", False) else (x, y, button, double))

    def dispatch_hover(self, x, y, *, expected_bounds):
        if self.covered or self.rectangle != expected_bounds:
            raise InputTargetError("The point is no longer available")
        self.hovers.append((x, y))


class VisionTest(unittest.TestCase):
    def setUp(self):
        self.context = MemoryContext()
        self.window = FixtureWindow()
        fakes = patch.multiple(
            vision,
            _desktop_bounds=lambda: (-300, 0, 800, 600),
            _window_dpi=lambda window: window.dpi,
            _grab=lambda box: Image.new("RGB", (box[2] - box[0], box[3] - box[1]), "#123456"),
        )
        fakes.start()
        self.addCleanup(fakes.stop)

    def test_scaled_crop_preserves_clean_pixels_and_maps_click(self):
        capture = vision.capture(
            self.context,
            self.window,
            region=(20, 25, 220, 125),
            resize=(100, 75),
            marks=[{"ref": "element-1", "role": "Button", "name": "Apply", "bounds": [-190, 120, -80, 175]}],
        )
        frame_id = capture.metadata["frame_id"]
        self.assertEqual(capture.metadata["crop_origin"], [-180, 125])
        self.assertEqual(capture.metadata["scale"], [0.5, 0.75])
        self.assertEqual(capture.metadata["dimensions"], [100, 75])
        self.assertEqual(capture.metadata["legend"], [
            {"number": 1, "ref": "element-1", "role": "Button", "name": "Apply", "bounds": [0, 0, 50, 38]},
        ])
        clean = vision.frame(self.context, frame_id, clean=True)
        self.assertEqual(clean.metadata["frame_id"], frame_id)
        self.assertFalse(clean.metadata["marked"])
        self.assertNotEqual(clean.png, capture.png)
        with Image.open(BytesIO(clean.png)) as image:
            self.assertEqual(image.getpixel((0, 0)), (18, 52, 86))
        self.assertEqual(vision.frame(self.context, frame_id).png, capture.png)

        rebound = FixtureWindow()
        rebound.ref = "window-2"
        result = vision.click(self.context, rebound, frame_id, 30, 15)
        self.assertEqual(result, {"state": "sent", "frame_id": frame_id, "screen_point": [-120, 145]})
        self.assertEqual(rebound.clicks, [(-120, 145)])

    def test_changed_window_or_point_skips_input(self):
        frame_id = vision.capture(self.context, self.window).metadata["frame_id"]
        cases = (
            ("rectangle", (-199, 100, 201, 400), "window_moved"),
            ("covered", True, "input_target_changed"),
            ("closed", True, "window_closed"),
            ("dpi", 96, "display_changed"),
            ("identity", {"hwnd": 124}, "target_mismatch"),
        )
        for field, value, reason in cases:
            with self.subTest(field=field), patch.object(self.window, field, value):
                result = vision.click(self.context, self.window, frame_id, 30, 15)
                self.assertEqual(result["state"], "changed")
                self.assertEqual(result["reason"], reason)
                self.assertEqual(self.window.clicks, [])

    def test_open_popup_extends_the_frame_and_must_still_be_open_for_input(self):
        self.window.popups = [[77, 150, 380, 320, 520]]  # hwnd, then bounds below the window
        captured = vision.capture(self.context, self.window)
        frame_id = captured.metadata["frame_id"]
        self.assertEqual(captured.metadata["crop_origin"], [-200, 100])
        self.assertEqual(captured.metadata["dimensions"], [520, 420])
        self.assertEqual(captured.metadata["popups"], [[150, 380, 320, 520]])
        region = vision.capture(self.context, self.window, region=(0, 0, 100, 50))
        self.assertEqual(region.metadata["crop_origin"], [-200, 100])

        self.assertEqual(vision.click(self.context, self.window, frame_id, 400, 350, button="right")["state"], "sent")
        self.assertEqual(vision.click(self.context, self.window, frame_id, 400, 350, double=True)["state"], "sent")
        self.assertEqual(vision.click(self.context, self.window, frame_id, 400, 350, hover=True)["state"], "sent")
        self.assertEqual(self.window.clicks, [(200, 450, "right", False), (200, 450, "left", True)])
        self.assertEqual(self.window.hovers, [(200, 450)])

        self.window.popups = []
        result = vision.click(self.context, self.window, frame_id, 400, 350)
        self.assertEqual((result["state"], result["reason"], result["popups"]), ("changed", "popup_changed", []))
        self.assertEqual(len(self.window.clicks), 2)

    def test_desktop_region_clips_to_the_virtual_screen(self):
        captured = vision.capture(self.context, region=(-350, 50, -250, 150))
        self.assertEqual(captured.metadata["crop_origin"], [-300, 50])
        self.assertEqual(captured.metadata["dimensions"], [50, 100])
        result = vision.click(self.context, self.window, captured.metadata["frame_id"], 10, 10)
        self.assertEqual(result["reason"], "target_mismatch")
        self.assertEqual(self.window.clicks, [])


if __name__ == "__main__":
    unittest.main()
