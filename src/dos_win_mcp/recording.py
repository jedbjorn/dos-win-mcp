"""Record the interactive desktop in a controller that outlives script workers."""

from __future__ import annotations

import errno
import json
import math
import os
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4


_TERMINAL = {"completed", "failed"}
_POLL = 0.05
_START_TIMEOUT = 6
_QUIT_TIMEOUT = 6
_WAIT_TIMEOUT = 14


def _session_recordings(session_dir):
    return Path(session_dir) / "recordings"


def _output_directory():
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        raise RuntimeError("The Windows profile has no LocalAppData directory for recordings")
    return Path(local_app_data) / "dos-win-mcp" / "recordings"


def _record_directory(session_dir, recording_id):
    try:
        key = UUID(recording_id).hex
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"Invalid recording ID {recording_id!r}") from exc
    return _session_recordings(session_dir) / key


def _read(directory):
    try:
        return json.loads((directory / "status.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise KeyError(f"Unknown recording {directory.name!r} in this session") from exc


def _write(directory, state):
    pending = directory / "status.tmp"
    pending.write_text(json.dumps(state, allow_nan=False), encoding="utf-8")
    deadline = time.monotonic() + 1
    while True:
        try:
            pending.replace(directory / "status.json")
            return
        except PermissionError:
            # A Windows reader can briefly hold the destination without delete sharing.
            if time.monotonic() >= deadline:
                raise
            time.sleep(_POLL)


def _now():
    return datetime.now(timezone.utc).isoformat()


def read_status(session_dir, recording_id):
    """Return the durable status of a recording belonging to this server session."""
    return _read(_record_directory(session_dir, recording_id))


def status(context, recording_id):
    context.observe("recording.status")
    return read_status(context.session_dir, recording_id)


def start(context, *, fps=10, max_seconds=120, region=None):
    """Begin recording the visible desktop or a fixed physical-pixel rectangle."""
    from .desktop import assert_interactive
    from .vision import _desktop_bounds, _intersection, _pixel_integers, _size

    if isinstance(fps, bool) or not isinstance(fps, int) or fps <= 0:
        raise ValueError("fps must be a positive integer")
    if (
        isinstance(max_seconds, bool) or not isinstance(max_seconds, (int, float))
        or not math.isfinite(max_seconds) or max_seconds <= 0
    ):
        raise ValueError("max_seconds must be a positive finite number")
    context.observe("recording.start.check")
    assert_interactive()
    if region is not None:
        region = _pixel_integers(region, 4, "region")
        if min(_size(region)) <= 0 or _intersection(region, _desktop_bounds()) != region:
            raise ValueError("Recording region must have positive dimensions and lie inside the desktop")

    root = _session_recordings(context.session_dir)
    root.mkdir(exist_ok=True)
    if (root / "shutdown").exists():
        raise RuntimeError("The desktop service is closing")
    output = _output_directory()
    output.mkdir(parents=True, exist_ok=True)
    recording_id = uuid4().hex
    directory = root / recording_id
    directory.mkdir()
    initial = {
        "recording_id": recording_id,
        "state": "starting",
        "path": str(output / f"{recording_id}.mp4"),
        "region": region,
        "fps": fps,
        "max_seconds": max_seconds,
        "created_at": _now(),
    }
    _write(directory, initial)

    context.observe(f"recording.start {recording_id}", effect=True)
    try:
        controller = subprocess.Popen(
            [sys.executable, "-m", "dos_win_mcp.recording", str(directory)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        failed = {**initial, "state": "failed", "error": str(exc), "ended_at": _now()}
        _write(directory, failed)
        return failed

    deadline = time.monotonic() + _WAIT_TIMEOUT
    while time.monotonic() < deadline:
        observed = _read(directory)
        if observed["state"] == "recording" or observed["state"] in _TERMINAL:
            return observed
        if controller.poll() is not None:
            observed = _read(directory)
            if observed["state"] in _TERMINAL:
                return observed
            failed = {**observed, "state": "failed", "ended_at": _now(),
                      "error": "The recording controller exited during startup"}
            _write(directory, failed)
            return failed
        time.sleep(_POLL)
    (directory / "stop").touch()
    raise TimeoutError(f"Recording {recording_id} did not become ready")


def stop(context, recording_id):
    """Request graceful finalization and return the terminal recording status."""
    directory = _record_directory(context.session_dir, recording_id)
    context.observe("recording.stop.check")
    observed = _read(directory)
    if observed["state"] in _TERMINAL:
        return observed
    context.observe(f"recording.stop {observed['recording_id']}", effect=True)
    (directory / "stop").touch()
    deadline = time.monotonic() + _WAIT_TIMEOUT
    while time.monotonic() < deadline:
        observed = _read(directory)
        if observed["state"] in _TERMINAL:
            return observed
        time.sleep(_POLL)
    raise TimeoutError(f"Recording {recording_id} did not finish finalizing")


def shutdown(session_dir):
    """Finalize active recordings before the runtime removes the session state."""
    root = _session_recordings(session_dir)
    if not root.parent.is_dir():
        return
    root.mkdir(exist_ok=True)
    (root / "shutdown").touch()
    deadline = time.monotonic() + _WAIT_TIMEOUT
    while True:
        try:
            with _exclusive_capture(root):
                return
        except _RecordingInProgress:
            if time.monotonic() >= deadline:
                raise TimeoutError("The active recording did not finalize during service shutdown")
            time.sleep(_POLL)


class _RecordingInProgress(RuntimeError):
    pass


@contextmanager
def _exclusive_capture(root):
    # The OS releases this lock if the controller exits unexpectedly.
    with (root / "active.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN):
                raise
            raise _RecordingInProgress("A recording is already in progress for this session") from exc
        try:
            yield
        finally:
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _ffmpeg_command(state, partial):
    from imageio_ffmpeg import get_ffmpeg_exe

    command = [get_ffmpeg_exe(), "-hide_banner", "-loglevel", "warning", "-nostats", "-n",
               "-progress", "pipe:1", "-stats_period", "0.1", "-stdin", "-probesize", "32",
               "-f", "gdigrab", "-framerate", str(state["fps"])]
    if state["region"] is not None:
        left, top, right, bottom = state["region"]
        command.extend(["-offset_x", str(left), "-offset_y", str(top),
                        "-video_size", f"{right - left}x{bottom - top}"])
    command.extend(["-i", "desktop", "-t", str(state["max_seconds"]), "-an",
                    "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                    "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(partial)])
    return command


def _progress(stream, ready):
    for line in stream:
        name, _, value = line.partition("=")
        frames = value.strip()
        if name == "frame" and frames.isdigit() and int(frames) > 0:
            ready.set()


def _quit(process):
    try:
        process.stdin.write("q\n")
        process.stdin.flush()
    except OSError as exc:
        if exc.errno not in (errno.EPIPE, errno.EINVAL):
            raise
    try:
        process.wait(timeout=_QUIT_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        process.kill()
        process.wait()
        raise RuntimeError("FFmpeg did not finalize the recording after receiving a stop request") from exc


def _stop_reason(directory):
    if not directory.parent.exists() or (directory.parent / "shutdown").exists():
        return "service_closed"
    if (directory / "stop").exists():
        return "stop_requested"
    return None


def _capture(directory, state, partial):
    logger = directory / "ffmpeg.log"
    started_at = _now()
    with logger.open("wb") as log:
        with subprocess.Popen(
            _ffmpeg_command(state, partial), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process:
            ready = threading.Event()
            progress = threading.Thread(target=_progress, args=(process.stdout, ready), daemon=True)
            progress.start()
            deadline = time.monotonic() + _START_TIMEOUT
            reason = None
            try:
                while process.poll() is None:
                    if ready.is_set() and state["state"] == "starting":
                        state.update(state="recording", started_at=started_at)
                        _write(directory, state)
                        deadline = time.monotonic() + state["max_seconds"]
                    reason = _stop_reason(directory)
                    if reason is None and time.monotonic() >= deadline:
                        reason = "max_seconds" if ready.is_set() else "startup_timeout"
                    if reason is not None:
                        state.update(state="finalizing", reason=reason)
                        _write(directory, state)
                        _quit(process)
                        break
                    time.sleep(_POLL)
            finally:
                if process.poll() is None:
                    _quit(process)
                progress.join(timeout=1)

    if process.returncode != 0 or not ready.is_set() or not partial.is_file():
        with logger.open("rb") as log:
            log.seek(max(0, logger.stat().st_size - 2048))
            details = log.read().decode("utf-8", errors="replace").strip()
        error = details or "FFmpeg did not produce a video frame"
        raise RuntimeError(error)
    state.update(state="finalizing", reason=reason or "max_seconds", started_at=started_at)
    _write(directory, state)


def _finalize(directory, state):
    output = Path(state["path"])
    partial = output.with_suffix(".part.mp4")
    try:
        reason = _stop_reason(directory)
        if reason is not None:
            state["reason"] = reason
            raise RuntimeError("Recording was stopped before the encoder started")
        _capture(directory, state, partial)
        size = partial.stat().st_size
        partial.replace(output)
        state.update(state="completed", bytes=size)
    except Exception as exc:
        try:
            partial.unlink(missing_ok=True)
        except OSError:
            pass
        state.update(state="failed", error=str(exc))
    return {**state, "ended_at": _now()}


def _controller(directory):
    state = _read(directory)
    try:
        with _exclusive_capture(directory.parent):
            _write(directory, _finalize(directory, state))
    except _RecordingInProgress as exc:
        _write(directory, {**state, "state": "failed", "reason": "recording_in_progress",
                           "error": str(exc), "ended_at": _now()})


if __name__ == "__main__":
    _controller(Path(sys.argv[1]))
