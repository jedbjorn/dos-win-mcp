#!/usr/bin/env bash
# Adapted from rst-c build/stage.sh (its tray target), same owner.
# Changes: dos-win-mcp's tray is published self-contained (contract: no .NET runtime needed on the machine), so the
# check looks for the bundled runtime rather than a runtimeconfig rollForward; the version comes from pyproject.toml;
# the tests run first.
#
# Usage: tray/build.sh [Release|Debug]
#   Runs the tests, then publishes dos-win-mcp-tray.exe (win-x64, self-contained, a folder, not a single file) into
#   tray/out/publish/ and checks the outputs. Works on Linux (EnableWindowsTargeting) and Windows (Git Bash).
#   DOS_WIN_MCP_VERSION overrides the version (a.b.c); unset, pyproject.toml's version is used.
#   DOTNET overrides the dotnet command; unset, ~/.dotnet/dotnet when present, else dotnet on PATH.

set -euo pipefail
export DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1

KIND="${1:-Release}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
OUT="$HERE/out/publish"

if [ -z "${DOTNET:-}" ]; then
  if [ -x "$HOME/.dotnet/dotnet" ]; then DOTNET="$HOME/.dotnet/dotnet"; else DOTNET=dotnet; fi
fi

VERSION="${DOS_WIN_MCP_VERSION:-}"
if [ -z "$VERSION" ]; then
  VERSION="$(sed -n 's/^version *= *"\([0-9][0-9a-z.+-]*\)".*/\1/p' "$ROOT/pyproject.toml" | head -n 1)"
fi
if [ -z "$VERSION" ]; then echo "no version in pyproject.toml" >&2; exit 2; fi

echo "==> tests"
"$DOTNET" test "$HERE/tests/DosWinMcp.Tray.Tests/DosWinMcp.Tray.Tests.csproj" -c "$KIND" -v quiet

echo "==> dotnet publish DosWinMcp.Tray -c $KIND (version $VERSION, win-x64, self-contained)"
rm -rf "$OUT"
"$DOTNET" publish "$HERE/src/DosWinMcp.Tray/DosWinMcp.Tray.csproj" -c "$KIND" \
  -r win-x64 --self-contained true -p:Version="$VERSION" -p:DebugType=none -p:DebugSymbols=false \
  -o "$OUT" -v minimal

for f in dos-win-mcp-tray.exe dos-win-mcp-tray.dll DosWinMcp.Tray.Core.dll dos-win-mcp-tray.runtimeconfig.json \
         hostfxr.dll hostpolicy.dll coreclr.dll System.Private.CoreLib.dll PresentationFramework.dll wpfgfx_cor3.dll; do
  if [ ! -f "$OUT/$f" ]; then echo "tray publish is missing $f" >&2; exit 2; fi
done
grep -q '"includedFrameworks"' "$OUT/dos-win-mcp-tray.runtimeconfig.json" \
  || { echo "dos-win-mcp-tray.runtimeconfig.json is not self-contained" >&2; exit 2; }

# No third-party runtime package ships: every managed DLL is the tray's own or Microsoft's runtime.
python3 - "$OUT" <<'EOF'
import json, sys, pathlib
out = pathlib.Path(sys.argv[1])
deps = json.loads((out / "dos-win-mcp-tray.deps.json").read_text(encoding="utf-8"))
packages = [k for k, v in deps["libraries"].items() if v.get("type") == "package" and not k.lower().startswith("runtimepack.")]
if packages:
    sys.exit("third-party packages in the publish: " + ", ".join(packages))
EOF

# The version stamp: the exe's informational version is the package version.
strings -el "$OUT/dos-win-mcp-tray.dll" | grep -qx "$VERSION" \
  || { echo "dos-win-mcp-tray.dll does not carry version $VERSION" >&2; exit 2; }

files="$(find "$OUT" -type f | wc -l)"
size="$(du -sh "$OUT" | cut -f1)"
echo "==> published $OUT: $files files, $size"
echo "==> done"
