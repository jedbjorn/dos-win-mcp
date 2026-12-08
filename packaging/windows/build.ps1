# Adapted from the Windows build script of a sister project by the same owner.
# Windows entry point for the installer build. The work is in build.py, which runs on Linux too.
# Needs uv on PATH; the .NET SDK for the tray app; Inno Setup 6 (or -Phase fetch-inno).
#
#   ./packaging/windows/build.ps1                                     stage, publish the tray, pack dist\
#   ./packaging/windows/build.ps1 -SkipTray                           the same without the tray app
#   ./packaging/windows/build.ps1 -Phase stage -Stage C:\dwm\stage    stage only, to sign the tray first
#   ./packaging/windows/build.ps1 -Phase uninstaller -Stage C:\dwm\stage
#   ./packaging/windows/build.ps1 -Phase pack -Stage C:\dwm\stage [-SignedUninstaller]
#   ./packaging/windows/build.ps1 -Phase fetch-inno -Dest C:\dwm\inno
# See docs/windows-packaging.md.
param(
    [ValidateSet('build', 'stage', 'uninstaller', 'pack', 'fetch-inno')] [string]$Phase = 'build',
    [string]$Stage, [string]$Out, [string]$Iscc, [string]$Dest, [string]$Python,
    [switch]$SkipTray, [switch]$SignedUninstaller
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'On Linux, run packaging/windows/build.py with uv (see docs/windows-packaging.md).' }
if (!(Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv is not on PATH. Install it from https://docs.astral.sh/uv/.' }

$arguments = @($Phase)
if ($Stage) { $arguments += @('--stage', $Stage) }
if ($Out) { $arguments += @('--out', $Out) }
if ($Iscc) { $arguments += @('--iscc', $Iscc) }
if ($Dest) { $arguments += @('--dest', $Dest) }
if ($Python) { $arguments += @('--python', $Python) }
if ($SkipTray) { $arguments += '--skip-tray' }
if ($SignedUninstaller) { $arguments += '--signed-uninstaller' }

# Any Python 3.11 or newer runs build.py; uv fetches one if the machine has none.
& uv run --no-project --python '>=3.11' "$PSScriptRoot\build.py" @arguments
if ($LASTEXITCODE -ne 0) { throw "build.py $Phase failed ($LASTEXITCODE)" }
