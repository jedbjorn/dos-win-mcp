<#
  Adapted from jedbjorn/render-it packaging/windows/verify-signatures.ps1 (same owner).
  Check the Authenticode signatures on what dos-win-mcp signs itself: the final setup EXE,
  the staged Inno uninstaller (when the two-pass signing wrote one) and the first-party tray
  files. -Unsigned expects every one of them to be unsigned. Bundled third-party files keep
  their publishers' signatures and are not checked. See docs/windows-packaging.md.
#>
param(
    [Parameter(Mandatory)] [string] $Installer,
    [Parameter(Mandatory)] [string] $Stage,
    [string] $Signer = 'AnJ Arch-Tech LLC',
    [switch] $Unsigned
)
$ErrorActionPreference = 'Stop'
$checked = 0
$work = Join-Path ([IO.Path]::GetTempPath()) ('dos-win-mcp-sig-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null

function Assert-Signature([string] $path, [string] $label) {
    $file = Get-Item -LiteralPath $path
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Expected a regular file at $path."
    }
    # Authenticode selects a SIP by extension. Read the Inno .e32 probe as an EXE.
    $read = $file.FullName
    if ($file.Extension -eq '.e32') {
        $read = Join-Path $work 'uninstaller.exe'
        Copy-Item -LiteralPath $file.FullName -Destination $read -Force
    }
    $sig = Get-AuthenticodeSignature -LiteralPath $read
    $name = [Security.Cryptography.X509Certificates.X509NameType]::SimpleName
    $cn = if ($sig.SignerCertificate) { $sig.SignerCertificate.GetNameInfo($name, $false) } else { '' }
    $ts = if ($sig.TimeStamperCertificate) { $sig.TimeStamperCertificate.GetNameInfo($name, $false) } else { '' }
    Write-Host ("  {0,-10} signer '{1}'  timestamp '{2}'  {3}" -f $sig.Status, $cn, $ts, $label)
    if ($Unsigned) {
        if ($sig.Status -ne 'NotSigned') { throw "$label should be unsigned (status $($sig.Status))." }
    } elseif ($sig.Status -ne 'Valid' -or $cn -ne $Signer -or !$ts) {
        throw "$label needs a valid, timestamped signature from $Signer."
    }
    $script:checked++
}

$mode = if ($Unsigned) { 'unsigned' } else { "signed by CN=$Signer, timestamped" }
Write-Host "Expecting $mode"
try {
    Assert-Signature $Installer (Split-Path -Leaf $Installer)
    foreach ($e32 in @(Get-ChildItem -LiteralPath (Join-Path $Stage 'uninstaller') -Filter 'uninst-*.e32' -File -ErrorAction SilentlyContinue)) {
        Assert-Signature $e32.FullName "staged uninstaller $($e32.Name)"
    }
    $tray = Join-Path $Stage 'tray'
    if (Test-Path -LiteralPath $tray) {
        $own = @(Get-ChildItem -LiteralPath $tray -File | Where-Object { $_.Name -eq 'dos-win-mcp-tray.exe' -or $_.Name -like 'DosWinMcp*.dll' })
        if (!($own.Name -contains 'dos-win-mcp-tray.exe')) { throw "No dos-win-mcp-tray.exe in $tray." }
        foreach ($file in $own) { Assert-Signature $file.FullName "staged tray $($file.Name)" }
    }
} catch {
    Write-Host "::error::$($_.Exception.Message)"
    exit 1
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
Write-Host "$checked files checked: $mode."
