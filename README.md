# dos-win-mcp

Inspect and drive a signed-in Windows development VM from an MCP client over SSH. `observe` returns a full-resolution screenshot of a window with its controls numbered, `act` clicks, types into or opens the one you pick and shows what changed, and `wait` holds until a load, dialog or change has happened and says whether it did. One `execute_script` call can query Windows UI Automation, filter a table, drive a dialog, and return JSON and PNG evidence. Record an interaction as MP4 when you need to review the workflow later.

## Quick start

In a PowerShell window on the signed-in guest desktop, install the checkout with Python 3.12.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
```

On the development host, configure your MCP client to launch SSH over stdio. This example uses the SSH host alias `w10c` and a guest checkout at `C:\dev\dos-win-mcp`. Use the same Windows account for SSH and the desktop session.

```json
{
  "mcpServers": {
    "windows": {
      "command": "ssh",
      "args": ["-T", "-o", "BatchMode=yes", "w10c", "C:\\dev\\dos-win-mcp\\.venv\\Scripts\\dos-win-mcp.exe attach"]
    }
  }
}
```

If the command is on the SSH user’s PATH, the remote command is simply `dos-win-mcp attach`. The first connection can start the service in the signed-in desktop through a per-user scheduled task. Scripts run with that user’s Windows permissions. [See setup, connection checks, and fixture commands](docs/usage.md).

## First MCP calls

Call `observe` with no arguments for the open windows, then `observe` with a window `ref` for its numbered screenshot. Pass the returned `frame_id` and a control number to `act`.

```json
{"action": "click", "frame_id": "<frame_id from observe>", "mark": 14}
```

When a step takes time, add `"until": "settled"` to the `act` call, or call `wait` afterward. The reply reports whether the screen changed and settled within the limit.

```json
{"until": "window", "title": "Export complete", "timeout_ms": 60000}
```

For loops, bulk reads and checked workflows, read `winmcp://reference/api` for the Python API and call `execute_script`. These arguments return a window list and a native-resolution screenshot.

```json
{
  "source": "emit.data(win.windows()); emit.image(win.capture())"
}
```

The first content block contains JSON with the run ID, state, and emitted evidence metadata. Subsequent content blocks contain the PNGs. For actions, supply a UUID as `run_id` and check the resulting application state in your script. If the connection drops, look up the run at `winmcp://runs/{run_id}`. [Read the packaged Python reference](src/dos_win_mcp/reference.md).

## Recorded results

On the Windows 10 development VM, the median verified fixture table read was **793 ms** with dos-win-mcp and **1,549 ms** with Windows-MCP 0.9.1. Both returned the correct rows in all three measured reads using one tool call per read with prepared scripts.

The release also passed all 30 fixture runs at 100% and 150% display scaling. In three Revit 2026.4 runs, it inspected the Project Units dialog, canceled it, and verified focus returned to the original project window. [See timings, method, and verification results](docs/evidence/README.md).

On December 7, 2026, the `observe`, `act` and `wait` tools passed 36 of 36 fixture runs at each of 100% and 150% scaling. A single call that waits for nothing took 352 to 1,572 ms.

- [Watch the 5.7-second fixture dialog recording](docs/evidence/fixture-dialog.mp4)
- [Read the original MVP specification](docs/mvp-specification.md)

