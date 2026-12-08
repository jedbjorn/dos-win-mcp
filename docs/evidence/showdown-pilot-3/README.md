# Showdown: pilot-3

On December 8, 2026, dos-win-mcp was rerun on the nine benchmark tasks after a change that makes each tool call quicker and lets `act` take a list of `steps`, sent in order with one observation after the last. [Pilot-2](../showdown-pilot-2/README.md) had measured dos-win-mcp without this change eight and a half hours earlier.

Model `claude-sonnet-5-5` at effort `high`, on the Windows 11 laptop, with the same harness, prompts and checks as [the first run](../showdown-pilot-1/README.md) and pilot-2. Three passes, each one run per task, started at 07:29, 07:34 and 07:39 UTC. All 27 runs passed. [Read how to run the benchmark](../../benchmark.md).

## Totals

| Run | Passed | Total time | Median | Tool calls | Images | New context tokens | Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dos-win-mcp before the change (pilot-2, mean of three) | 27/27 | 226 s | | 80 | 52 | 119,931 | $0.72 |
| dos-win-mcp with the change, pass 1 | 9/9 | 182 s | 14 s | 56 | 44 | 96,187 | $0.57 |
| dos-win-mcp with the change, pass 2 | 9/9 | 183 s | 13 s | 56 | 43 | 96,390 | $0.57 |
| dos-win-mcp with the change, pass 3 | 9/9 | 190 s | 14 s | 59 | 47 | 103,280 | $0.61 |
| **dos-win-mcp with the change, mean of three** | **27/27** | **185 s** | | **57** | **45** | **98,619** | **$0.58** |
| Windows-MCP (pilot-1) | 9/9 | 239 s | 20 s | 141 | 49 | 159,610 | $0.91 |

"New context tokens" are the tokens written to the prompt cache, which is where tool results and their images are billed. Against pilot-2's mean, a pass took 18% less time and 29% fewer tool calls. It sent 15% fewer images and wrote 18% fewer new context tokens, and cost $0.13 less (18.5%). The three passes lie within 182 to 190 s and $0.57 to $0.61, against 206 to 245 s and $0.62 to $0.78 in pilot-2.

## Every task

Each cell is time, tool calls and cost. A mean of calls that is not a whole number is given to one decimal.

| Task | Pilot-2 mean | Pass 1 | Pass 2 | Pass 3 | Mean | Windows-MCP (pilot-1) |
| --- | --- | --- | --- | --- | --- | --- |
| `fixture_table` | 4 s, 2 calls, $0.02 | 4 s, 2 calls, $0.01 | 4 s, 2 calls, $0.01 | 4 s, 2 calls, $0.01 | 4 s, 2 calls, $0.01 | 5 s, 2 calls, $0.02 |
| `fixture_units_dialog` | 16 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 15 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 13 s, 10 calls, $0.08 |
| `fixture_canvas_menu` | 17 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 14 s, 6 calls, $0.04 | 11 s, 8 calls, $0.05 |
| `fixture_wait_counter` | 18 s, 7 calls, $0.04 | 13 s, 5 calls, $0.03 | 13 s, 5 calls, $0.03 | 13 s, 5 calls, $0.03 | 13 s, 5 calls, $0.03 | 20 s, 12 calls, $0.05 |
| `notepad_replace` | 23 s, 9 calls, $0.06 | 16 s, 6 calls, $0.05 | 13 s, 5 calls, $0.04 | 14 s, 5 calls, $0.04 | 14 s, 5.3 calls, $0.05 | 15 s, 11 calls, $0.09 |
| `notepad_save_as` | 20 s, 7 calls, $0.07 | 16 s, 5 calls, $0.05 | 16 s, 5 calls, $0.05 | 19 s, 6 calls, $0.06 | 17 s, 5.3 calls, $0.05 | 24 s, 12 calls, $0.08 |
| `explorer_rename` | 20 s, 9 calls, $0.08 | 11 s, 3 calls, $0.04 | 12 s, 3 calls, $0.04 | 10 s, 3 calls, $0.04 | 11 s, 3 calls, $0.04 | 24 s, 15 calls, $0.11 |
| `settings_about` | 7 s, 2 calls, $0.02 | 5 s, 2 calls, $0.02 | 8 s, 2 calls, $0.02 | 8 s, 2 calls, $0.02 | 7 s, 2 calls, $0.02 | 34 s, 13 calls, $0.08 |
| `edge_portal_fix` | 101 s, 32.3 calls, $0.35 | 89 s, 21 calls, $0.30 | 88 s, 22 calls, $0.30 | 92 s, 24 calls, $0.33 | 90 s, 22.3 calls, $0.31 | 93 s, 58 calls, $0.35 |

The eight tasks other than Edge took 96 s, 35 tool calls and $0.27 a pass on average, against 125 s, 48 calls and $0.37 in pilot-2. Their pilot-2 passes were within 123 to 127 s of one another, so this change is larger than their spread. `explorer_rename` went from 9 calls to 3 in every pass, and `fixture_wait_counter` from 7 to 5. On the Edge task the mean went from 101 s to 90 s and from 32.3 calls to 22.3. Its time varied between 81 and 118 s across the pilot-2 passes, so its smaller change in time is within that spread.

## Where the time went

