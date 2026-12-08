import re
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_setup_closes_the_tray_by_the_window_name_the_tray_uses():
    setup = (ROOT / "packaging" / "windows" / "setup.iss").read_text(encoding="utf-8")
    paths = (ROOT / "tray" / "src" / "DosWinMcp.Tray.Core" / "Settings" / "TrayPaths.cs").read_text(encoding="utf-8")
    tray = re.search(r'WindowName = "([^"]+)"', paths).group(1)
    assert f"TrayWindowName = '{tray}';" in setup
