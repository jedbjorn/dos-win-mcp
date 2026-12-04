param(
    [string]$Python = 'python.exe',
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [ValidateRange(1, 120)][int]$TimeoutSeconds = 15
)

& (Join-Path $PSScriptRoot '..\src\dos_win_mcp\start-desktop.ps1') @PSBoundParameters
