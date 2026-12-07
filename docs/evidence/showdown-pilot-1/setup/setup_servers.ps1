$ProgressPreference = 'SilentlyContinue'
$root = "$env:LOCALAPPDATA\showdown"
$env:UV_TOOL_DIR = "$root\uvtools"; $env:UV_TOOL_BIN_DIR = "$root\bin"; $env:UV_CACHE_DIR = "$root\uvcache"
$env:UV_PYTHON_INSTALL_DIR = "$root\python"; $env:UV_PYTHON_BIN_DIR = "$root\bin"; $env:UV_NO_MODIFY_PATH = "1"
$env:npm_config_cache = "$root\npmcache"; $env:npm_config_update_notifier = "false"; $env:npm_config_fund = "false"; $env:npm_config_audit = "false"
$env:PATH = "$root\node;$root\bin;$env:PATH"
"== windows-mcp"
& "$root\uv\uv.exe" tool install --quiet windows-mcp==0.9.1 *> "$root\logs\install-windows-mcp.log"
"exit $LASTEXITCODE"; Get-Content "$root\logs\install-windows-mcp.log" -Tail 6
Get-ChildItem "$root\bin" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name
"== terminator"
New-Item -ItemType Directory -Force -Path "$root\terminator" | Out-Null
& "$root\node\npm.cmd" install --prefix "$root\terminator" terminator-mcp-agent@latest *> "$root\logs\install-terminator.log"
"exit $LASTEXITCODE"; Get-Content "$root\logs\install-terminator.log" -Tail 8
Get-ChildItem "$root\terminator\node_modules\.bin" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Name
Get-ChildItem "$root\terminator\node_modules" -Filter "terminator*" | Select-Object -ExpandProperty Name
"== size"; "{0:N0} MB" -f ((Get-ChildItem $root -Recurse -File | Measure-Object Length -Sum).Sum / 1MB)
