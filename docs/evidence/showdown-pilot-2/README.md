# Showdown: pilot-2

On December 8, 2026, dos-win-mcp was rerun on the nine benchmark tasks after one change: the images it sends are fitted to what a display at 100% scaling would show. The first run had shown that dos-win-mcp used 43% fewer tool calls than Windows-MCP but cost about 10% more, because the laptop runs at 150% scaling and every screenshot went out with 2.25 times the pixels the content needed.

Model `claude-sonnet-5-5` at effort `high`, on the Windows 11 laptop, with the same harness, prompts and checks as [the first run](../showdown-pilot-1/README.md). Three passes, each one run per task. All 27 runs passed. [Read how to run the benchmark](../../benchmark.md).

## Totals

| Run | Passed | Total time | Median | Tool calls | Images | New context tokens | Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dos-win-mcp, native pixels (pilot 1) | 9/9 | 239 s | 19 s | 80 | 52 | 176,144 | $1.00 |
| dos-win-mcp, fitted images, pass 1 | 9/9 | 227 s | 18 s | 81 | 55 | 124,611 | $0.74 |
| dos-win-mcp, fitted images, pass 2 | 9/9 | 245 s | 18 s | 88 | 54 | 128,390 | $0.78 |
| dos-win-mcp, fitted images, pass 3 | 9/9 | 206 s | 19 s | 72 | 48 | 106,793 | $0.62 |
| **dos-win-mcp, fitted images, mean of three** | **27/27** | **226 s** | | **80** | **52** | **119,931** | **$0.72** |
| Windows-MCP (pilot 1) | 9/9 | 239 s | 20 s | 141 | 49 | 159,610 | $0.91 |

"New context tokens" are the tokens written to the prompt cache, which is where tool results and their images are billed. A pass now costs $0.72 on average, 28% less than before the change and 21% less than Windows-MCP's pass. Time and tool calls did not change beyond the spread between passes.

## Every task

Each cell is time, tool calls and cost.

| Task | Native pixels (pilot 1) | Pass 1 | Pass 2 | Pass 3 | Mean cost | Windows-MCP (pilot 1) |
| --- | --- | --- | --- | --- | ---: | --- |
| `fixture_table` | 5 s, 2 calls, $0.01 | 4 s, 2 calls, $0.02 | 4 s, 2 calls, $0.01 | 4 s, 2 calls, $0.01 | $0.02 | 5 s, 2 calls, $0.02 |
| `fixture_units_dialog` | 16 s, 6 calls, $0.04 | 15 s, 6 calls, $0.04 | 16 s, 6 calls, $0.04 | 17 s, 6 calls, $0.04 | $0.04 | 13 s, 10 calls, $0.08 |
| `fixture_canvas_menu` | 16 s, 6 calls, $0.04 | 17 s, 6 calls, $0.04 | 16 s, 6 calls, $0.04 | 16 s, 6 calls, $0.04 | $0.04 | 11 s, 8 calls, $0.05 |
| `fixture_wait_counter` | 19 s, 7 calls, $0.05 | 18 s, 7 calls, $0.05 | 18 s, 7 calls, $0.04 | 19 s, 7 calls, $0.04 | $0.04 | 20 s, 12 calls, $0.05 |
| `notepad_replace` | 21 s, 9 calls, $0.08 | 22 s, 9 calls, $0.07 | 23 s, 9 calls, $0.06 | 23 s, 9 calls, $0.07 | $0.06 | 15 s, 11 calls, $0.09 |
| `notepad_save_as` | 22 s, 7 calls, $0.09 | 20 s, 7 calls, $0.07 | 20 s, 7 calls, $0.06 | 21 s, 7 calls, $0.07 | $0.07 | 24 s, 12 calls, $0.08 |
| `explorer_rename` | 26 s, 9 calls, $0.12 | 19 s, 9 calls, $0.08 | 20 s, 9 calls, $0.09 | 20 s, 9 calls, $0.08 | $0.08 | 24 s, 15 calls, $0.11 |
| `settings_about` | 8 s, 2 calls, $0.03 | 6 s, 2 calls, $0.02 | 8 s, 2 calls, $0.02 | 6 s, 2 calls, $0.02 | $0.02 | 34 s, 13 calls, $0.08 |
| `edge_portal_fix` | 106 s, 32 calls, $0.53 | 104 s, 33 calls, $0.36 | 118 s, 40 calls, $0.42 | 81 s, 24 calls, $0.27 | $0.35 | 93 s, 58 calls, $0.35 |

On the Edge task, the mean of the three passes is 101 s and $0.35, against 106 s and $0.53 before. The eight other tasks cost $0.36 to $0.38 a pass, against $0.47 before and $0.56 for Windows-MCP.

## What changed in dos-win-mcp

- `observe`, `act` and `wait` send a whole window at the size a display at 100% scaling would show it, and never with more than 1920×1080 pixels. On this laptop the Edge window went from 1482×1491 to 988×994.
- A `region` of that image comes back with every pixel of the screen, up to the same limit, for reading small text. In the 27 runs the model never asked for one.
- Each frame keeps the screen's own pixels, so change detection and the mapping of image points to screen points are unchanged.

## What this does and does not show

- Windows-MCP, Terminator and Claude Desktop were not rerun. Their code did not change, and their figures are the single runs of December 7. The comparison is three passes of dos-win-mcp against one pass of each of them.
- The spread between passes is $0.62 to $0.78 and 206 s to 245 s. Nearly all of it is the Edge task, which took 24, 33 and 40 tool calls.
- Four tasks use this project's own fixture, which dos-win-mcp was developed against.
- The other caveats of [the first run](../showdown-pilot-1/README.md#notes) still apply.

## Files in this folder

Each of `run-1`, `run-2` and `run-3` holds one pass:

- `data/results.jsonl`: one line per run with the measures, the facts read back from the machine, the checks and the agent's answer. `data/results.csv` is the same as a table.
- `data/run.json`: model, effort, system prompt, limits and task text.
- `recordings/`: an MP4 of the screen for each run, named `<task>__dos-win-mcp.mp4`.
- `data/transcripts/`: the headless Claude Code stream of each run, with every tool call and result, including the screenshots as base64.

### Left out

The recordings and transcripts of `settings_about` are not in the repository, because the Settings window shows the signed-in account's name and e-mail address. Its result lines, which hold only the device name and installed RAM, are kept. The complete output stays in the untracked `shared/showdown/pilot-2/` folder of the working copy where the benchmark ran.

Nothing in the included files was redacted. Before they were added they were searched for e-mail addresses, API keys and account or organisation identifiers, and none were found. As in the first run, what remains identifies the machine and its user folder: the laptop's device name, Windows paths under the user's profile, folder names visible in File Explorer and Save As dialogs, and the development host's home path and installed skill and agent names in each transcript's start-up record.
