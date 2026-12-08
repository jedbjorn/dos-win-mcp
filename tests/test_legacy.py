import os
import subprocess
import sys

import pytest

from dos_win_mcp import cli, legacy

ORIGINAL = "def main():\n    print('0.2.0')\n"


@pytest.fixture
def venv(tmp_path):
    package = tmp_path / "venv" / "Lib" / "site-packages" / "dos_win_mcp"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "server.py").write_text(ORIGINAL)
    return tmp_path / "venv"


def module(venv):
    return venv / "Lib" / "site-packages" / "dos_win_mcp" / "server.py"


def test_forward_keeps_the_original_and_restore_puts_it_back(venv, tmp_path):
    target = str(tmp_path / "Programs" / "dos-win-mcp" / "python")
    assert legacy.status(venv)["state"] == "active"
    assert legacy.forward(venv, target)["state"] == "forwarded"
    assert module(venv).read_text().startswith(legacy.MARKER) and target in module(venv).read_text()
    assert module(venv).with_name("server.py.0.2.0").read_text() == ORIGINAL
    # A second setup run rewrites the forwarder and keeps the one original.
    assert legacy.forward(venv, target)["changed"] is True
    assert module(venv).with_name("server.py.0.2.0").read_text() == ORIGINAL
    assert legacy.restore(venv) == {"ok": True, "venv": str(venv), "state": "active", "changed": True}
    assert module(venv).read_text() == ORIGINAL and not module(venv).with_name("server.py.0.2.0").exists()
    assert legacy.restore(venv)["changed"] is False


def test_no_venv_is_nothing_to_do(tmp_path):
    assert legacy.forward(tmp_path / "none")["state"] == "absent"
    assert legacy.restore(tmp_path / "none")["changed"] is False


def test_a_target_inside_the_venv_is_refused(venv):
    assert legacy.forward(venv, str(venv / "Scripts"))["ok"] is False


@pytest.mark.skipif(os.name == "nt", reason="uses a shell script as the stand-in python.exe")
def test_the_forwarder_runs_the_target_python_with_the_same_arguments(venv, tmp_path):
    """What 0.2.0's dos-win-mcp.exe does: import dos_win_mcp.server from the venv and call main()."""
    target = tmp_path / "python"
    target.mkdir()
    fake = target / "python.exe"
    fake.write_text('#!/bin/sh\necho "$@"\nexit 3\n')
    fake.chmod(0o755)
    legacy.forward(venv, str(target))
    site = venv / "Lib" / "site-packages"
    code = ("import sys; sys.argv[1:] = ['attach', '--port', '8765']; "
            "from dos_win_mcp.server import main; main()")
    done = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": str(site)}, capture_output=True,
                          text=True)
    assert done.returncode == 3
    assert done.stdout.strip() == "-I -B -m dos_win_mcp attach --port 8765"


def test_the_cli_reports_json(venv, capsys):
    with pytest.raises(SystemExit) as exit_:
        cli.main(["legacy", "status", "--venv", str(venv), "--json"])
    assert exit_.value.code == 0 and '"state": "active"' in capsys.readouterr().out


def test_setup_recognises_the_forwarder_by_the_same_marker():
    from pathlib import Path

    setup = (Path(__file__).parents[1] / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")
    assert f"Pos('{legacy.MARKER}'" in setup
