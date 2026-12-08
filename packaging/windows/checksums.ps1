<#
  Write SHA256SUMS.txt in -Dist for the two files a release publishes: dos-win-mcp-setup.exe and
  the one dos_win_mcp-*.whl. Run it on the final bytes, after signing and verification.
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
