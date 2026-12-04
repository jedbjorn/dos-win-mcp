"""Capture screen pixels and map saved image coordinates back to a window."""

from __future__ import annotations

import ctypes
import io
import math
import sys
from collections.abc import Iterable, Mapping, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timezone
from operator import index

from PIL import Image, ImageDraw, ImageFont, ImageGrab


Bounds = tuple[int, int, int, int]
Point = tuple[int, int]


@dataclass(frozen=True)
class Capture:
    png: bytes
    metadata: dict


def _desktop_bounds() -> Bounds:
    if sys.platform != "win32":
        raise RuntimeError("Desktop capture requires an interactive Windows session")
    metrics = ctypes.windll.user32.GetSystemMetrics
    left, top = metrics(76), metrics(77)  # SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN
    width, height = metrics(78), metrics(79)  # SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN
    return left, top, left + width, top + height


def _window_dpi(window) -> int:
    dpi = ctypes.windll.user32.GetDpiForWindow(wintypes.HWND(window.hwnd))
    if not dpi:
        window.validate()
        raise RuntimeError("Could not read the target window DPI")
    return dpi


def _grab(bounds: Bounds) -> Image.Image:
    return ImageGrab.grab(bbox=bounds, include_layered_windows=True, all_screens=True)


def _intersection(a: Bounds, b: Bounds) -> Bounds:
    return max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])


def _size(bounds: Bounds) -> Point:
    return bounds[2] - bounds[0], bounds[3] - bounds[1]


def _pixel_integers(values: Sequence[int], count: int, name: str) -> tuple[int, ...]:
    try:
        coordinates = tuple(index(value) for value in values)
    except TypeError as exc:
        raise ValueError(f"{name} must contain {count} integer pixel coordinates") from exc
    if len(coordinates) != count:
        raise ValueError(f"{name} must contain {count} integer pixel coordinates")
    return coordinates


def _capture_bounds(display: Bounds, target: Bounds | None, region: Sequence[int] | None) -> Bounds:
    bounds = display if target is None else _intersection(display, target)
    if region is not None:
        left, top, right, bottom = _pixel_integers(region, 4, "region")
        if right <= left or bottom <= top:
            raise ValueError("region must have positive width and height")
        if target is not None:
            left, right = left + target[0], right + target[0]
            top, bottom = top + target[1], bottom + target[1]
        bounds = _intersection(bounds, (left, top, right, bottom))
    if min(_size(bounds)) <= 0:
        raise ValueError("The capture region has no pixels on the desktop")
    return bounds


def _png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def _mark_bounds(bounds, crop: Bounds, scale: tuple[float, float], size: Point) -> Bounds | None:
    if bounds is None:
        return None
    try:
        left, top, right, bottom = (float(value) for value in bounds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("mark bounds must contain four finite pixel coordinates") from exc
    if not all(map(math.isfinite, (left, top, right, bottom))):
        raise ValueError("mark bounds must contain four finite pixel coordinates")
    left, top = max(left, crop[0]), max(top, crop[1])
    right, bottom = min(right, crop[2]), min(bottom, crop[3])
    if right <= left or bottom <= top:
        return None
    return (
        math.floor((left - crop[0]) * scale[0]),
        math.floor((top - crop[1]) * scale[1]),
        min(size[0], math.ceil((right - crop[0]) * scale[0])),
        min(size[1], math.ceil((bottom - crop[1]) * scale[1])),
    )


def _legend(marks: Iterable[Mapping] | None, crop: Bounds, scale: tuple[float, float], size: Point) -> list[dict]:
    legend = []
    for row in () if marks is None else marks:
        if not isinstance(row, Mapping):
            raise TypeError("marks must contain UI Automation query records")
        bounds = _mark_bounds(row.get("bounds"), crop, scale, size)
        if bounds is not None:
            legend.append({
                "number": len(legend) + 1,
                "ref": row.get("ref"),
                "role": row.get("role"),
                "name": row.get("name"),
                "bounds": list(bounds),
            })
    return legend


def _annotate(source: Image.Image, legend: list[dict]) -> Image.Image:
    image = source.copy()
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=max(12, min(30, round(min(image.size) / 55))))
    color = "#00e6ff"
    for entry in legend:
        left, top, right, bottom = entry["bounds"]
        draw.rectangle((left, top, right - 1, bottom - 1), outline="black", width=3)
        draw.rectangle((left, top, right - 1, bottom - 1), outline=color, width=1)
    for entry in legend:
        label = str(entry["number"])
        _, _, text_width, text_height = draw.textbbox((0, 0), label, font=font, anchor="lt")
        width, height = text_width + 8, text_height + 6
        left, top, _, _ = entry["bounds"]
        left = min(left, max(0, image.width - width))
        top = min(top, max(0, image.height - height))
        draw.rectangle((left, top, left + width - 1, top + height - 1), fill="black", outline=color)
        draw.text((left + 4, top + 3), label, fill="white", font=font, anchor="lt")
    return image


