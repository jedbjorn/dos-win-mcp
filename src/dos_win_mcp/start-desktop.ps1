param(
    [string]$Python = 'python.exe',
    [ValidateRange(1, 65535)][int]$Port = 8765,
    [ValidateRange(1, 120)][int]$TimeoutSeconds = 15
)

$ErrorActionPreference = 'Stop'
$url = "http://127.0.0.1:$Port/mcp"
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$caller = [Security.Principal.WindowsPrincipal]::new($identity)
$runLevel = if ($caller.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { 'Highest' } else { 'Limited' }
$taskName = "dos-win-mcp-$($identity.User.Value)-$Port"
$statePath = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'dos-win-mcp'
$logPath = Join-Path $statePath "desktop-$Port.log"

function Test-DesktopMcp {
    $body = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"dos-win-mcp-launcher","version":"1"}}}'
    try {
        $response = Invoke-RestMethod -Uri $url -Method Post -ContentType 'application/json' `
            -Headers @{ Accept = 'application/json, text/event-stream' } -Body $body -TimeoutSec 2 -UseBasicParsing
        return $response.result.serverInfo.name -eq 'dos-win-mcp'
    } catch {
        return $false
    }
}

if (Test-DesktopMcp) {
    Write-Output "Desktop MCP is already ready at $url"
    return
}

$task = Get-ScheduledTask -TaskName $taskName -TaskPath '\' -ErrorAction SilentlyContinue
if (-not $task -or $task.State -notin @('Running', 'Queued')) {
    $pythonPath = (Get-Command $Python -CommandType Application | Select-Object -First 1).Path
    $pythonw = Join-Path (Split-Path -Parent $pythonPath) 'pythonw.exe'
    if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf)) {
        throw "Could not find pythonw.exe beside '$pythonPath'. Pass -Python with the path to the Python installation containing dos-win-mcp."
    }
    New-Item -ItemType Directory -Path $statePath -Force | Out-Null

    # Give the windowless interpreter real streams before importing the server and its logger.
    $bootstrap = @'
import os
import sys
import traceback

log = open(sys.argv[1], 'a', encoding='utf-8', buffering=1)
sys.stdout = sys.__stdout__ = sys.stderr = sys.__stderr__ = log
sys.stdin = sys.__stdin__ = open(os.devnull, encoding='utf-8')
try:
    from dos_win_mcp.server import main

    sys.argv[1:] = ['serve', '--port', sys.argv[2]]
    main()
except Exception:
    traceback.print_exc()
    sys.exit(1)
'@
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($bootstrap))
    $arguments = '-c "exec(__import__(''base64'').b64decode(''{0}''))" "{1}" {2}' -f $encoded, $logPath, $Port
    if (-not $task -or $task.Actions.Execute -ne $pythonw -or $task.Actions.Arguments -ne $arguments -or
        [string]$task.Principal.RunLevel -ne $runLevel) {
        $action = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $statePath
        $principal = New-ScheduledTaskPrincipal -UserId $identity.User.Value -LogonType Interactive -RunLevel $runLevel
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Action $action -Principal $principal `
            -Settings $settings -Force | Out-Null
    }
    try {
        Start-ScheduledTask -TaskName $taskName -TaskPath '\'
    } catch {
        throw "Could not start task '$taskName' in the desktop session for $($identity.Name). Confirm that this user is signed in. $($_.Exception.Message)"
    }
}

$timer = [Diagnostics.Stopwatch]::StartNew()
do {
    if (Test-DesktopMcp) {
        Write-Output "Desktop MCP is ready at $url. Task '$taskName'. Log '$logPath'."
        return
    }
    Start-Sleep -Milliseconds 250
} while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds)

$task = Get-ScheduledTask -TaskName $taskName -TaskPath '\'
$status = Get-ScheduledTaskInfo -TaskName $taskName -TaskPath '\'
$result = '0x{0:X8}' -f $status.LastTaskResult
throw "Desktop MCP did not answer at $url. Confirm that $($identity.Name) is signed in. Task '$taskName' is $($task.State) with last result $result. Log '$logPath'."
