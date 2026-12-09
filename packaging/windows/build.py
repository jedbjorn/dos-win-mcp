# Adapted from the Windows build and contents scripts of a sister project by the same owner.
"""Stage the private Python, the package and the tray app, then compile the Inno Setup installer.

Runs on Windows and on Linux (Inno Setup's compiler under Wine). Standard library only.
Nothing here names a Python, package or tool version: each build resolves the newest ones.

    build.py build [--out DIR] [--skip-tray]          stage in a temporary folder and pack
    build.py stage --stage DIR [--skip-tray]          stage only (for signing the tray app)
    build.py uninstaller --stage DIR                  write the uninstaller to sign (two-pass signing)
    build.py pack --stage DIR [--signed-uninstaller]  compile dist/dos-win-mcp-setup.exe
    build.py fetch-inno --dest DIR                    install the newest Inno Setup 6 into DIR

See docs/windows-packaging.md.
"""

from __future__ import annotations

import argparse
import email.parser
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"
PLATFORM = "x86_64-pc-windows-msvc"
TRAY_EXE = "dos-win-mcp-tray.exe"
TRAY_PROJECT = ROOT / "tray" / "src" / "DosWinMcp.Tray" / "DosWinMcp.Tray.csproj"
INNO_MAJOR = 6


class BuildError(Exception):
    pass


def run(*args, capture=False, check=True, cwd=None, env=None) -> subprocess.CompletedProcess:
    print("+", " ".join(str(a) for a in args), flush=True)
    done = subprocess.run([str(a) for a in args], cwd=cwd, env=env, text=True,
                          stdout=subprocess.PIPE if capture else None)
    if check and done.returncode:
        raise BuildError(f"{Path(str(args[0])).name} failed with exit code {done.returncode}")
    return done


def project() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def numeric(version: str) -> str | None:
    """Windows file versions take up to four numbers."""
    return version if re.fullmatch(r"\d+(\.\d+){0,3}", version) else None


def uv() -> str:
    found = shutil.which("uv")
    if not found:
        raise BuildError("uv is not on PATH. Install it from https://docs.astral.sh/uv/.")
    return found


# ---- Python -------------------------------------------------------------------------------

def python_candidates() -> list[dict]:
    """Newest patch of each final CPython 3.x minor that uv can download for Windows x64."""
    listing = json.loads(run(uv(), "python", "list", "--only-downloads", "--all-platforms",
                             "--output-format", "json", capture=True).stdout)
    best: dict[int, dict] = {}
    for item in listing:
        version = item.get("version", "")
        if (item.get("implementation") != "cpython" or item.get("os") != "windows"
                or item.get("arch") != "x86_64" or item.get("variant") != "default"
                or not re.fullmatch(r"3\.\d+\.\d+", version)):
            continue
        minor = int(version.split(".")[1])
        if minor not in best or _key(version) > _key(best[minor]["version"]):
            best[minor] = item
    return [best[m] for m in sorted(best, reverse=True)]


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


def resolve(work: Path, forced: str | None) -> tuple[dict, Path]:
    """Pick the newest Python whose Windows wheels satisfy every dependency; lock them with hashes."""
    tried = []
    for item in python_candidates():
        version = item["version"]
        if forced and not (version == forced or version.startswith(forced + ".")):
            continue
        lock = work / f"requirements-{version}.txt"
        done = run(uv(), "pip", "compile", ROOT / "pyproject.toml", "--python-version", version,
                   "--python-platform", PLATFORM, "--only-binary", ":all:", "--generate-hashes",
                   "--no-header", "--quiet", "--output-file", lock, check=False)
        if done.returncode == 0:
            print(f"Python {version}: every dependency has a Windows wheel.")
            return item, lock
        tried.append(version)
        print(f"Python {version}: dependencies do not resolve with Windows wheels; trying an older Python.")
    raise BuildError(f"No Python resolves the dependencies with Windows wheels (tried {', '.join(tried) or 'none'}).")


