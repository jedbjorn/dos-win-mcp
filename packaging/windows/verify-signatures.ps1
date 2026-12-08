<#
  Adapted from jedbjorn/render-it packaging/windows/verify-signatures.ps1 and rst-c
  build/verify-signatures.ps1 (same owner; the digest and description checks are RST-C's).
  Check the Authenticode signatures on what dos-win-mcp signs itself: the final setup EXE, the
  staged Inno uninstaller and the first-party tray files (dos-win-mcp-tray.exe, dos-win-mcp-tray.dll, DosWinMcp*.dll).
  Signed (the default): every one must be Valid, signed by -Signer, timestamped, with a SHA-256
  digest and -Description as the program name; the uninstaller and the tray must be present.
  -Unsigned: every one present must be unsigned. Bundled third-party files (Python, its wheels,
  the .NET runtime) keep their publishers' signatures and are not checked.
  See docs/windows-packaging.md.
#>
param(
    [Parameter(Mandatory)] [string] $Installer,
    [Parameter(Mandatory)] [string] $Stage,
    [string] $Signer = 'AnJ Arch-Tech LLC',
    [string] $Description = 'Designs/OS',
    [switch] $Unsigned
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security.Cryptography.Pkcs
$OidSha256 = '2.16.840.1.101.3.4.2.1'
$OidOpusInfo = '1.3.6.1.4.1.311.2.1.12'   # SPC_SP_OPUS_INFO: the signature's program name
$checked = 0
$work = Join-Path ([IO.Path]::GetTempPath()) ('dos-win-mcp-sig-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $work | Out-Null

# The PKCS #7 signature in a PE file's certificate table (data directory 4), or $null. From RST-C.
function Get-PeSignedCms([string] $path) {
    $b = [IO.File]::ReadAllBytes($path)
    $pe = [BitConverter]::ToInt32($b, 0x3C)
    if ($b[$pe] -ne 0x50 -or $b[$pe + 1] -ne 0x45) { throw "$path is not a PE file." }
    $opt = $pe + 24
    $dirs = $opt + $(if ([BitConverter]::ToUInt16($b, $opt) -eq 0x20B) { 112 } else { 96 })
    $off = [BitConverter]::ToInt32($b, $dirs + 32)
    $size = [BitConverter]::ToInt32($b, $dirs + 36)
    if ($off -le 0 -or $size -le 8) { return $null }
    $len = [BitConverter]::ToInt32($b, $off)
    $der = New-Object byte[] ($len - 8)
    [Array]::Copy($b, $off + 8, $der, 0, $len - 8)
    $cms = New-Object Security.Cryptography.Pkcs.SignedCms
    $cms.Decode($der)
    return $cms
}

function Test-Contains([byte[]] $haystack, [byte[]] $needle) {
    return ([BitConverter]::ToString($haystack)).Contains([BitConverter]::ToString($needle))
}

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
    } else {
        $problems = @()
        if ($sig.Status -ne 'Valid') { $problems += "status $($sig.Status)" }
        if ($cn -ne $Signer) { $problems += "signer '$cn', expected '$Signer'" }
        if (!$ts) { $problems += 'no timestamp' }
        $cms = Get-PeSignedCms $read
        if (!$cms) {
            $problems += 'no certificate table'
        } else {
            $si = $cms.SignerInfos[0]
            if ($si.DigestAlgorithm.Value -ne $OidSha256) { $problems += "digest $($si.DigestAlgorithm.Value), expected SHA-256" }
            $opus = @($si.SignedAttributes | Where-Object { $_.Oid.Value -eq $OidOpusInfo })
            $raw = if ($opus) { $opus[0].Values[0].RawData } else { [byte[]]@() }
            $named = (Test-Contains $raw ([Text.Encoding]::BigEndianUnicode.GetBytes($Description))) -or
                     (Test-Contains $raw ([Text.Encoding]::ASCII.GetBytes($Description)))
            if (!$named) { $problems += "description is not '$Description'" }
        }
        if ($problems) { throw "$label is not signed as required: $($problems -join '; ')." }
    }
    $script:checked++
}

$mode = if ($Unsigned) { 'unsigned' } else { "signed by CN=$Signer, SHA-256, timestamped, '$Description'" }
Write-Host "Expecting $mode"
try {
    Assert-Signature $Installer (Split-Path -Leaf $Installer)
    $e32 = @(Get-ChildItem -LiteralPath (Join-Path $Stage 'uninstaller') -Filter 'uninst-*.e32' -File -ErrorAction SilentlyContinue)
    if (!$Unsigned -and $e32.Count -ne 1) { throw "Expected one staged uninstaller, found $($e32.Count)." }
    foreach ($file in $e32) { Assert-Signature $file.FullName "staged uninstaller $($file.Name)" }
    $tray = Join-Path $Stage 'tray'
    if (!$Unsigned -and !(Test-Path -LiteralPath $tray)) { throw "No tray app in $tray." }
    if (Test-Path -LiteralPath $tray) {
        $own = @(Get-ChildItem -LiteralPath $tray -File | Where-Object { $_.Name -in @('dos-win-mcp-tray.exe', 'dos-win-mcp-tray.dll') -or $_.Name -like 'DosWinMcp*.dll' })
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
