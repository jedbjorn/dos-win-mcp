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

from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageGrab


Bounds = tuple[int, int, int, int]
Point = tuple[int, int]
LOOK_PIXELS = 1920 * 1080  # The most pixels a fitted image holds, whatever the display.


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


def _system_dpi() -> int:
    return ctypes.windll.user32.GetDpiForSystem() or 96


def look_scale(size: Point, dpi: int | None, detail: bool = False) -> float:
    """The factor a fitted image is sent at.

    A look shows what a display at 100% scaling would: an image costs tokens by its pixel count, and
    a display at 150% holds 2.25 times the pixels for the same content. A detail keeps the pixels of
    the screen. Neither is sent with more than `LOOK_PIXELS`.
    """
    factor = 1.0 if detail or not dpi else min(1.0, 96 / dpi)
    return min(factor, math.sqrt(LOOK_PIXELS / max(1, size[0] * size[1])))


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


def _capture_bounds(display: Bounds, target: Bounds | None, region: Sequence[int] | None,
                    popups: Sequence[Sequence[int]] = ()) -> Bounds:
    """Crop to the target window and its open popups. A region stays relative to the window."""
    bounds = display
    if target is not None:
        frames = [target, *(popup[1:] for popup in popups)]
        bounds = _intersection(display, (
            min(frame[0] for frame in frames), min(frame[1] for frame in frames),
            max(frame[2] for frame in frames), max(frame[3] for frame in frames),
        ))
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


def _png(image: Image.Image, fast: bool = False) -> bytes:
    """Encode an image. `fast` is for pixels kept to compare against, not to send: a larger file, sooner."""
    output = io.BytesIO()
    image.save(output, format="PNG", **({"compress_level": 1} if fast else {}))
    return output.getvalue()


def _pixels(context, ref: str) -> Image.Image:
    """The image behind a blob. The newest capture of this run is still in memory."""
    image = getattr(context, "fresh_pixels", {}).get(ref)
    if image is None:
        with Image.open(io.BytesIO(context.get_blob(ref))) as stored:
            image = stored.convert("RGB")
    return image if image.mode == "RGB" else image.convert("RGB")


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
                **{key: row[key] for key in ("window", "detail") if row.get(key) is not None},
            })
    return legend


def _label_origin(entry: dict, size: Point, image: Point, taken: list[Bounds]) -> Point:
    """Place a number left of its box when that hides nothing marked, else inside its right end.

    Text mostly starts at the left of a control, so both places keep it readable.
    """
    left, top, right, bottom = entry["bounds"]
    width, height = size
    top = min(top, max(0, image[1] - height))
    outside = (left - width, top, left, top + height)
    if outside[0] >= 0 and not any(min(_size(_intersection(outside, other))) > 0 for other in taken):
        return outside[0], top
    return max(0, min(max(left, right - width), image[0] - width)), top


def _annotate(source: Image.Image, legend: list[dict]) -> Image.Image:
    image = source.copy()
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=max(12, min(30, round(min(image.size) / 55))))
    color = "#00e6ff"
    for entry in legend:
        left, top, right, bottom = entry["bounds"]
        draw.rectangle((left, top, right - 1, bottom - 1), outline="black", width=3)
        draw.rectangle((left, top, right - 1, bottom - 1), outline=color, width=1)
    taken = [tuple(entry["bounds"]) for entry in legend]
    for entry in legend:
        label = str(entry["number"])
        _, _, text_width, text_height = draw.textbbox((0, 0), label, font=font, anchor="lt")
        width, height = text_width + 8, text_height + 6
        left, top = _label_origin(entry, (width, height), image.size, taken)
        taken.append((left, top, left + width, top + height))
        draw.rectangle((left, top, left + width - 1, top + height - 1), fill="black", outline=color)
        draw.text((left + 4, top + 3), label, fill="white", font=font, anchor="lt")
    return image


