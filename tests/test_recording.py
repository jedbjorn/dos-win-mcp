import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from dos_win_mcp import recording


@pytest.fixture
def fake_encoder(monkeypatch):
    source = """
import sys
from pathlib import Path

print('frame=1', flush=True)
if sys.stdin.readline().strip() != 'q':
    sys.exit(1)
Path(sys.argv[1]).write_bytes(b'finalized fixture video')
"""
    monkeypatch.setattr(recording, "_ffmpeg_command", lambda _, path: [sys.executable, "-u", "-c", source, str(path)])


def _start_controller(session, output, max_seconds=5):
    recording_id = uuid4().hex
    directory = session / "recordings" / recording_id
    directory.mkdir(parents=True)
    recording._write(directory, {
        "recording_id": recording_id,
        "state": "starting",
        "path": str(output / f"{recording_id}.mp4"),
        "max_seconds": max_seconds,
    })
    controller = threading.Thread(target=recording._controller, args=(directory,), daemon=True)
    controller.start()
    return recording_id, controller


def _wait_for_recording(session, recording_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = recording.read_status(session, recording_id)
        if state["state"] != "starting":
            assert state["state"] == "recording", state
            return state
        time.sleep(0.01)
    pytest.fail("The fixture recorder did not start")


def test_recording_is_exclusive_and_stop_finalizes_across_contexts(tmp_path, fake_encoder):
    session = tmp_path / "session"
    output = tmp_path / "output"
    output.mkdir()
    recording_id, controller = _start_controller(session, output)
    active = _wait_for_recording(session, recording_id)
    assert not Path(active["path"]).exists()

    second, rejected = _start_controller(session, output)
    rejected.join(timeout=3)
    error = recording.read_status(session, second)
    assert error["state"] == "failed"
    assert error["reason"] == "recording_in_progress"

    later_worker = SimpleNamespace(session_dir=session, observe=lambda action, effect=False: None)
    completed = recording.stop(later_worker, recording_id)
    controller.join(timeout=3)
    assert completed["state"] == "completed"
    assert completed["reason"] == "stop_requested"
    assert Path(completed["path"]).read_bytes() == b"finalized fixture video"
    assert recording.stop(later_worker, recording_id) == completed


def test_recording_finalizes_at_deadline_or_if_the_service_closes(tmp_path, fake_encoder):
    session = tmp_path / "session"
    output = tmp_path / "output"
    output.mkdir()
    short_id, short = _start_controller(session, output, max_seconds=0.25)
    short.join(timeout=3)
    assert not short.is_alive()
    completed = recording.read_status(session, short_id)
    assert completed["state"] == "completed"
    assert completed["reason"] == "max_seconds"

    long_id, ongoing = _start_controller(session, output)
    _wait_for_recording(session, long_id)
    stale = session / "recordings" / uuid4().hex
    stale.mkdir()
    recording._write(stale, {"state": "starting"})
    recording.shutdown(session)
    ongoing.join(timeout=3)
    stopped = recording.read_status(session, long_id)
    assert stopped["state"] == "completed"
    assert stopped["reason"] == "service_closed"


def test_ffmpeg_captures_the_requested_region_and_writes_compatible_mp4(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", SimpleNamespace(get_ffmpeg_exe=lambda: "ffmpeg.exe"))
    state = {"fps": 12, "region": [-15, 20, 200, 201], "max_seconds": 4}
    path = tmp_path / "a path with spaces.mp4"
    command = recording._ffmpeg_command(state, path)
    assert command[command.index("-probesize") + 1] == "32"
    assert command[command.index("-f"):command.index("-i") + 2] == [
        "-f", "gdigrab", "-framerate", "12", "-offset_x", "-15", "-offset_y", "20",
        "-video_size", "215x181", "-i", "desktop",
    ]
    assert command[command.index("-c:v") + 1] == "libx264"
    assert command[command.index("-vf") + 1] == "pad=ceil(iw/2)*2:ceil(ih/2)*2"
    assert command[command.index("-pix_fmt") + 1] == "yuv420p"
    assert "-an" in command
    assert command[-1] == str(path)
