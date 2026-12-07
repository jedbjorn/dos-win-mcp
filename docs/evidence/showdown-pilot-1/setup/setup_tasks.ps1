$root = "$env:LOCALAPPDATA\showdown"
"existing ~/.windows-mcp (left untouched): " + ((Get-ChildItem "$env:USERPROFILE\.windows-mcp" -Force | Select-Object -ExpandProperty Name) -join ", ")
Set-Content -Path "$root\windows-mcp.toml" -Value "# Benchmark-only config. The user's own ~/.windows-mcp is not used.`n" -Encoding ASCII
Set-Content -Path "$root\run-windows-mcp.ps1" -Encoding ASCII -Value @'
$root = "$env:LOCALAPPDATA\showdown"
$env:ANONYMIZED_TELEMETRY = "false"
$env:UV_TOOL_DIR = "$root\uvtools"; $env:UV_CACHE_DIR = "$root\uvcache"; $env:UV_PYTHON_INSTALL_DIR = "$root\python"
Start-Process -FilePath "$root\bin\windows-mcp.exe" -ArgumentList 'serve','--transport','streamable-http','--host','127.0.0.1','--port','8771','--no-control','--config',"`"$root\windows-mcp.toml`"" -WindowStyle Hidden -RedirectStandardOutput "$root\logs\windows-mcp.out.log" -RedirectStandardError "$root\logs\windows-mcp.err.log" -Wait
'@
Set-Content -Path "$root\run-terminator.ps1" -Encoding ASCII -Value @'
$root = "$env:LOCALAPPDATA\showdown"
$env:PATH = "$root\node;$env:PATH"
$exe = (Get-ChildItem "$root\terminator\node_modules\terminator-mcp-win32-x64-msvc" -Filter "*.exe" | Select-Object -First 1).FullName
Start-Process -FilePath $exe -ArgumentList '-t','http','--port','8772','--host','127.0.0.1' -WindowStyle Hidden -RedirectStandardOutput "$root\logs\terminator.out.log" -RedirectStandardError "$root\logs\terminator.err.log" -Wait
'@
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
foreach ($name in "windows-mcp", "terminator") {
  $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$root\run-$name.ps1`"" -WorkingDirectory $root
  $principal = New-ScheduledTaskPrincipal -UserId $identity.User.Value -LogonType Interactive -RunLevel Highest
  $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  Register-ScheduledTask -TaskName "showdown-$name" -TaskPath '\' -Action $action -Principal $principal -Settings $settings -Force | Out-Null
  Start-ScheduledTask -TaskName "showdown-$name" -TaskPath '\'
}
Start-Sleep -Seconds 12
Get-ScheduledTask -TaskName "showdown-*" | Select-Object TaskName, State | Format-Table -AutoSize | Out-String
Get-NetTCPConnection -State Listen -LocalPort 8771, 8772, 8765 -ErrorAction SilentlyContinue | Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table -AutoSize | Out-String
foreach ($f in "windows-mcp.err", "windows-mcp.out", "terminator.err", "terminator.out") { "--- $f"; Get-Content "$root\logs\$f.log" -Tail 6 -ErrorAction SilentlyContinue }
