$ProgressPreference = 'SilentlyContinue'
$root = "$env:LOCALAPPDATA\showdown"
New-Item -ItemType Directory -Force -Path $root, "$root\dl", "$root\uv", "$root\logs", "$root\work" | Out-Null
if (-not (Test-Path "$root\uv\uv.exe")) {
  Invoke-WebRequest -UseBasicParsing "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile "$root\dl\uv.zip"
  Expand-Archive -Force "$root\dl\uv.zip" "$root\uv"
}
if (-not (Test-Path "$root\node\node.exe")) {
  Invoke-WebRequest -UseBasicParsing "https://nodejs.org/dist/v26.14.0/node-v26.14.0-win-x64.zip" -OutFile "$root\dl\node.zip"
  Expand-Archive -Force "$root\dl\node.zip" "$root\dl\node"
  Move-Item "$root\dl\node\node-v26.14.0-win-x64" "$root\node"
}
Remove-Item -Recurse -Force "$root\dl"
& "$root\uv\uv.exe" --version
& "$root\node\node.exe" --version
Get-ChildItem $root | Select-Object -ExpandProperty Name