def capture(context, window=None, *, region=None, resize=None, fit=None, marks=None, note=None) -> Capture:
    """Capture visible desktop pixels, with an optional crop, resize, and overlay.

    `fit` sizes the image by `look_scale` instead: "look" for a whole window or desktop, "detail" for
    a part of one. The frame keeps the screen's own pixels too, to compare against later.
    """
    if fit not in (None, "look", "detail"):
        raise ValueError("fit must be look or detail.")
    if fit is not None and resize is not None:
        raise ValueError("Pass resize or fit.")
    context.observe("desktop.capture" if window is None else "window.capture")
    target_bounds = target_dpi = None
    popups = []
    if window is not None:
        window.validate()
        target_bounds = tuple(window.bounds())
        target_dpi = _window_dpi(window)
        popups = window.popup_snapshot()
    display = _desktop_bounds()
    crop = _capture_bounds(display, target_bounds, region, popups)
    source_size = _size(crop)
    size = source_size if resize is None else _pixel_integers(resize, 2, "resize")
    if fit is not None:
        factor = look_scale(source_size, target_dpi if window is not None else _system_dpi(), fit == "detail")
        size = max(1, round(source_size[0] * factor)), max(1, round(source_size[1] * factor))
    if min(size) <= 0:
        raise ValueError("resize must contain a positive width and height")

    image = _grab(crop)
    timestamp = datetime.now(timezone.utc).isoformat()
    if image.size != source_size or display != _desktop_bounds():
        raise RuntimeError("Display geometry changed during capture")
    if window is not None:
        window.validate()
        if (target_bounds != tuple(window.bounds()) or target_dpi != _window_dpi(window)
                or popups != window.popup_snapshot()):
            raise RuntimeError("Window geometry changed during capture")

    native_ref, native = None, image
    if image.size != size:
        native_ref = context.put_blob(_png(image, fast=True))
        image = image.resize(size, Image.Resampling.LANCZOS)
    scale = size[0] / source_size[0], size[1] / source_size[1]
    legend = _legend(marks, crop, scale, size)
    clean_png = _png(image, fast=bool(legend))  # Sent only when nothing is marked.
    marked_png = _png(_annotate(image, legend)) if legend else clean_png
    clean_ref = context.put_blob(clean_png)
    marked_ref = context.put_blob(marked_png) if legend else clean_ref
    context.fresh_pixels = {native_ref or clean_ref: native}  # For the comparison that often follows.
    metadata = {
        "target": window.ref if window is not None else None,
        "timestamp": timestamp,
        "crop_origin": list(crop[:2]),
        "scale": list(scale),
        "dimensions": list(size),
        "target_bounds": list(target_bounds) if target_bounds is not None else None,
        "popups": [popup[1:] for popup in popups],
        "dpi": target_dpi,
        "marked": bool(legend),
        "legend": legend,
    }
    frame_id = context.put("frame", {
        "metadata": metadata,
        "clean": clean_ref,
        "marked": marked_ref,
        "native": native_ref or clean_ref,
        "crop": list(crop),
        "display": list(display),
        "popups": popups,
        "target_identity": window.identity if window is not None else None,
        "note": note,
    })
    return Capture(marked_png, {**metadata, "frame_id": frame_id})


def _native(record) -> str | None:
    """The blob holding a frame's pixels as the screen had them, if the frame kept them."""
    if "native" in record:
        return record["native"]
    return record["clean"] if record["metadata"]["scale"] == [1, 1] else None


def view(context, frame_id: str, box: Sequence[int]) -> Capture:
    """Save part of a frame as a frame of its own, keeping every mark addressable."""
    record = context.get("frame", frame_id)
    metadata = record["metadata"]
    width, height = metadata["dimensions"]
    left, top, right, bottom = _intersection(_pixel_integers(box, 4, "box"), (0, 0, width, height))
    if right <= left or bottom <= top:
        raise ValueError("The view has no pixels inside the frame")
    pixels = {}
    for kind in ("clean", "marked"):
        with Image.open(io.BytesIO(context.get_blob(record[kind]))) as image:
            pixels[kind] = _png(image.crop((left, top, right, bottom)))
    origin = record["crop"]
    across, down = (origin[2] - origin[0]) / width, (origin[3] - origin[1]) / height
    crop = [origin[0] + math.floor(left * across), origin[1] + math.floor(top * down),
            min(origin[2], origin[0] + math.ceil(right * across)),
            min(origin[3], origin[1] + math.ceil(bottom * down))]
    native = _native(record)
    if native is not None and native != record["clean"]:
        with Image.open(io.BytesIO(context.get_blob(native))) as image:
            native = context.put_blob(_png(image.crop((crop[0] - origin[0], crop[1] - origin[1],
                                                       crop[2] - origin[0], crop[3] - origin[1]))))
    clean = context.put_blob(pixels["clean"])
    metadata = {
        **metadata,
        "crop_origin": crop[:2],
        "dimensions": [right - left, bottom - top],
        "legend": [{**entry, "bounds": [entry["bounds"][0] - left, entry["bounds"][1] - top,
                                         entry["bounds"][2] - left, entry["bounds"][3] - top]}
                   for entry in metadata["legend"]],
    }
    view_id = context.put("frame", {
        **record, "metadata": metadata, "crop": crop,
        "clean": clean, "marked": context.put_blob(pixels["marked"]),
        "native": clean if native == record["clean"] else native,
        "base": record.get("base") or frame_id,
    })
    return Capture(pixels["marked"], {**metadata, "frame_id": view_id})