def copy_wheel_source(source: Path) -> Path:
    """Copy what the package wheel is built from: src/, pyproject.toml and its license-files."""
    shutil.copytree(ROOT / "src", source / "src",
                    ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
    shutil.copyfile(ROOT / "pyproject.toml", source / "pyproject.toml")
    # The wheel must carry these. setuptools only warns when one is missing, so a test checks this copy.
    for name in project().get("license-files", []):
        shutil.copyfile(ROOT / name, source / name)
    return source


def stage_python(stage: Path, work: Path, forced: str | None) -> str:
    item, lock = resolve(work, forced)
    version = item["version"]
    installs = work / "python-installs"
    # uv checks each download against the SHA-256 in its own download list.
    run(uv(), "python", "install", "--install-dir", installs, "--no-bin", "--no-registry", item["key"])
    source = next(p for p in installs.iterdir() if p.is_dir() and p.name.startswith(f"cpython-{version}-windows"))
    shutil.copytree(source, stage / "python",
                    ignore=lambda d, names: [n for n in names if os.path.islink(os.path.join(d, n))])
    site = stage / "python" / "Lib" / "site-packages"
    common = ["--target", site, "--python-platform", PLATFORM, "--python-version", version,
              "--no-deps", "--link-mode", "copy"]
    run(uv(), "pip", "install", *common, "--only-binary", ":all:", "--require-hashes", "-r", lock)
    # Build from a copy: setuptools writes build/ and *.egg-info beside the sources.
    source = copy_wheel_source(work / "source")
    wheels = work / "wheel"
    run(uv(), "build", "--wheel", "--out-dir", wheels, source)
    wheel = next(wheels.glob("dos_win_mcp-*.whl"))
    run(uv(), "pip", "install", *common, wheel)
    # Keep the wheel the installer carries; a release publishes it beside the installer.
    (stage / "wheel").mkdir()
    shutil.copyfile(wheel, stage / "wheel" / wheel.name)
    # --target writes console scripts for the build platform; the installer uses -m instead.
    shutil.rmtree(site / "bin", ignore_errors=True)
    if not (site / "dos_win_mcp" / "__init__.py").is_file():
        raise BuildError("The staged Python has no dos_win_mcp package.")
    # The app runs with -B, so it never writes bytecode. Ship it instead, or every start compiles
    # mcp, pydantic and the rest again. A .pyc depends only on the Python minor, so a host CPython
    # of the same version compiles it on any OS; unchecked-hash pycs ignore file times, and an
    # upgrade replaces the whole folder.
    done = run(uv(), "run", "--no-project", "--python", version, "python", "-m", "compileall", "-q",
               "-j", "0", "--invalidation-mode", "unchecked-hash", site, check=False)
    if done.returncode:
        print("compileall could not compile some files (their sources still run); continuing.")
    shutil.copyfile(lock, stage / "requirements.txt")
    return version


def inventory(stage: Path, version: str, python: str) -> list[str]:
    lines = [f"dos-win-mcp {version} | Windows installer",
             f"CPython {python} | PSF-2.0 (see python/LICENSE.txt)"]
    parser = email.parser.Parser()
    site = stage / "python" / "Lib" / "site-packages"
    found = []
    for meta in site.glob("*.dist-info/METADATA"):
        data = parser.parsestr(meta.read_text(encoding="utf-8", errors="replace"), headersonly=True)
        name = data.get("License-Expression") or data.get("License") or ", ".join(
            c.split(" :: ")[-1] for c in data.get_all("Classifier", []) if c.startswith("License ::"))
        label = name.splitlines()[0] if name else "No licence declared"
        found.append(f"{data['Name']} {data['Version']} | {label}")
    lines += sorted(found, key=str.lower)
    if (stage / "tray" / TRAY_EXE).is_file():
        lines.append(f"dos-win-mcp tray {version} | with the self-contained .NET runtime (MIT, Microsoft)")
    return lines


# ---- Tray app -----------------------------------------------------------------------------

def tray_version_args(version: str, tag: str | None) -> list[str]:
    """The tray's version properties. A release candidate's tag run (DWM_RELEASE_TAG=v<version>-rc.<n>) stamps the
    suffix into the informational version the tray reports, so that its update check counts it as older than the
    release <version>; the file version stays numeric."""
    if not numeric(version):
        return []
    args = [f"-p:Version={version}"]
    match = re.fullmatch(rf"v{re.escape(version)}-(rc\.\d+)", tag or "")
    if match:
        args.append(f"-p:InformationalVersion={version}-{match.group(1)}")
    return args


def stage_tray(stage: Path, version: str) -> None:
    if not (ROOT / "tray").is_dir():
        raise BuildError("This checkout has no tray/ folder, so there is no tray app to publish. "
                         "Pass --skip-tray to build an installer without it.")
    if not TRAY_PROJECT.is_file():
        raise BuildError(f"Missing the tray project {TRAY_PROJECT.relative_to(ROOT)}. "
                         "Pass --skip-tray to build an installer without it.")
    # As tray/build.sh: $DOTNET, else dotnet on PATH, else a user install from dotnet-install (~/.dotnet).
    home_dotnet = Path.home() / ".dotnet" / ("dotnet.exe" if WINDOWS else "dotnet")
    dotnet = os.environ.get("DOTNET") or shutil.which("dotnet") or (str(home_dotnet) if home_dotnet.is_file() else None)
    if not dotnet:
        raise BuildError("The .NET SDK (dotnet) is not on PATH; it publishes the tray app. "
                         "Pass --skip-tray to build an installer without it.")
    # The whole WPF runtime ships (no trimming); debug symbols do not.
    args = [dotnet, "publish", TRAY_PROJECT, "-c", "Release", "-r", "win-x64", "--self-contained", "true",
            "-p:DebugType=none", "-p:DebugSymbols=false", "-o", stage / "tray", "--nologo"]
    args += tray_version_args(version, os.environ.get("DWM_RELEASE_TAG"))
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    run(*args, env=env)
    tray = stage / "tray"
    if not (tray / TRAY_EXE).is_file():
        raise BuildError(f"The tray publish wrote no {TRAY_EXE}. Its project needs "
                         "<AssemblyName>dos-win-mcp-tray</AssemblyName>.")
    # Only the tray's own assemblies and Microsoft's runtime: no third-party package ships.
    deps = json.loads((tray / "dos-win-mcp-tray.deps.json").read_text(encoding="utf-8"))
    packages = [name for name, item in deps.get("libraries", {}).items()
                if item.get("type") == "package" and not name.lower().startswith("runtimepack.")]
    if packages:
        raise BuildError("Third-party packages in the tray publish: " + ", ".join(packages))
    files = [p for p in tray.rglob("*") if p.is_file()]
    print(f"Tray app: {len(files)} files, {sum(p.stat().st_size for p in files) / 2**20:.1f} MiB")


def find_icon() -> Path | None:
    for base in (HERE, ROOT / "tray"):
        found = sorted(base.rglob("dos-win-mcp.ico")) if base.is_dir() else []
        found = [p for p in found if "bin" not in p.parts and "obj" not in p.parts]
        if found:
            return found[0]
    return None


def stage_all(stage: Path, skip_tray: bool, forced_python: str | None) -> None:
    if stage.exists() and any(stage.iterdir()):
        raise BuildError(f"{stage} is not empty.")
    stage.mkdir(parents=True, exist_ok=True)
    version = project()["version"]
    with tempfile.TemporaryDirectory(prefix="dwm-build-") as tmp:
        python = stage_python(stage, Path(tmp), forced_python)
    (stage / "bin").mkdir()
    shim = (HERE / "dos-win-mcp.cmd").read_text(encoding="utf-8").strip()
    (stage / "bin" / "dos-win-mcp.cmd").write_bytes((shim + "\r\n").encode("ascii"))
    if skip_tray:
        print("Skipping the tray app (--skip-tray). The installer will have no tray, shortcut or Run value.")
    else:
        stage_tray(stage, version)
    icon = find_icon()
    if icon:
        shutil.copyfile(icon, stage / "dos-win-mcp.ico")
    (stage / "contents.txt").write_text("\n".join(inventory(stage, version, python)) + "\n", encoding="utf-8")
    (stage / "version.txt").write_text(version + "\n", encoding="ascii")
    print(f"Staged dos-win-mcp {version} with Python {python} in {stage}")


# ---- Inno Setup ---------------------------------------------------------------------------

def windows_path(path: Path) -> str:
    if WINDOWS:
        return str(path)
    return run("winepath", "-w", path, capture=True).stdout.strip()


def find_iscc(given: str | None) -> Path:
    candidates = [given, os.environ.get("DWM_ISCC"), shutil.which("ISCC.exe") or shutil.which("iscc")]
    if WINDOWS:
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                     os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
            if base:
                candidates.append(os.path.join(base, f"Inno Setup {INNO_MAJOR}", "ISCC.exe"))
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    raise BuildError(f"Inno Setup {INNO_MAJOR} not found. Pass --iscc, set DWM_ISCC, "
                     "or run: build.py fetch-inno --dest <folder>")


def iscc(compiler: Path, *args: str, check=True) -> int:
    # /Qp: print warnings, errors and progress, not every file.
    command = [compiler, "/Qp", *args] if WINDOWS else ["wine", compiler, "/Qp", *args]
    env = dict(os.environ)
    env.setdefault("WINEDEBUG", "-all")
    return run(*command, check=check, env=env).returncode


def defines(stage: Path) -> list[str]:
    version_file = stage / "version.txt"
    if not version_file.is_file():
        raise BuildError(f"Not a staged folder: {stage}")
    version = version_file.read_text(encoding="ascii").strip()
    result = [f"/DAppVersion={version}", f"/DStage={windows_path(stage)}"]
    if numeric(version):
        result.append(f"/DNumericVersion={version}")
    if (stage / "tray" / TRAY_EXE).is_file():
        result.append("/DHaveTray")
    if (stage / "dos-win-mcp.ico").is_file():
        result.append(f"/DIcon={windows_path(stage / 'dos-win-mcp.ico')}")
    return result


def uninstallers(stage: Path) -> list[Path]:
    folder = stage / "uninstaller"
    return sorted(folder.glob("uninst-*.e32")) if folder.is_dir() else []


def write_uninstaller(stage: Path, compiler: Path) -> Path:
    """Inno writes the uninstaller it would embed under a name derived from its contents.
    Sign that file, then pack with --signed-uninstaller using the same compiler and inputs."""
    target = stage / "uninstaller"
    if target.exists():
        raise BuildError(f"{target} exists; stage again for a new uninstaller.")
    target.mkdir()
    with tempfile.TemporaryDirectory(prefix="dwm-probe-") as probe:
        code = iscc(compiler, *defines(stage), "/DProbe", f"/DSignedUninstallerDir={windows_path(target)}",
                    f"/O{windows_path(Path(probe))}", windows_path(HERE / "setup.iss"), check=False)
    copies = uninstallers(stage)
    if len(copies) != 1:
        raise BuildError(f"Inno Setup wrote {len(copies)} uninstaller copies (ISCC exit code {code}).")
    print(f"Uninstaller to sign: {copies[0]} (ISCC exit code {code}; a missing signature is expected here)")
    return copies[0]


def pack(stage: Path, out: Path, compiler: Path, signed_uninstaller: bool) -> Path:
    args = defines(stage)
    if signed_uninstaller:
        if len(uninstallers(stage)) != 1:
            raise BuildError("Run the uninstaller step and sign its file first.")
        args.append(f"/DSignedUninstallerDir={windows_path(stage / 'uninstaller')}")
    out.mkdir(parents=True, exist_ok=True)
    iscc(compiler, *args, f"/O{windows_path(out)}", windows_path(HERE / "setup.iss"))
    if signed_uninstaller and len(uninstallers(stage)) != 1:
        raise BuildError("Inno Setup did not use the signed uninstaller.")
    installer = out / "dos-win-mcp-setup.exe"
    shutil.copyfile(stage / "contents.txt", out / "dos-win-mcp-setup-contents.txt")
    shutil.copyfile(stage / "requirements.txt", out / "dos-win-mcp-setup-requirements.txt")
    for wheel in (stage / "wheel").glob("*.whl"):
        shutil.copyfile(wheel, out / wheel.name)
    digest = hashlib.sha256(installer.read_bytes()).hexdigest()
    size = installer.stat().st_size / 2**20
    print(f"{'Built with the signed uninstaller' if signed_uninstaller else 'Built'}: {installer} "
          f"({size:.1f} MiB, SHA-256 {digest})")
    return installer


# ---- Fetch Inno Setup ---------------------------------------------------------------------

def fetch_inno(dest: Path) -> Path:
    """Install the newest Inno Setup 6.x release into dest, checked against GitHub's asset digest."""
    request = urllib.request.Request("https://api.github.com/repos/jrsoftware/issrc/releases?per_page=50",
                                     headers={"Accept": "application/vnd.github+json"})
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=60) as response:
        releases = json.load(response)
    best = None
    for release in releases:
        if release.get("prerelease") or release.get("draft"):
            continue
        for asset in release.get("assets", []):
            match = re.fullmatch(rf"innosetup-({INNO_MAJOR}\.\d+\.\d+)\.exe", asset["name"])
            if match and (best is None or _key(match[1]) > _key(best[0])):
                best = (match[1], asset)
    if not best:
        raise BuildError(f"No Inno Setup {INNO_MAJOR}.x release found.")
    version, asset = best
    digest = (asset.get("digest") or "").removeprefix("sha256:")
    if not digest:
        raise BuildError(f"GitHub lists no digest for {asset['name']}.")
    with tempfile.TemporaryDirectory(prefix="dwm-inno-") as tmp:
        exe = Path(tmp) / asset["name"]
        with urllib.request.urlopen(asset["browser_download_url"], timeout=300) as response:
            exe.write_bytes(response.read())
        if hashlib.sha256(exe.read_bytes()).hexdigest() != digest:
            raise BuildError(f"SHA-256 mismatch for {asset['name']}.")
        print(f"Inno Setup {version}: SHA-256 {digest} verified.")
        if WINDOWS:
            # Windows PowerShell started from PowerShell 7 inherits its PSModulePath and then cannot
            # load its own Microsoft.PowerShell.Security; give it its default module path.
            clean = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
            status = run("powershell", "-NoProfile", "-Command",
                         f"(Get-AuthenticodeSignature -LiteralPath '{exe}').Status", capture=True,
                         env=clean).stdout.strip()
            if status != "Valid":
                raise BuildError(f"{asset['name']} has no valid Authenticode signature ({status}).")
        dest.mkdir(parents=True, exist_ok=True)
        command = [exe] if WINDOWS else ["wine", exe]
        env = dict(os.environ)
        env.setdefault("WINEDEBUG", "-all")
        run(*command, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/CURRENTUSER",
            "/NOICONS", f"/DIR={windows_path(dest)}", env=env)
    compiler = dest / "ISCC.exe"
    if not compiler.is_file():
        raise BuildError(f"Inno Setup did not install {compiler}.")
    print(f"ISCC: {compiler}")
    return compiler


