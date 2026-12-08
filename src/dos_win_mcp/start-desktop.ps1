param(
    [string]$Python = 'python.exe',
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [ValidateRange(1, 600)][int]$TimeoutSeconds = 60
)

# Kept for scripts that call it. Starting the service is `dos-win-mcp service start`, which `attach` also uses.
$ErrorActionPreference = 'Stop'
& $Python -m dos_win_mcp service start --port $Port --timeout $TimeoutSeconds
exit $LASTEXITCODE
