<#
  Write SHA256SUMS.txt in -Dist for the two files a release publishes: dos-win-mcp-setup.exe and
  the one dos_win_mcp-*.whl. Run it on the final bytes, after signing and verification.

  Published trays read this file to update themselves (tray/src/DosWinMcp.Tray.Core/Updates/Sha256Sums.cs), and
  compare its hash of dos-win-mcp-setup.exe with GitHub's `digest` of that release asset. Keep the format (64
  lower-case hex digits, two spaces, a bare file name, LF endings), the file name SHA256SUMS.txt and the asset name
  dos-win-mcp-setup.exe: a tray already installed cannot update past a release that changes them.
#>
param([Parameter(Mandatory)] [string] $Dist)
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $Dist
try {
    $files = @(Get-Item -LiteralPath dos-win-mcp-setup.exe) + @(Get-ChildItem -File -Filter 'dos_win_mcp-*.whl')
    if ($files.Count -ne 2) { throw "Expected the installer and one wheel, found: $($files.Name -join ', ')" }
    $lines = @($files | Sort-Object Name | ForEach-Object {
        '{0}  {1}' -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLower(), $_.Name
    })
    # LF line endings: `sha256sum -c` reads a CR as part of the file name.
    $path = Join-Path (Get-Location).ProviderPath 'SHA256SUMS.txt'
    [IO.File]::WriteAllText($path, (($lines -join "`n") + "`n"), [Text.Encoding]::ASCII)
    Get-Content -LiteralPath $path
} finally {
    Pop-Location
}