# ---- Command line -------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="phase", required=True)
    for name in ("build", "stage", "uninstaller", "pack"):
        p = sub.add_parser(name)
        p.add_argument("--stage", type=Path, required=name in ("stage", "uninstaller", "pack"))
        if name in ("build", "stage"):
            p.add_argument("--skip-tray", action="store_true", help="build without the tray app")
            p.add_argument("--python", help="limit to this Python minor, e.g. 3.13 (default: newest that works)")
        if name in ("build", "uninstaller", "pack"):
            p.add_argument("--iscc", help="path to ISCC.exe")
        if name in ("build", "pack"):
            p.add_argument("--out", type=Path, default=ROOT / "dist")
        if name == "pack":
            p.add_argument("--signed-uninstaller", action="store_true")
    p = sub.add_parser("fetch-inno")
    p.add_argument("--dest", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.phase == "fetch-inno":
            fetch_inno(args.dest.resolve())
        elif args.phase == "stage":
            stage_all(args.stage.resolve(), args.skip_tray, args.python)
        elif args.phase == "uninstaller":
            write_uninstaller(args.stage.resolve(), find_iscc(args.iscc))
        elif args.phase == "pack":
            pack(args.stage.resolve(), args.out.resolve(), find_iscc(args.iscc), args.signed_uninstaller)
        else:
            compiler = find_iscc(args.iscc)
            if args.stage:
                stage = args.stage.resolve()
                stage_all(stage, args.skip_tray, args.python)
                pack(stage, args.out.resolve(), compiler, False)
            else:
                with tempfile.TemporaryDirectory(prefix="dwm-stage-") as tmp:
                    stage_all(Path(tmp) / "stage", args.skip_tray, args.python)
                    pack(Path(tmp) / "stage", args.out.resolve(), compiler, False)
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
