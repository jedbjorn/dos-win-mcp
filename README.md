# dos-win-mcp

Inspect and drive a signed-in Windows development VM from an MCP client over SSH. `observe` returns a screenshot of a window with its controls numbered, `act` clicks, types into or opens the one you pick and shows what changed, and `wait` holds until a load, dialog or change has happened and says whether it did. One `execute_script` call can query Windows UI Automation, filter a table, drive a dialog, and return JSON and PNG evidence. Record an interaction as MP4 when you need to review the workflow later.

## Quick start

### Install with the installer

Download `dos-win-mcp-setup.exe` from the project's GitHub releases and run it as the Windows account that will use dos-win-mcp. It needs no administrator rights and no Python. It installs a private Python, starts the service in your desktop session and, in user mode, opens the dos-win-mcp app.

![The Agents page of the dos-win-mcp app, with Claude Desktop connected](docs/images/agents.png)

On the app's **Agents** page, **Connect** registers dos-win-mcp with Claude Desktop, Claude Code, or the ChatGPT app and Codex CLI. Then quit the agent fully and open it again. On test VMs, a quiet mode installs only the service, which starts at every sign-in. [Read how to install, upgrade from 0.2.0 and uninstall](docs/install.md).

### Connect from another machine over SSH

On the development host, configure your MCP client to launch SSH over stdio. This example uses the SSH host alias `w10c`. Use the same Windows account for SSH and the desktop session.

```json
{
  "mcpServers": {
    "windows": {
      "command": "ssh",
      "args": ["-T", "-o", "BatchMode=yes", "w10c", "dos-win-mcp attach"]
    }
  }
}
```

The installer puts `dos-win-mcp` on the user's PATH. The first connection can start the service in the signed-in desktop through a per-user scheduled task. Scripts run with that user's Windows permissions. [See setup, connection checks, and fixture commands](docs/usage.md).

### Install with pip

Installing the package with pip remains supported, for a checkout or a machine with its own Python 3.10 or later. Use the installer or pip on a machine, not both. In a PowerShell window on the signed-in guest desktop:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\dos-win-mcp.exe service autostart on
```

`service autostart on` has the service start whenever you sign in. Over SSH, name the venv's command, such as `C:\dev\dos-win-mcp\.venv\Scripts\dos-win-mcp.exe attach`, unless its `Scripts` folder is on the SSH user's PATH.

`dos-win-mcp service status`, `start`, `stop` and `restart` manage the service by hand, and print JSON with `--json`. A [control interface](docs/control.md) on the service's port reports what it is doing and can pause it, stop the current action or shut it down. The app uses it.

## First MCP calls

Call `observe` with no arguments for the open windows, then `observe` with a window `ref` for its numbered screenshot. Pass the returned `frame_id` and a control number to `act`.

```json
{"action": "click", "frame_id": "<frame_id from observe>", "mark": 14}
```

When you already know the next inputs, send them in one call as `steps` in place of `action`. One observation follows the last step.

```json
{"frame_id": "<frame_id from observe>", "steps": [
  {"action": "set_text", "mark": 4, "text": "draft"},
  {"action": "set_text", "mark": 5, "text": "final"},
  {"action": "click", "mark": 9}
]}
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

On December 8, 2026, with the changes in version 0.2.0, the tools passed the same 36 fixture runs at 100% scaling. 150% was not rerun. A single call that waits for nothing took 128 to 719 ms, with a median of 534 ms. The next script worker is now started and loaded before the call arrives, a window's controls are read one level per UI Automation call, and `attach` keeps one session open to the desktop service.

- [Watch the 5.7-second fixture dialog recording](docs/evidence/fixture-dialog.mp4)
- [Read the original MVP specification](docs/mvp-specification.md)

## Comparison with other desktop agents

On December 7 and 8, 2026, we gave nine Windows tasks to dos-win-mcp, Windows-MCP 0.9.1, Terminator 0.24.28 and Claude Desktop's built-in computer use on a Windows 11 laptop. The MCP servers were each driven by headless Claude Code with only that server's tools, Sonnet 5.5 at high effort, and the same prompt. Every result was checked from the machine's state.

| Contender | Passed | Total time | Tool calls | Cost |
| --- | ---: | ---: | ---: | ---: |
| dos-win-mcp | 27/27 | 185 s | 57 | $0.58 |
| Windows-MCP | 9/9 | 239 s | 141 | $0.91 |
| Terminator | 9/9 | 715 s | 164 | $2.20 |
| Claude Desktop | 7/9 | 317 s | 66 | ~$2.61 |

The dos-win-mcp row is the mean of three passes on December 8 with the changes of version 0.2.0. The others are one pass each on December 7 and were not rerun, so the rows are not like-for-like. dos-win-mcp passed every run, used 60% fewer tool calls than Windows-MCP and cost 36% less. Its three passes took 182, 183 and 190 s, against Windows-MCP's single pass of 239 s. On the Edge task, which hunts through settings pages, dos-win-mcp averaged 90 s and $0.31 to Windows-MCP's 93 s and $0.35. Terminator passed every task but took three times as long. Both Claude Desktop failures came from its own access limits: Edge is granted view-only and File Explorer left-click only. Its cost is worked out from token counts, since it ran on a subscription.

Earlier builds of dos-win-mcp measured higher. In the first run, on December 7, it cost $1.00, more than Windows-MCP, because it sent every screenshot at the laptop's 150% scaling. After it began sending a window at the size a display at 100% scaling would show, three passes on December 8 averaged 226 s, 80 tool calls and $0.72, and ranged from 206 to 245 s and $0.62 to $0.78. Version 0.2.0 then made each call quicker and let `act` take a list of `steps`. Across its three passes the model sent 118 steps in 36 of its 105 `act` calls, though no task prompt asked for it. As the server timed them, the median `act` with a wait and a full look went from 1,618 to 1,143 ms, and the median `observe` of a window from 448 to 198 ms. File Explorer's rename task went from 19.8 s and 9 calls to 11.0 s and 3. The Edge task went from 101 to 90 s, within the 81 to 118 s that the earlier passes spanned. The new passes cost $0.57 to $0.61. They ran on a build one line short of 0.2.0, which did not wait after a `focus` action given `until`. No call in the passes used that.

The other contenders have one run per cell, so differences of a few seconds are noise. Four tasks use this project's own fixture, which dos-win-mcp was developed against. Five tasks were rerun for all contenders after a harness fault that started the task windows elevated. Claude Desktop was told the fixture's program name, which the others did not need. Windows-MCP ran with `--no-control`.

- [Read the passes of version 0.2.0](docs/evidence/showdown-pilot-3/README.md)
- [Read the earlier passes with fitted images](docs/evidence/showdown-pilot-2/README.md)
- [Read the full results, notes and recordings of the first run](docs/evidence/showdown-pilot-1/README.md)
- [Run the benchmark](docs/benchmark.md)
