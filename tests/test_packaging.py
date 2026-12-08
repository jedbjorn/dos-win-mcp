import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def test_setup_closes_the_tray_by_the_window_name_the_tray_uses():
    setup = (ROOT / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")
    paths = (ROOT / "tray" / "src" / "DosWinMcp.Tray.Core" / "Settings" / "TrayPaths.cs").read_text(encoding="utf-8")
    tray = re.search(r'WindowName = "([^"]+)"', paths).group(1)
    assert f"TrayWindowName = '{tray}';" in setup


def _build_script():
    pytest.importorskip("tomllib")
    spec = importlib.util.spec_from_file_location("dwm_build", ROOT / "packaging" / "windows" / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_release_wheel_is_built_from_a_copy_with_the_licence(tmp_path):
    build = _build_script()
    assert "LICENSE" in build.project()["license-files"]
    source = build.copy_wheel_source(tmp_path / "source")
    assert (source / "pyproject.toml").is_file()
    assert (source / "src" / "dos_win_mcp" / "__init__.py").is_file()
    for name in build.project()["license-files"]:
        assert (source / name).read_bytes() == (ROOT / name).read_bytes()
