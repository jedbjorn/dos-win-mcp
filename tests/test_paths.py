import json

import pytest

from dos_win_mcp import paths


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    folder = paths.state_dir()
    folder.mkdir(parents=True)
    return folder


def record(folder, **values):
    (folder / "install.json").write_text(json.dumps(values), encoding="utf-8")


def test_a_pip_install_uses_8765(state):
    assert paths.default_port("/venv/bin/python") == 8765


def test_the_installed_python_uses_the_port_setup_recorded(state, tmp_path):
    app = tmp_path / "Programs" / "dos-win-mcp"
    record(state, mode="quiet", version="0.3.0", app=str(app), port=18765)
    assert paths.default_port(str(app / "python" / "pythonw.exe")) == 18765
    # Another Python on the same machine, such as a 0.2.0 venv, keeps the default.
    assert paths.default_port(str(tmp_path / "venv" / "bin" / "python")) == 8765


@pytest.mark.parametrize("port", [0, 70000, "18765", True, None])
def test_a_bad_recorded_port_is_ignored(state, tmp_path, port):
    app = tmp_path / "app"
    record(state, mode="user", version="0.3.0", app=str(app), port=port)
    assert paths.default_port(str(app / "python" / "python.exe")) == 8765


def test_an_unreadable_record_is_a_pip_install(state):
    (state / "install.json").write_text("{not json", encoding="utf-8")
    assert paths.install_record() == {} and paths.install_mode() is None
    assert paths.default_port() == 8765