def capture(context, window=None, *, region=None, resize=None, marks=None) -> Capture:
    """Capture visible desktop pixels, with an optional crop, resize, and overlay."""
    context.observe("desktop.capture" if window is None else "window.capture")
    target_bounds = target_dpi = None
    if window is not None:
        window.validate()
        target_bounds = tuple(window.bounds())
        target_dpi = _window_dpi(window)
    display = _desktop_bounds()
    crop = _capture_bounds(display, target_bounds, region)
    source_size = _size(crop)
    size = source_size if resize is None else _pixel_integers(resize, 2, "resize")
    if min(size) <= 0:
        raise ValueError("resize must contain a positive width and height")

    image = _grab(crop)
    timestamp = datetime.now(timezone.utc).isoformat()
    if image.size != source_size or display != _desktop_bounds():
        raise RuntimeError("Display geometry changed during capture")
    if window is not None:
        window.validate()
        if target_bounds != tuple(window.bounds()) or target_dpi != _window_dpi(window):
            raise RuntimeError("Window geometry changed during capture")

    if image.size != size:
        image = image.resize(size, Image.Resampling.LANCZOS)
    scale = size[0] / source_size[0], size[1] / source_size[1]
    legend = _legend(marks, crop, scale, size)
    clean_png = _png(image)
    marked_png = _png(_annotate(image, legend)) if legend else clean_png
    clean_ref = context.put_blob(clean_png)
    marked_ref = context.put_blob(marked_png) if legend else clean_ref
    metadata = {
        "target": window.ref if window is not None else None,
        "timestamp": timestamp,
        "crop_origin": list(crop[:2]),
        "scale": list(scale),
        "dimensions": list(size),
        "target_bounds": list(target_bounds) if target_bounds is not None else None,
        "dpi": target_dpi,
        "marked": bool(legend),
        "legend": legend,
    }
    frame_id = context.put("frame", {
        "metadata": metadata,
        "clean": clean_ref,
        "marked": marked_ref,
        "crop": list(crop),
        "display": list(display),
        "target_identity": window.identity if window is not None else None,
    })
    return Capture(marked_png, {**metadata, "frame_id": frame_id})


def frame(context, frame_id: str, *, clean: bool = False) -> Capture:
    """Read a saved frame or the clean pixels underneath its overlay."""
    context.observe("desktop.frame")
    record = context.get("frame", frame_id)
    metadata = {**record["metadata"], "frame_id": frame_id}
    if clean:
        metadata.update(marked=False, legend=[])
    return Capture(context.get_blob(record["clean" if clean else "marked"]), metadata)


def click(context, window, frame_id: str, x: float, y: float) -> dict:
    """Click an image coordinate after rechecking the captured window and point."""
    from .desktop import InputTargetError, StaleWindowError

    context.observe("window.click.verify")
    record = context.get("frame", frame_id)
    metadata = record["metadata"]

    width, height = metadata["dimensions"]
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("Click coordinates must be within the captured image")
    left, top, right, bottom = record["crop"]
    screen_x = min(right - 1, left + math.floor(x * (right - left) / width))
    screen_y = min(bottom - 1, top + math.floor(y * (bottom - top) / height))

    changed = {"state": "changed", "frame_id": frame_id}
    try:
        if record["target_identity"] != window.identity:
            return {**changed, "reason": "target_mismatch"}
        window.validate()
        current_bounds = list(window.bounds())
        if current_bounds != metadata["target_bounds"]:
            return {**changed, "reason": "window_moved", "target_bounds": current_bounds}
        dpi, display = _window_dpi(window), list(_desktop_bounds())
        if dpi != metadata["dpi"] or display != record["display"]:
            return {**changed, "reason": "display_changed", "dpi": dpi, "display_bounds": display}
        window.dispatch_click(screen_x, screen_y, expected_bounds=tuple(current_bounds))
    except StaleWindowError as exc:
        return {**changed, "reason": "window_closed", "detail": str(exc), "details": exc.details}
    except InputTargetError as exc:
        return {**changed, "reason": "input_target_changed", "detail": str(exc), "details": exc.details}

    return {"state": "sent", "frame_id": frame_id, "screen_point": [screen_x, screen_y]}