def changed_box(context, before_id: str, after_id: str):
    """Bound the pixels that differ between two frames of the same part of the screen.

    The box is in pixels of the later frame's image. Returns None when the frames cannot be compared
    and False when no pixel differs.
    """
    before = context.get("frame", before_id)
    if before.get("base"):
        before = context.get("frame", before["base"])
    after = context.get("frame", after_id)
    first, second = _native(before), _native(after)
    if (any(before[key] != after[key] for key in ("target_identity", "crop", "display"))
            or before["target_identity"] is None or first is None or second is None):
        return None
    if first == second:
        return False
    earlier, later = _pixels(context, first), _pixels(context, second)
    if earlier.size != later.size:
        return None
    box = ImageChops.difference(earlier, later).getbbox()
    if not box:
        return False
    width, height = after["metadata"]["dimensions"]
    crop = after["crop"]
    across, down = width / (crop[2] - crop[0]), height / (crop[3] - crop[1])
    return (math.floor(box[0] * across), math.floor(box[1] * down),
            min(width, math.ceil(box[2] * across)), min(height, math.ceil(box[3] * down)))


def frame(context, frame_id: str, *, clean: bool = False) -> Capture:
    """Read a saved frame or the clean pixels underneath its overlay."""
    context.observe("desktop.frame")
    record = context.get("frame", frame_id)
    metadata = {**record["metadata"], "frame_id": frame_id}
    if clean:
        metadata.update(marked=False, legend=[])
    return Capture(context.get_blob(record["clean" if clean else "marked"]), metadata)


def locate(context, window, frame_id: str, x: float, y: float):
    """Map an image point to the screen. Return the point and bounds, or why the frame is stale."""
    from .desktop import StaleWindowError

    record = context.get("frame", frame_id)
    metadata = record["metadata"]
    width, height = metadata["dimensions"]
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("Click coordinates must be within the captured image")
    left, top, right, bottom = record["crop"]
    point = (min(right - 1, left + math.floor(x * (right - left) / width)),
             min(bottom - 1, top + math.floor(y * (bottom - top) / height)))

    changed = {"state": "changed", "frame_id": frame_id}
    try:
        if record["target_identity"] != window.identity:
            return None, {**changed, "reason": "target_mismatch"}
        window.validate()
        current_bounds = list(window.bounds())
        if current_bounds != metadata["target_bounds"]:
            return None, {**changed, "reason": "window_moved", "target_bounds": current_bounds}
        dpi, display = _window_dpi(window), list(_desktop_bounds())
        if dpi != metadata["dpi"] or display != record["display"]:
            return None, {**changed, "reason": "display_changed", "dpi": dpi, "display_bounds": display}
        popups = window.popup_snapshot()
        if popups != record.get("popups", []):
            return None, {**changed, "reason": "popup_changed", "popups": [popup[1:] for popup in popups]}
    except StaleWindowError as exc:
        return None, {**changed, "reason": "window_closed", "detail": str(exc), "details": exc.details}
    return (point, tuple(current_bounds)), None


def click(context, window, frame_id: str, x: float, y: float, *,
          button: str = "left", double: bool = False, hover: bool = False, scroll=None) -> dict:
    """Click, hover or scroll at an image coordinate after rechecking the captured window and point."""
    from .desktop import InputTargetError, StaleWindowError

    context.observe("window.hover.verify" if hover else "window.click.verify")
    found, changed = locate(context, window, frame_id, x, y)
    if changed:
        return changed
    (screen_x, screen_y), bounds = found
    try:
        if scroll is not None:
            window.scroll(screen_x, screen_y, scroll[0], horizontal=scroll[1])
        elif hover:
            window.dispatch_hover(screen_x, screen_y, expected_bounds=bounds)
        else:
            window.dispatch_click(screen_x, screen_y, expected_bounds=bounds, button=button, double=double)
    except StaleWindowError as exc:
        return {"state": "changed", "frame_id": frame_id, "reason": "window_closed",
                "detail": str(exc), "details": exc.details}
    except InputTargetError as exc:
        return {"state": "changed", "frame_id": frame_id, "reason": "input_target_changed",
                "detail": str(exc), "details": exc.details}
    return {"state": "sent", "frame_id": frame_id, "screen_point": [screen_x, screen_y]}
