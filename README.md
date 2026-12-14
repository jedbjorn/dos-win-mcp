# dos-win-mcp

**Let an AI agent see and drive a Windows desktop through MCP: numbered screenshots, clicks and typing that report what changed, waits that say whether something happened, and Python scripts for the rest.**

[Product site](https://dos-win-mcp.designs-os.com/) · [Nine-task benchmark and CSV data](https://designs-os.com/benchmarks/dos-win-mcp/)

**[Download the installer: `dos-win-mcp-setup.exe`](https://github.com/jedbjorn/dos-win-mcp/releases/latest/download/dos-win-mcp-setup.exe)** · **[Latest release: notes, wheel and `SHA256SUMS.txt`](https://github.com/jedbjorn/dos-win-mcp/releases/latest)**

[![Windows installer](https://github.com/jedbjorn/dos-win-mcp/actions/workflows/windows-installer.yml/badge.svg)](https://github.com/jedbjorn/dos-win-mcp/actions/workflows/windows-installer.yml)
[![Latest release](https://img.shields.io/github/v/release/jedbjorn/dos-win-mcp?sort=semver&display_name=tag&label=latest%20release&color=2ea44f&style=flat-square)](https://github.com/jedbjorn/dos-win-mcp/releases/latest)
[![Release downloads](https://img.shields.io/github/downloads/jedbjorn/dos-win-mcp/total?label=release%20downloads&style=flat-square)](https://github.com/jedbjorn/dos-win-mcp/releases)
[![License: MIT](https://img.shields.io/github/license/jedbjorn/dos-win-mcp?style=flat-square&color=blue)](LICENSE)
<br>
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2Fjedbjorn%2Fdos-win-mcp%2Fmain%2Fpyproject.toml&style=flat-square&logo=python&logoColor=white&label=python)](pyproject.toml)
[![MCP server](https://img.shields.io/badge/MCP-server-7c3aed?style=flat-square)](#first-mcp-calls)
[![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D6?style=flat-square&logo=windows&logoColor=white)](#works-with)

dos-win-mcp is an MCP server for Windows. It runs in your signed-in desktop session and gives an agent four tools. `observe` returns a window as a screenshot with its controls numbered, and the same controls as text. `act` clicks, types into or opens the control you pick, and returns what changed and the next screenshot. `wait` holds until a load, a dialog or a change has happened, and says whether it did. `execute_script` runs Python against Windows UI Automation for loops, table reads and checked workflows, and returns JSON and PNG evidence.

A Windows installer sets it up for your account without administrator rights or Python, and an app in the notification area shows what agents are doing and connects Claude Desktop, Claude Code, the ChatGPT app, Codex CLI and OpenCode Desktop. Any other MCP client can connect over stdio, over SSH from another machine, or over HTTP on the loopback address.

## Why

- **One look, one action.** `observe` numbers the controls of a window on its screenshot. `act` takes a number, sends the input and returns the next observation, including a dialog that opened.
- **Several inputs in one call.** When the agent already knows the next inputs, it sends them to `act` as `steps`, with one observation after the last.
- **Waits that report.** `wait`, or `act` with `until`, returns as soon as the screen settles, a window opens or closes, or text appears or goes away. The reply says whether that happened and how long it took.
- **Scripts when clicking is not enough.** One `execute_script` call can query UI Automation, filter a table, drive a dialog and check its own result. A run with a `run_id` can be read back after a dropped connection.
- **Fewer tool calls.** On nine Windows tasks with the same model and prompt, dos-win-mcp passed all 27 runs of three passes, with a mean of 57 tool calls and $0.58 a pass. Windows-MCP took 141 calls and $0.91 in its one pass. The rows are not like-for-like; [read the caveats](#benchmarks).
- **You can see and stop it.** The app lists the calls agents made, without what they typed, and can pause agents, stop the action in progress or stop the service.
- **Screen recordings.** A script can record the screen to MP4 while the agent works, so you can review the workflow later.

## Demo

![The Agents page of the dos-win-mcp app, with Claude Desktop connected](docs/images/agents.png)

The app's **Agents** page connects and disconnects your agents. Its **Activity** page lists the last calls agents made, and never shows text an agent typed, keys, script code or screenshots:

![The Activity page lists calls without what was typed](docs/images/activity.png)

- [Watch a 5.7-second recording of the test fixture's dialog](docs/evidence/fixture-dialog.mp4), made with `execute_script` across two MCP connections.
- Screen recordings and transcripts of the [benchmark](#benchmarks) runs show an agent doing a whole task from start to finish: see [the first run](docs/evidence/showdown-pilot-1/README.md), [the passes with fitted images](docs/evidence/showdown-pilot-2/README.md) and [the passes of version 0.2.0](docs/evidence/showdown-pilot-3/README.md). Each folder lists the runs left out for privacy.

## Benchmarks

All figures are from our own runs, with the limits stated next to them. They used builds of version 0.2.0 and earlier, before the installer and the app were added.

### Against other desktop agents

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

### Fixture timings on a Windows 10 VM

On December 4, 2026, on a Windows 10 development VM, the build from commit `3f4dd5e` had a median verified fixture table read of **793 ms**, against **1,549 ms** for Windows-MCP 0.9.1. Both returned the correct rows in all three measured reads using one tool call per read with prepared scripts, so model turns and tokens are outside this measurement.

That build also passed all 30 fixture runs at 100% and 150% display scaling. In three Revit 2026.4 runs, it inspected the Project Units dialog, canceled it, and verified focus returned to the original project window.

On December 7, 2026, the `observe`, `act` and `wait` tools passed 36 of 36 fixture runs at each of 100% and 150% scaling. A single call that waits for nothing took 352 to 1,572 ms.

On December 8, 2026, with the changes in version 0.2.0, the tools passed the same 36 fixture runs at 100% scaling. 150% was not rerun. A single call that waits for nothing took 128 to 719 ms, with a median of 534 ms. The next script worker is now started and loaded before the call arrives, a window's controls are read one level per UI Automation call, and `attach` keeps one session open to the desktop service.

[See timings, method and verification results](docs/evidence/README.md).

## How it works

```mermaid
graph LR
  AGENT["MCP client<br>(Claude, ChatGPT, Codex, ...)"] -->|stdio| RELAY["dos-win-mcp attach<br>(on this PC, or over SSH)"]
  RELAY -->|"HTTP, 127.0.0.1:8765/mcp"| SERVICE["Desktop service<br>in your signed-in session"]
  SERVICE --> WORKER["Worker process<br>UI Automation, input, screenshots"]
  APP["dos-win-mcp app"] -->|"/control/v1/, with a token"| SERVICE
```

- **The service** runs as a scheduled task of your account, `dos-win-mcp-<your SID>-8765`, inside your signed-in desktop session, because screenshots, UI Automation and input need an interactive desktop. It listens on `127.0.0.1` only, on port 8765 unless you choose another.
- **The relay**, `dos-win-mcp attach`, is the command an agent starts. It passes MCP over stdio to the service, starting the service first if nothing listens on the port. An agent on another machine runs the same command over SSH. Several agents share one service.
- **Every tool call** runs as a script in a fresh Python worker process under your account, one call at a time. The service keeps the next worker started and loaded, so a call does not wait for Python to start.
- **The app** talks to the service through a [control interface](docs/control.md) on the same port, which needs a token that only your account can read.

## Quick start

You need Windows with a signed-in, unlocked desktop. dos-win-mcp drives the windows on that desktop. A display of at least 1920 × 1080 is recommended.

### Install with the installer

1. Download [`dos-win-mcp-setup.exe`](https://github.com/jedbjorn/dos-win-mcp/releases/latest/download/dos-win-mcp-setup.exe) from the [latest release](https://github.com/jedbjorn/dos-win-mcp/releases/latest). Releases are code-signed by **AnJ Arch-Tech LLC**: right-click the file, choose **Properties > Digital Signatures** and check the signer. `SHA256SUMS.txt` in the same release lists its SHA-256 (`Get-FileHash .\dos-win-mcp-setup.exe`).
2. Run it as the Windows account that will use dos-win-mcp, and keep **User** mode. It needs no administrator rights and no Python: it brings its own Python, starts the service in your desktop session and opens the dos-win-mcp app.
3. On the app's **Agents** page, click **Connect** for Claude Desktop, Claude Code, the ChatGPT app, Codex CLI or OpenCode Desktop.
4. Quit that agent fully and open it again. OpenCode needs no restart: it loads dos-win-mcp by itself within a few seconds.

A quiet mode installs only the service, which starts at every sign-in, for test VMs and other unattended machines. [Installing](docs/install.md) covers both modes, silent installs, exit codes, upgrades and uninstalling.

The app checks GitHub once a day for a newer release and tells you when there is one; **Update** on its **Settings** page installs it. [Updates](docs/updates.md) covers what it checks and sends, and how to turn the checks off.

### Connect from another machine over SSH

On the machine that runs your agent, configure the MCP client to start SSH over stdio. Use the same Windows account for SSH as for the desktop session, and set up SSH keys so the connection needs no password.

```json
{
  "mcpServers": {
    "windows": {
      "command": "ssh",
      "args": ["-T", "-o", "BatchMode=yes", "<user>@<windows-host>", "dos-win-mcp attach"]
    }
  }
}
```

The installer puts `dos-win-mcp` on the user's PATH, so new SSH sessions find it. The first connection can start the service in the signed-in desktop. [Setup and usage](docs/usage.md) covers connection checks, SSH tunnels for HTTP clients, and the test fixture.

### Install with pip

Installing the package with pip remains supported, for a checkout or a machine with its own Python 3.10 or later. Use the installer or pip on a machine, not both. In a PowerShell window on the signed-in desktop, from a checkout of this repository:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\dos-win-mcp.exe service autostart on
```

`service autostart on` has the service start whenever you sign in. Over SSH, name the venv's command, such as `C:\dev\dos-win-mcp\.venv\Scripts\dos-win-mcp.exe attach`, unless its `Scripts` folder is on the SSH user's PATH.

`dos-win-mcp service status`, `start`, `stop` and `restart` manage the service by hand, and print JSON with `--json`. `dos-win-mcp clients` connects agents from the command line, as the app's **Agents** page does.

### First MCP calls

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

## Safety model

dos-win-mcp gives an agent your desktop and your Windows account. Read this before you install it.

- **Loopback only.** The service listens on `127.0.0.1` and nowhere else. Nothing on the network can reach it unless you forward the port.
- **`/mcp` has no authentication.** Any program on the machine can connect to it and drive your desktop as you. That includes a program run by another user signed in to the same machine, because every session shares the loopback address, and anyone who can open a tunnel to the port. A web page served from `http://localhost` or `http://127.0.0.1` on any port of the machine can call it too; pages from other sites cannot.
- **`execute_script` runs any Python the agent writes, with your Windows permissions.** It can read and write your files, call native APIs and start programs. `observe` and `act` can see and type into any window on your desktop.
- **An elevated service runs code from your profile with administrator rights.** If the service's task was registered from an elevated prompt, such as an administrator's SSH session, the service runs with administrator rights. It runs the Python in `%LOCALAPPDATA%\Programs\dos-win-mcp`, which any program you run can change. Register it from a normal prompt unless you need it to drive elevated windows.
- **Never expose the port beyond loopback.** Do not forward 8765 with a port proxy, a firewall rule or a tunnel bound to another address. To use dos-win-mcp from another machine, run `dos-win-mcp attach` over SSH, or bind an SSH tunnel to `127.0.0.1` on your side.
- **The control interface needs a token.** The app reads activity and pauses, cancels or shuts down the service through a control interface on the same port. It needs a token from a file that only your account can read, and refuses any request from a web page and any request for another host name.
- **You can pause and stop it.** In the app, **Pause agents** refuses new tool calls without sending anything to Windows. It does not stop a call already running; **Stop current action** does.
- **What it keeps.** The service keeps the last 200 calls in memory for the Activity page. Their summaries never contain text an agent typed, keys, script code, script arguments or images. Logs, settings and recordings stay in `%LOCALAPPDATA%\dos-win-mcp`. The service and the relay make no network connections of their own beyond `127.0.0.1`. The app also asks GitHub once a day whether a newer release exists, sending nothing about you or the machine, and downloads one only when you click **Update**; [Updates](docs/updates.md) lists the hosts and how to turn the check off. Screenshots and window text that the agent reads go to your agent's model provider.
- **Another program can take the port first.** If something else listens on 8765, `service start` fails with `port_in_use`, and an agent that connects before the service is up would reach that program instead.

The intended setup is a single-user development VM or a machine where you are the only user. [SECURITY.md](SECURITY.md) has the trust boundary and how to report a vulnerability.

## Works with

| | |
| --- | --- |
| **Agents, connected by the app** | Claude Desktop, Claude Code, the ChatGPT app, Codex CLI and OpenCode Desktop (version 2 or later), from the **Agents** page or `dos-win-mcp clients`. Restart the agent after connecting; OpenCode loads the change by itself. In OpenCode, choose a model that accepts images |
| **Any other MCP client** | stdio through `dos-win-mcp attach`, on the machine or over SSH; or Streamable HTTP at `http://127.0.0.1:8765/mcp` |
| **Windows** | Tested on Windows 10 22H2 (build 19045). The benchmark above ran on a Windows 11 laptop with an earlier version; the installer and the app have not been tested on Windows 11 |
| **Applications** | Desktop applications, through their UI Automation controls or by pixel. Tested with the project's fixture, Notepad, File Explorer, Windows Settings, Microsoft Edge and Revit 2026 |

Known gaps:

- **The ChatGPT app** listed dos-win-mcp among its MCP servers after **Connect**, but no ChatGPT conversation has been shown calling dos-win-mcp's tools.
- **OpenCode Desktop needs a model that accepts images.** With a text-only model selected, OpenCode replaces every screenshot in a tool result with an error line before the model sees it, so the model gets only the list of controls. That is OpenCode's behaviour, and no dos-win-mcp setting changes it.
- **OpenCode Desktop and setup.** OpenCode's background server keeps dos-win-mcp open after the OpenCode window is closed. Setup takes dos-win-mcp out of OpenCode's settings while it upgrades or uninstalls, and an upgrade puts it back. Upgrade and uninstall have been run with OpenCode Desktop 2 connected, on Windows 10: after each upgrade the settings file was byte for byte what it had been, and OpenCode started dos-win-mcp again by itself.
- **Built-in computer use.** The **Agents** page can turn the built-in computer use of Claude Desktop and the ChatGPT app off or on. Claude Desktop's switch was shown in testing but not turned off and on.
- **Slow UI Automation.** Revit's project window answers UI Automation too slowly to list in full. `observe` returns its screenshot with the controls it reached in four seconds; click the ribbon and canvas by `x` and `y`.
- **One call at a time.** A call that arrives while another is using the desktop gets `busy` and does not start.

## Documentation

| Document | What it covers |
| --- | --- |
| [docs/install.md](docs/install.md) | The installer: modes, silent installs, exit codes, upgrading and uninstalling |
| [docs/updates.md](docs/updates.md) | The app's update checks, the Update button, what they send and where the files go |
| [docs/usage.md](docs/usage.md) | Setup over SSH, the service commands, HTTP tunnels, `observe` and `act`, scripts, recordings and the fixture |
| [src/dos_win_mcp/reference.md](src/dos_win_mcp/reference.md) | The Python API that scripts use, also served as `winmcp://reference/api` |
| [docs/control.md](docs/control.md) | The control interface the app uses |
| [docs/evidence/README.md](docs/evidence/README.md) | Recorded timings and verification results |
| [docs/benchmark.md](docs/benchmark.md) | The benchmark against other desktop agents, and how to run it |
| [docs/windows-packaging.md](docs/windows-packaging.md) | Building and signing the installer, and the release workflow |
| [docs/releases/](docs/releases/) | Release notes |
| [docs/mvp-specification.md](docs/mvp-specification.md) | The original specification |
| [SECURITY.md](SECURITY.md) | The trust boundary and how to report a vulnerability |

## Status

dos-win-mcp is an early release. The tools, the service, the installer and the app work and are tested on Windows 10, and their interfaces may still change. The version is on the release badge above.

Releases are built and code-signed in GitHub Actions when a `v*` tag is pushed, by AnJ Arch-Tech LLC through Azure Artifact Signing. Each release carries the signed installer, the Python wheel and `SHA256SUMS.txt`. Builds from pull requests are unsigned.

## Contributing

Issues and pull requests are welcome. Before you open a pull request:

- Run the tests from the repository root: `python -m pip install '.[test]'`, then `python -m pytest`. They run on Linux too. If you change the app in `tray/`, also run `dotnet test tray/tests/DosWinMcp.Tray.Tests/DosWinMcp.Tray.Tests.csproj -c Release`.
- For a change to how dos-win-mcp drives Windows, run the [fixture trial](docs/usage.md#run-the-fixture) on a Windows desktop and say in the pull request what you tested, on which Windows version and display scaling.
- Keep the safety boundary as it is: the service binds to `127.0.0.1`, and the control interface needs its token. Say so in the pull request if you change either.
- Dependencies take lower bounds, and at most a cap at the next major version, never a minor-version cap.
- Do not commit screen recordings, transcripts or logs without checking them for account names, file paths and other personal details.

Report a security problem privately, as [SECURITY.md](SECURITY.md) describes, not in a public issue. [Building the installer](docs/windows-packaging.md) covers the installer and the release workflow.

## Use at your own risk

- **An agent acts as you.** With dos-win-mcp, an agent can click, type, delete, send and run code on your desktop with your Windows permissions. Use a test VM or an account you can afford to lose, and keep backups.
- **No warranty.** dos-win-mcp is provided as-is under the [MIT license](LICENSE). The authors are not responsible for how you use it or for what an agent does with it.
- **Your data.** Logs, settings and recordings are stored only on your machine. Keeping that machine and those files secure is up to you. dos-win-mcp sends nothing to us. Screenshots and window text that the agent reads go to your agent's model provider.
- **Other software's terms.** Automating an application or website may break its terms of use. You are responsible for following them.

This is a plain-language summary, not legal advice.

## More projects

dos-win-mcp is part of [Designs/OS](https://designs-os.com). Other open-source projects by the same author:

- **[FAI Browser](https://fai-browser.designs-os.com/)** — lets a coding agent work in one browser tab you approve, with permission levels, secret redaction and compact page summaries. ([source](https://github.com/jedbjorn/fai-browser))
- **[Drive-It](https://drive-it.designs-os.com/)** — connects MCP clients to Autodesk Revit, with Python scripts, dry runs and run receipts. ([source](https://github.com/jedbjorn/drive-it))
- **[ex-stat](https://github.com/jedbjorn/ex-stat)** — compares AI chat sessions side by side: time, tokens, tool calls and failures, one column per chat.
- **[Subfloor](https://subfloor.designs-os.com)** — a standing team of coding agents for your Git repository, with durable identity, memory, specs and handoffs, run through your coding harness. ([source](https://github.com/jedbjorn/subfloor))
- **[RST](https://rst-c.designs-os.com/)** — a native Revit add-in for curated ribbon profiles: admins build them, users load them with one click. ([source](https://github.com/jedbjorn/rst-c))
- **[Gantt-It](https://gantt-it.designs-os.com/)** — a Revit add-in that draws Gantt charts in your project, ready to place on sheets. ([source](https://github.com/jedbjorn/gantt-it))
- **[Splash-It](https://splash-it.designs-os.com/)** — a Revit add-in that colors view tabs by file, so open models and families are easy to tell apart. ([source](https://github.com/jedbjorn/splash-it))
- **[Pick-It](https://pick-it.designs-os.com/)** — a Revit add-in that picks any colour on screen, shows its RGB values on the ribbon button and adds it to Revit's custom colours. ([source](https://github.com/jedbjorn/pick-it))
- **[md-converter](https://md-converter.designs-os.com)** — a static web app that renders themed Markdown into styled, shareable HTML. ([source](https://github.com/jedbjorn/md-converter))
- **[Storybench](https://designs-os.com/storybench/)** — plan videos and slides together, then review each draft with your coding agent. ([source](https://github.com/jedbjorn/storybench-next))

## License

[MIT](LICENSE) · Copyright © 2026 Designs/OS
