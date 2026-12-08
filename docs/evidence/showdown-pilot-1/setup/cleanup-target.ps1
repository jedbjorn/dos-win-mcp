# Removes everything the showdown benchmark installed on the target machine.
# Run from the development host:
#   scp docs/evidence/showdown-pilot-1/setup/cleanup-target.ps1 <host>:showdown-cleanup.ps1
#   ssh <host> "powershell -NoProfile -ExecutionPolicy Bypass -File showdown-cleanup.ps1 & del showdown-cleanup.ps1"
# Pass -IncludeDosWinMcp to also remove dos-win-mcp (its virtual environment and scheduled task).
param([switch]$IncludeDosWinMcp)

$root = "$env:LOCALAPPDATA\showdown"

# The two rival servers run as interactive scheduled tasks.
foreach ($name in "showdown-windows-mcp", "showdown-terminator") {
    $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($task) {
        Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        "removed task $name"
    }
}
# Anything still running out of the benchmark folder: the servers, their Python and Node, the trial window,
# the recorder, the test portal's web server, and Edge on the test profile.
Get-CimInstance Win32_Process | Where-Object {
    ($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) -or
    ($_.Name -like "ffmpeg-win-*" -and $_.CommandLine -like "*\showdown\rec\*") -or
    ($_.Name -like "python*.exe" -and $_.CommandLine -like "*\showdown\portal\server.py*") -or
    ($_.Name -eq "msedge.exe" -and $_.CommandLine -like "*\showdown\edge-profile*")
} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; "stopped $($_.Name) ($($_.ProcessId))" }
Start-Sleep -Seconds 2

# Portable uv, Node.js, Windows-MCP, Terminator, their caches and logs, the trial window's program, the test
# portal and the Edge test profile all live in one folder.
# Terminator also writes screenshots and call logs to %LOCALAPPDATA%\mediar, created by this benchmark.
foreach ($path in $root, "C:\showdown-work", "$env:LOCALAPPDATA\mediar") {
    if (Test-Path $path) {
        Remove-Item -Recurse -Force $path -ErrorAction SilentlyContinue
        if (Test-Path $path) { "COULD NOT fully remove $path" } else { "removed $path" }
    }
}

if ($IncludeDosWinMcp) {
    Get-ScheduledTask -TaskName "dos-win-mcp-*" -ErrorAction SilentlyContinue | ForEach-Object {
        Stop-ScheduledTask -TaskName $_.TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false
        "removed task $($_.TaskName)"
    }
    Start-Sleep -Seconds 2
    $own = "$env:LOCALAPPDATA\dos-win-mcp"
    if (Test-Path $own) {
        Remove-Item -Recurse -Force $own -ErrorAction SilentlyContinue
        if (Test-Path $own) { "COULD NOT fully remove $own" } else { "removed $own" }
    }
}

# Not touched: %LOCALAPPDATA%\showdown-edge-backup, a copy of your own Edge settings files taken before the
# browser test (the test never opened your profile; delete the folder when you no longer want it), and
# %USERPROFILE%\.windows-mcp, which existed before the benchmark.
"left in place: $env:LOCALAPPDATA\showdown-edge-backup (restore point for your Edge settings)"
"left in place: $env:USERPROFILE\.windows-mcp (pre-existing)"
"remaining showdown tasks: " + @(Get-ScheduledTask -TaskName "showdown-*" -ErrorAction SilentlyContinue).Count
