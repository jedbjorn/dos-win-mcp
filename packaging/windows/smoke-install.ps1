<#
  Install dos-win-mcp-setup.exe silently into a new folder, check the result, then uninstall
  it silently and check what is left. Used by the Windows installer workflow; also safe on a
  machine that already runs dos-win-mcp, because it uses its own folder and a port other than
  8765 (so the 0.2.0 migration and the existing service on 8765 are not touched).
  -AllowServiceErrors accepts setup's exit code 9 (installed, but a service step failed), for
  builds whose package has no CLI yet. -Signed checks that the installed first-party files (the
  uninstaller and the tray's own exe and DLLs) carry a valid, timestamped signature from -Signer;
  without it they must be unsigned.
#>
param(
    [Parameter(Mandatory)] [string] $Installer,
    [ValidateSet('quiet', 'user')] [string] $Mode = 'quiet',
    [ValidateRange(1, 65535)] [int] $Port = 18765,
    [string] $Dir,
    [switch] $AllowServiceErrors,
    [switch] $Signed,
    [string] $Signer = 'AnJ Arch-Tech LLC'
)
$ErrorActionPreference = 'Stop'
$Installer = (Resolve-Path -LiteralPath $Installer).Path
if (!$Dir) { $Dir = Join-Path ([IO.Path]::GetTempPath()) ('dwm-smoke-' + [guid]::NewGuid().ToString('N').Substring(0, 8)) }
if (Test-Path -LiteralPath $Dir) { throw "$Dir exists; give -Dir a new folder." }
if (Test-Path -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\dos-win-mcp_is1') {
    throw 'dos-win-mcp is already installed with this installer in this profile. Use a profile without it.'
}
$state = Join-Path $env:LOCALAPPDATA 'dos-win-mcp'
$record = Join-Path $state 'install.json'
if (Test-Path -LiteralPath $record) { throw "$record exists; this profile already has an installed dos-win-mcp." }
$bin = Join-Path $Dir 'bin'
$installLog = "$Dir-install.log"
$uninstallLog = "$Dir-uninstall.log"

function User-Path { [Environment]::GetEnvironmentVariable('Path', 'User') }
function Has-Bin { @((User-Path) -split ';' | Where-Object { $_.TrimEnd('\') -ieq $bin }).Count -gt 0 }

Write-Host "Installing $Mode mode into $Dir on port $Port"
$p = Start-Process -FilePath $Installer -Wait -PassThru -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/MODE=$Mode", "/PORT=$Port",
    "/DIR=`"$Dir`"", "/LOG=`"$installLog`"")
Get-Content -LiteralPath $installLog | Select-String -Pattern 'ERROR:|NOTE:|Mode:' | ForEach-Object { Write-Host "  $_" }
if ($p.ExitCode -eq 9 -and $AllowServiceErrors) {
    Write-Host "::warning::Setup exited 9: installed, but a service step failed (see above)."
} elseif ($p.ExitCode -ne 0) {
    throw "Silent install exited $($p.ExitCode). Log: $installLog"
}

foreach ($file in 'python\python.exe', 'python\pythonw.exe', 'bin\dos-win-mcp.cmd', 'contents.txt', 'unins000.exe') {
    if (!(Test-Path -LiteralPath (Join-Path $Dir $file) -PathType Leaf)) { throw "Missing $file in $Dir." }
}
# No double quotes: Windows PowerShell 5 drops them from native arguments.
& (Join-Path $Dir 'python\python.exe') -I -B -c 'import dos_win_mcp, mcp, PIL, pywinauto, win32com.client, pythoncom; print(dos_win_mcp.__file__)'
if ($LASTEXITCODE -ne 0) { throw 'The private Python cannot import dos_win_mcp and its dependencies.' }
$installed = Get-Content -LiteralPath $record -Raw | ConvertFrom-Json
if ($installed.mode -ne $Mode) { throw "install.json says mode '$($installed.mode)', expected '$Mode'." }
if (!(Has-Bin)) { throw "$bin is not on the user PATH." }
$run = (Get-ItemProperty -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).'dos-win-mcp'
if ($Mode -eq 'quiet' -and $run) { throw 'Quiet mode left a tray Run value.' }
Write-Host "Installed: $Dir (install.json $($installed | ConvertTo-Json -Compress))"
if ($installed.port -ne $Port) { throw "install.json says port $($installed.port), expected $Port." }

# The service: its task runs this install's Python, starts at sign-in, and answers on the port.
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$taskName = "dos-win-mcp-$sid-$Port"
$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if (!$task) { throw "No scheduled task $taskName." }
$runs = $task.Actions[0].Execute
if ($runs -ine (Join-Path $Dir 'python\pythonw.exe')) { throw "Task $taskName runs $runs, not this install." }
if (!@($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' }).Count) {
    throw "Task $taskName has no logon trigger."
}
$status = & (Join-Path $bin 'dos-win-mcp.cmd') service status --port $Port --json | ConvertFrom-Json
Write-Host "  service: $($status | ConvertTo-Json -Compress)"
if ($status.state -ne 'running' -and !$AllowServiceErrors) { throw "The service on port $Port is $($status.state)." }

# The shipped first-party files, as installed.
$own = @(Get-Item -LiteralPath (Join-Path $Dir 'unins000.exe'))
$tray = Join-Path $Dir 'tray'
if (Test-Path -LiteralPath $tray) {
    $own += @(Get-ChildItem -LiteralPath $tray -File | Where-Object { $_.Name -in @('dos-win-mcp-tray.exe', 'dos-win-mcp-tray.dll') -or $_.Name -like 'DosWinMcp*.dll' })
}
$name = [Security.Cryptography.X509Certificates.X509NameType]::SimpleName
foreach ($file in $own) {
    $sig = Get-AuthenticodeSignature -LiteralPath $file.FullName
    $cn = if ($sig.SignerCertificate) { $sig.SignerCertificate.GetNameInfo($name, $false) } else { '' }
    Write-Host ("  {0,-10} signer '{1}'  timestamped {2}  installed {3}" -f $sig.Status, $cn, [bool]$sig.TimeStamperCertificate, $file.Name)
    if ($Signed) {
        if ($sig.Status -ne 'Valid' -or $cn -ne $Signer -or !$sig.TimeStamperCertificate) {
            throw "Installed $($file.Name) needs a valid, timestamped signature from $Signer."
        }
    } elseif ($sig.Status -ne 'NotSigned') {
        throw "Installed $($file.Name) should be unsigned (status $($sig.Status))."
    }
}

$u = Start-Process -FilePath (Join-Path $Dir 'unins000.exe') -Wait -PassThru -ArgumentList @(
    '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$uninstallLog`"")
if ($u.ExitCode -ne 0) { throw "Silent uninstall exited $($u.ExitCode). Log: $uninstallLog" }
# The uninstaller finishes from a temporary copy; give it a moment to remove the folder.
for ($i = 0; $i -lt 40 -and (Test-Path -LiteralPath (Join-Path $Dir 'python')); $i++) { Start-Sleep -Milliseconds 250 }
if (Test-Path -LiteralPath (Join-Path $Dir 'python')) { throw "Uninstall left $Dir\python." }
if (Has-Bin) { throw "Uninstall left $bin on the user PATH." }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { throw "Uninstall left the task $taskName." }
if (Test-Path -LiteralPath $record) { throw "Uninstall left $record." }
if (!(Test-Path -LiteralPath $state)) { throw "Silent uninstall removed the state folder $state; it must keep it." }
if (Test-Path -LiteralPath 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\dos-win-mcp_is1') { throw 'Uninstall left its registry key.' }
Write-Host "Uninstalled cleanly. Logs: $installLog, $uninstallLog"