The transcripts give the time with a tool call outstanding and the time between calls, when the model was working. Each figure is the mean of three passes. The span of each transcript is split into these two parts. Session start-up before the first record is in neither part, which is why they add up to less than the total time.

| Per pass | Pilot-2 | Pilot-3 |
| --- | ---: | ---: |
| Time in tool calls | 99 s | 76 s |
| Time between calls | 114 s | 95 s |
| Model turns | 76 | 65 |
| Tool time per call | 1.23 s | 1.34 s |
| Time between calls per turn | 1.50 s | 1.46 s |

A model turn is one assistant message. About 23 s of the 41 s saved per pass came from tool time, and about 19 s from time between calls, because the model took fewer turns. The time per turn hardly moved, and each call took slightly longer, because many calls now carry several steps.

The service reports how long each call took. Medians over all three passes:

| Call | Pilot-2 | Pilot-3 |
| --- | ---: | ---: |
| `act` with one action, `until` and the full image | 1,618 ms (115 calls) | 1,143 ms (64 calls) |
| `observe` of a window | 448 ms (29 calls) | 198 ms (30 calls) |
| `observe` of the desktop | 151 ms (27 calls) | 45 ms (27 calls) |
| `act` with 2 steps and `until` | | 1,947 ms (11 calls) |
| `act` with 3 steps and `until` | | 2,142 ms (11 calls) |

## How often the model used steps

36 of the 105 `act` calls carried `steps`, 118 steps in all. Nothing in the task prompts or the system prompt mentions `steps`. The model chose them from the tool description, which says to use them when the next inputs are already known.

| Task | `act` calls | With steps | Steps in them |
| --- | ---: | ---: | ---: |
| `explorer_rename` | 3 | 3 | 24 |
| `notepad_save_as` | 7 | 6 | 20 |
| `notepad_replace` | 10 | 5 | 13 |
| `fixture_wait_counter` | 6 | 3 | 9 |
| `edge_portal_fix` | 58 | 19 | 52 |
| `fixture_units_dialog` | 12 | 0 | 0 |
| `fixture_canvas_menu` | 9 | 0 | 0 |

`fixture_table` and `settings_about` used no `act` calls.

## What changed in dos-win-mcp

- `act` takes `steps` in place of `action`: a list of actions on the marks or points of one frame, sent in order, with one observation after the last. A `key` or `type` step without a target follows the application into a dialog that an earlier step opened. A step that cannot be sent, or whose own `until` is not met, stops the rest.
- The relay keeps one session to the desktop service open, instead of connecting for each call.
- The service starts the next script worker ahead of time and loads its modules and UI Automation before a call arrives.
- An observation reads the controls' children and properties in batched UI Automation calls.
- Change detection compares the frame still held in memory. Images kept only for comparison are compressed less, so they are encoded sooner.
- `settled` counts the screen as quiet after 400 ms without change, down from 600 ms.

## What this does and does not show

- The three passes ran on a build one line behind the final tree. In that build, a `focus` action with `until` did not wait. The line was restored afterwards, and there is no other difference. None of the 27 runs used a `focus` action.
- Windows-MCP, Terminator and Claude Desktop were not rerun. Their figures remain the single runs of pilot-1 on December 7. The comparison with them is three passes of dos-win-mcp against one pass of each.
- Pilot-2 and pilot-3 ran on the same machine, with the same tasks and model, eight and a half hours apart. The desktop listing in the transcripts shows the same windows open and minimized in both.
- The Edge task's time varied between 81 and 118 s across the pilot-2 passes. Its change from 101 s to 90 s is within that spread.
- Four tasks use this project's own fixture, which dos-win-mcp was developed against.
- The other caveats of [the first run](../showdown-pilot-1/README.md#notes) still apply.

## Files in this folder

Each of `run-1`, `run-2` and `run-3` holds one pass:

- `data/results.jsonl`: one line per run with the measures, the facts read back from the machine, the checks and the agent's answer. `data/results.csv` is the same as a table.
- `data/run.json`: model, effort, system prompt, limits and task text.
- `recordings/`: an MP4 of the screen for each run, named `<task>__dos-win-mcp.mp4`.
- `data/transcripts/`: the headless Claude Code stream of each run, with every tool call and result, including the screenshots as base64.

### Left out

The recordings and transcripts of `settings_about` are not in the repository, because the Settings window shows the signed-in account's name and e-mail address. Its result lines, which hold only the device name, installed RAM and window titles, are kept. The agents' stderr logs, which are empty, are also left out. The complete output stays in the untracked `shared/showdown/pilot-3/` folder of the working copy where the benchmark ran.

Nothing in the included files was redacted. Before they were added, frames of all 24 recordings were looked at and every distinct frame was read with OCR. The transcripts and the screenshots inside them were searched for e-mail addresses, names and account or profile details. None were found, and no other file was left out. What remains identifies the machine and its user folder, as in pilot-2:

- the laptop's device name and Windows paths under the user's profile;
- folder names visible in File Explorer and Save As dialogs;
- the titles of windows left minimized on the desktop: `Claude`, an unsaved Notepad++ tab `*new 2` and a terminal running `cmd.exe`. Pilot-2's transcripts list the same three windows;
- Edge's local profile name, `Profile 1`;
- the development host's home path and installed skill and agent names in each transcript's start-up record.

In the last seconds of the run-3 Edge recording, empty PowerShell windows open over Edge. They show only their title bar, with the path of `powershell.exe`.
