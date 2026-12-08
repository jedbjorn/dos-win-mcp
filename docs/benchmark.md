# Benchmark against other desktop agents

`scripts/showdown.py` gives the same Windows tasks to several desktop-control contenders and checks each result from the machine's own state, never from what the agent says it did. It compares dos-win-mcp with [Windows-MCP](https://github.com/CursorTouch/Windows-MCP), [Terminator](https://github.com/mediar-ai/terminator) and, optionally, Claude Desktop's built-in computer use. [Read the results of the first run](evidence/showdown-pilot-1/README.md), of [three passes of dos-win-mcp with fitted images](evidence/showdown-pilot-2/README.md) and of [three passes of version 0.2.0](evidence/showdown-pilot-3/README.md).

## How a run works

Each MCP contender is driven by a headless Claude Code run (`claude -p`) that can use only that server's tools, with the same model, effort, system prompt and task text. The order the contenders run in rotates from task to task. Claude Desktop is operated through its own window instead: the harness opens a new session, types the task with the same rules, approves access requests for the task's own application only, and reads the session transcript the app saves.

The harness uses dos-win-mcp's `execute_script` on the target as plain infrastructure, whichever contender is under test. Before each run it closes the task applications, resets the work folder `C:\showdown-work` and opens the task's starting windows. It records the screen during the run, then reads back the facts each check needs: the fixture's event log, file contents, folder listings, Edge's saved settings and the test portal's request log.

There are nine tasks: four on this project's fixture window, four in Windows applications (Notepad, File Explorer, Settings) and one in Microsoft Edge, where the agent has to find and repair three seeded faults in a test profile. The browser task uses the small web server and page in `scripts/showdown-portal/`. Edge runs on a profile folder of its own, so the user's profile is never opened.

## Prepare the target

The target is a signed-in Windows machine reachable over SSH from the development host.

1. Install dos-win-mcp as in the [quick start](../README.md#quick-start) and start it in the desktop session on port 8765. Install it with its Windows dependencies, which include `imageio-ffmpeg` for the screen recorder. The harness runs its scripts through this service. In the first run all three servers ran elevated, and the harness starts task applications at normal privilege through Explorer, so that Claude Desktop, which runs at normal privilege, can operate them.
2. Copy `scripts/fixture.ps1` to `%LOCALAPPDATA%\dos-win-mcp\trial\fixture.ps1`. The harness compiles the fixture from it into `DosWinMcpTrial.exe` with the .NET Framework compiler on first use.
3. Install and start the other servers in the desktop session: Windows-MCP on port 8771 and Terminator on port 8772, both on `127.0.0.1` with Streamable HTTP. The scripts used for the first run are in [`evidence/showdown-pilot-1/setup/`](evidence/showdown-pilot-1/setup/): `setup_tools.ps1` fetches portable uv and Node.js, `setup_servers.ps1` installs `windows-mcp==0.9.1` and `terminator-mcp-agent`, and `setup_tasks.ps1` starts both as interactive scheduled tasks at the highest run level. Windows-MCP is started with `--no-control`, which turns off its human-takeover gate; with the gate on, an unattended machine waits out a consent countdown. `cleanup-target.ps1` removes everything the benchmark installed.
4. For Claude Desktop, sign in to the app on the target and create an environment named `MCP Testing`. Computer use must be enabled.

## Run it

On the development host, use the checkout's Python environment, with `claude`, `ssh`, `scp`, `tar` and `ffmpeg` on the `PATH`. Forward the three guest ports to the local ports the harness expects, and keep the tunnel open.

```sh
ssh -NT -L 127.0.0.1:28765:127.0.0.1:8765 -L 127.0.0.1:28771:127.0.0.1:8771 -L 127.0.0.1:28772:127.0.0.1:8772 <host>
```

Put the test portal and the faulty Edge profile on the target once. The command checks that the seeded faults took hold, then exits.

```sh
python scripts/showdown.py --ssh <host> --output shared/showdown/pilot-1 --provision-browser
```

`cleanup-target.ps1` deletes `%LOCALAPPDATA%\showdown` with the portal, the Edge test profile and the compiled fixture in it. After a cleanup, run the command above again before the next pass. The harness creates its recording and log folders in that folder itself and compiles the fixture again on first use. Windows-MCP and Terminator are removed too, so reinstall them with the setup scripts before running them again. With `-IncludeDosWinMcp` the cleanup also removes dos-win-mcp and the copied `fixture.ps1`, so repeat steps 1 and 2.

Run the three MCP servers, then Claude Desktop, which runs only when named.

```sh
python scripts/showdown.py --ssh <host> --output shared/showdown/pilot-1
python scripts/showdown.py --ssh <host> --output shared/showdown/pilot-1 --contenders claude-desktop \
  --desktop-sessions '.claude\projects\C--Users-<user>-Documents-MCP-Testing'
```

To repeat a pass, give each one its own `--output` folder, since a rerun of a cell replaces the earlier result in the report. `--ssh` is the target's SSH alias, used to fetch recordings and to copy the portal. `--tasks` and `--contenders` run a subset, and a rerun of a cell is appended and replaces the earlier result in the report. `--model` (default `sonnet`), `--effort` (default `high`), `--limit` (seconds per run, default 600) and `--budget` (USD per headless run, default 5) set the conditions.

Each run appends a line to `data/results.jsonl` and saves `recordings/<task>__<contender>.mp4` and `data/transcripts/<task>__<contender>.jsonl`. Write the report, which also lists flagged tool calls that may have reached files, settings or the system without the user interface:

```sh
python scripts/showdown_report.py shared/showdown/pilot-1
```

It writes `summary.md` and `data/results.csv` in the same folder and appends `notes.md` if that file exists. `shared/` is ignored by Git. Recordings and transcripts can show account details, so review them before copying any into the repository.

## Passes of dos-win-mcp alone

Pilot-2 and pilot-3 measured changes to dos-win-mcp, so they ran it alone, three passes each, in folders of their own and with the default conditions. For pilot-3, a wheel built from the working tree was installed in the target's dos-win-mcp environment and the service was restarted. Its passes ran like this:

```sh
for n in 1 2 3; do
  python scripts/showdown.py --ssh <host> --output shared/showdown/pilot-3/run-$n --contenders dos-win-mcp
done
```

That build was one line short of version 0.2.0: a `focus` action given `until` did not wait. No call in the three passes used one.

## Specific to the machine it ran on

The runner still carries constants from the laptop it was first run on. Change them before running elsewhere:

- `settings_about` passes only if the answer contains the target's device name, which the harness reads from the target, and an installed RAM of 15 or 16 GB.
- `--desktop-sessions`, needed for Claude Desktop, is the folder under the user's profile where Claude Desktop saves the `MCP Testing` session transcripts. It names the Windows user and that environment's working folder.
- Window geometry assumes a 2560 × 1600 display at 150% scaling: the Claude Desktop window size and its `claude_left` position, and the Edge window placement and work area seeded into the test profile.
- The Claude Desktop driver finds its controls by their English names, such as `New session in MCP Testing` and `Hide sidebar`, in Claude for Windows 18.35363.2.0.
