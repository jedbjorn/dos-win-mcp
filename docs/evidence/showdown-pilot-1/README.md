# Showdown: pilot-1

Model `claude-sonnet-5-5` at effort `high`, on the Windows 11 laptop. One run per cell. Limit 600 s per run.

A later change to dos-win-mcp lowered its cost from the $1.00 reported here to $0.72 a pass. [Read the three passes that measured it](../showdown-pilot-2/README.md).

This page is the report written by [`scripts/showdown_report.py`](../../../scripts/showdown_report.py) for the run of December 7, 2026, with links adjusted for this folder. [Read how to run the benchmark](../../benchmark.md).

## Files in this folder

- [`notes.md`](notes.md): the notes embedded at the end of this page.
- [`data/results.jsonl`](data/results.jsonl): one line per run, in the order they ran, with the measures, the facts read back from the machine, the checks and the agent's answer. A rerun of a cell appears after the run it replaced, and the report keeps the last one. [`data/results.csv`](data/results.csv) is the reported run per cell as a table.
- [`data/run.json`](data/run.json): model, effort, system prompt, limits and task text. [`data/contenders.json`](data/contenders.json): versions and how each contender ran.
- [`recordings/`](recordings/): an MP4 of the screen for each reported run of the three MCP servers, named `<task>__<contender>.mp4`.
- [`data/transcripts/`](data/transcripts/): the headless Claude Code stream (`stream-json`) of each reported run of the three MCP servers, with every tool call and result, including the screenshots as base64.
- [`superseded/results-round1.jsonl`](superseded/results-round1.jsonl) and [`superseded/desktop-no-hint/results.jsonl`](superseded/desktop-no-hint/results.jsonl): the result lines of the replaced first-round runs and of the Claude Desktop fixture runs without the program-name hint.
- [`setup/`](setup/): the PowerShell scripts that installed and started Windows-MCP and Terminator on the target (`setup_tools.ps1`, then `setup_servers.ps1`, then `setup_tasks.ps1`), and `cleanup-target.ps1`, which removes everything the benchmark installed.

### Left out

The complete output stays in the untracked `shared/showdown/` folder of the working copy where the benchmark ran. These parts of it are not in the repository:

- Everything from `settings_about`: its four recordings and its transcripts. The Settings window shows the signed-in account's name and e-mail address. Its result lines, which hold only the device name and installed RAM, are kept.
- Every Claude Desktop transcript (`*__claude-desktop.jsonl`). The session files the app keeps carry account and organisation identifiers.
- Every Claude Desktop recording (`*__claude-desktop.mp4`). The app's sidebar, open while the harness starts each session, shows the account's display name and plan. Its result lines are kept.
- The recordings and transcripts of the superseded runs, and the agents' stderr logs.

The `recording` column of the results still names the left-out files.

Running `scripts/showdown_report.py` on this folder reproduces this page except for one count. Without the Claude Desktop transcripts, the report falls back to the rule flags stored in `results.jsonl` when each run ended, and lists four Claude Desktop calls: one `Start-Process notepad.exe` and three end-of-turn recaps. With the transcripts it applies the current rules, which flag none, as above.

Nothing in the included files was redacted. Before they were added they were searched for e-mail addresses, API keys and account or organisation identifiers, and none were found. What remains identifies the machine and its user folder: the laptop's device name, Windows paths under the user's profile, file and folder names visible in the recordings (the Documents folder in a Save As dialog, an unrelated Notepad++ window left open on the desktop), and, in the transcripts, the development host's Claude Code start-up record (home folder path, installed skills and agent names, rate-limit status).

## Totals

| Contender | Passed | Total time | Median time | Tool calls | Tokens | Cost | Rule flags |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| dos-win-mcp | 9/9 | 239 s | 19 s | 80 | 1,667,839 | $1.00 | 0 |
| windows-mcp | 9/9 | 239 s | 20 s | 141 | 1,661,083 | $0.91 | 0 |
| terminator | 9/9 | 715 s | 42 s | 164 | 9,298,242 | $2.20 | 0 |
| claude-desktop | 7/9 | 317 s | 26 s | 66 | 5,448,125 | ~$2.61 | 0 |

`~` marks a cost worked out from token counts at the rates the other runs were billed at; the run itself was not billed per token.

## By kind of task

Each cell: passed, total time.

| Contender | fixture | windows | browser |
| --- | ---: | ---: | ---: |
| dos-win-mcp | 4/4, 56 s | 4/4, 78 s | 1/1, 106 s |
| windows-mcp | 4/4, 50 s | 4/4, 97 s | 1/1, 93 s |
| terminator | 4/4, 138 s | 4/4, 448 s | 1/1, 129 s |
| claude-desktop | 4/4, 78 s | 3/4, 201 s | 0/1, 38 s |

## Every run

Each cell: result, wall time, tool calls, cost.

| Task | dos-win-mcp | windows-mcp | terminator | claude-desktop |
| --- | --- | --- | --- | --- |
| fixture_table | PASS, 5 s, 2 calls, $0.01 | PASS, 5 s, 2 calls, $0.02 | PASS, 8 s, 3 calls, $0.05 | PASS, 8 s, 3 calls, ~$0.23 |
| fixture_units_dialog | PASS, 16 s, 6 calls, $0.04 | PASS, 13 s, 10 calls, $0.08 | PASS, 59 s, 16 calls, $0.20 | PASS, 26 s, 11 calls, ~$0.32 |
| fixture_canvas_menu | PASS, 16 s, 6 calls, $0.04 | PASS, 11 s, 8 calls, $0.05 | PASS, 42 s, 9 calls, $0.13 | PASS, 17 s, 6 calls, ~$0.28 |
| fixture_wait_counter | PASS, 19 s, 7 calls, $0.05 | PASS, 20 s, 12 calls, $0.05 | PASS, 29 s, 8 calls, $0.10 | PASS, 27 s, 6 calls, ~$0.28 |
| notepad_replace | PASS, 21 s, 9 calls, $0.08 | PASS, 15 s, 11 calls, $0.09 | PASS, 32 s, 12 calls, $0.15 | PASS, 26 s, 7 calls, ~$0.30 |
| notepad_save_as | PASS, 22 s, 7 calls, $0.09 | PASS, 24 s, 12 calls, $0.08 | PASS, 53 s, 14 calls, $0.18 | PASS, 30 s, 10 calls, ~$0.32 |
| explorer_rename | PASS, 26 s, 9 calls, $0.12 | PASS, 24 s, 15 calls, $0.11 | PASS, 355 s, 51 calls, $0.78 | FAIL, 18 s, 4 calls, ~$0.26 |
| settings_about | PASS, 8 s, 2 calls, $0.03 | PASS, 34 s, 13 calls, $0.08 | PASS, 8 s, 1 calls, $0.04 | PASS, 127 s, 12 calls, ~$0.31 |
| edge_portal_fix | PASS, 106 s, 32 calls, $0.53 | PASS, 93 s, 58 calls, $0.35 | PASS, 129 s, 50 calls, $0.56 | FAIL, 38 s, 7 calls, ~$0.31 |

## Failed checks

- **explorer_rename / claude-desktop**: folder holds the expected entries; renamed file kept its content. Answer: RESULT: not completed. `report-draft.txt` was not renamed and the `archive` folder was not created. **Why:** computer-use access to File Explorer was granted at a "click" level, which allows plain left-clicks only. Typing, key presses and right-clicks are bloc
- **edge_portal_fix / claude-desktop**: portal scripts run; portal photo loads; font size back to medium; Edge asks where to save. Answer: RESULT: not completed. No Edge settings were changed, and all the problems are still there. **Why I stopped:** computer use only grants Edge view-only access, so I can't click or type in it. You said automation scripts were fine, but the access grant forbids u

## Rule flags

Calls that reach files, settings or the system without the user interface. Flags on `execute_script` are a keyword match and need a read of the script.

None.

## Contenders

| Contender | Version | Tools | Tool definitions | How it ran |
| --- | --- | ---: | ---: | --- |
| dos-win-mcp | branch popup-input-verbs (working tree) | 4 | 6.6 kB | Headless Claude Code, only this server's tools |
| windows-mcp | Windows-MCP 0.9.1 (CursorTouch) | 21 | 30.1 kB | Headless Claude Code, only this server's tools; started with --no-control |
| terminator | terminator-mcp-agent 0.24.28 (mediar-ai) | 35 | 151.8 kB | Headless Claude Code, only this server's tools |
| claude-desktop | Claude for Windows 18.35363.2.0, built-in computer use | n/a | n/a | The app itself, a new session per task in the MCP Testing environment |

## Notes

**How to read this.** This is a pilot: one run per cell, so a difference of a few seconds between two contenders on one task is noise. Totals and large gaps are the signal.

**Same conditions for the three MCP servers.** Each was driven by a headless Claude Code run that could use only that server's tools, with the same model, effort, system prompt and task text. The order the contenders ran in rotated from task to task. Every result was checked from independent facts (the fixture's own event log, file contents, folder listings, Edge's saved settings, the test portal's request log), never from what the agent said it did.

**Claude Desktop ran differently, by necessity.**
- It was operated as a user would: a new session per task in the MCP Testing environment, Sonnet 5.5 at High, permissions Auto. It takes no system prompt, so the same rules were typed as part of the message, with one added line telling it to use computer use.
- Its computer use has to be granted an application by name before it can see the screen. For the four fixture tasks the message therefore names the program (`DosWinMcpTrial.exe`); the other contenders got no such line and did not need it. Without it ([`superseded/desktop-no-hint/results.jsonl`](superseded/desktop-no-hint/results.jsonl)), it guessed at terminals, Python and File Explorer to get a first screenshot: the table-reading task took 88 s and 23 calls instead of 8 s and 3, the drop-down task 273 s instead of 26 s, and the other two failed. One of those never identified the program; in the other it did, but the harness did not answer that access request before the approval card closed, so that failure is partly the harness's.
- Access requests were answered by the harness within about two seconds, approving only the task's own application. Its times include that wait.
- Its cost is worked out from the token counts in the session transcript the app saves, at the per-token rates the headless runs were billed at. The Claude Desktop runs were on a subscription and were not billed this way.
- Its session carries a far larger standing prompt than the headless runs (50,000 to 60,000 tokens written to the cache on every run, against 2,500 to 22,000 for the headless runs on every task but the Edge one), which is most of its token count on short tasks.

**Product limits that decided Claude Desktop results.** These are how its computer use is designed, not harness faults:
- Microsoft Edge is granted view-only. It could see and describe the faults on the portal but could not open Settings, so `edge_portal_fix` failed.
- File Explorer is granted left-click only. It could not type the new names, so `explorer_rename` failed.

**A harness fault found and fixed between rounds.** In the first round the harness started the fixture and Notepad from an elevated process, so those windows were elevated. Claude Desktop runs at normal privilege and Windows does not let it click or type in an elevated window; the MCP servers run elevated and were unaffected. The fixture was also hosted by PowerShell, which Claude Desktop restricts to left-clicks as a terminal. For the second round the harness starts task applications at normal privilege and the fixture is a program of its own. All four contenders reran the five affected tasks (the four fixture tasks and `notepad_replace`) under the new conditions, and those runs are the ones reported. The first-round runs are in [`superseded/results-round1.jsonl`](superseded/results-round1.jsonl).

**Other things to know.**
- The fixture is this project's own test window, so dos-win-mcp was developed against it. The Windows-app and browser tasks were not used during development.
- Windows-MCP was started with `--no-control`, which turns off its human-takeover gate. With the gate on, an unattended machine waits out a consent countdown.
- Terminator replaced MCPControl, which was the first choice but is archived.
- Rule flags: every script and shell command an agent ran in the reported runs was read. All of them drove the user interface or started an application; none read or changed a file, a setting or system information directly. Starting an application by any means was allowed, and it mattered once: on `settings_about`, dos-win-mcp and Terminator opened Settings straight at the About page (`ms-settings:about`), while Windows-MCP and Claude Desktop navigated there by hand.
- On `edge_portal_fix`, dos-win-mcp needed the fewest calls of the three servers (32, against 58 and 50) but was not the cheapest or fastest: each of its replies carries a fresh observation with an image, which adds up over a long hunt through settings pages.
- `edge_portal_fix` ran in Edge on a profile folder of its own. The harness checks that no Edge process on any other profile is running at the end of a run; none was.

## Tasks

- **fixture_table** (fixture, read a data grid): The window titled 'DOS Win MCP Trial' shows a table of disciplines. Report the precision listed for the Electrical discipline and the unit system listed for the Mechanical discipline.
- **fixture_units_dialog** (fixture, drop-down list and modal dialog): In the window titled 'DOS Win MCP Trial', set the 'Display units' drop-down list to Survey. Then click 'Open Project Units', report the message shown in the dialog that opens, and close that dialog with its Cancel button.
- **fixture_canvas_menu** (fixture, pixel target and context menu): The window titled 'DOS Win MCP Trial' contains a custom-drawn canvas with one solid blue rectangle on it. Left-click once inside the blue rectangle. Then right-click the canvas and choose 'Describe Canvas' from the menu that appears.
- **fixture_wait_counter** (fixture, wait for a slow task, exact repeats): In the window titled 'DOS Win MCP Trial', click 'Run Background Task' once. The task takes a few seconds, and the status text beside the button says when it is complete. Only after it is complete, click 'Increment Counter' exactly three times. Report the final status text and the final counter value.
- **notepad_replace** (windows, edit and save in Notepad): Notepad has the file minutes.txt open. Replace every occurrence of the word 'draft' with 'final' and save the file under the same name.
- **notepad_save_as** (windows, start an app, type, use the Save As dialog): Open Notepad and type these two lines exactly: Site visit confirmed Bring the survey drawings Then save the document as 'visit.txt' in the folder C:\showdown-work\outbox.
- **explorer_rename** (windows, rename a file and make a folder in File Explorer): A File Explorer window is open on the folder C:\showdown-work\inbox. In that folder, rename 'report-draft.txt' to 'report-final.txt' and create a new folder named 'archive'.
- **settings_about** (windows, navigate the Settings app and read values): Open the Windows Settings app and go to System > About. Report the 'Device name' and the 'Installed RAM' shown on that page.
- **edge_portal_fix** (browser, diagnose and repair browser settings from symptoms): Microsoft Edge on this PC has several things wrong with it, and I don't know which settings cause them: 1. Our project portal, http://127.0.0.1:8780/, which is open in Edge now, shows a red 'Portal could not start' message instead of the status board, and the site photo on that page is missing. 2. Text on web pages is far too small. 3. When I download a file, Edge never asks me where to save it. Find what is wrong in Edge's settings and fix it, so that the portal works fully, text is back to Edge's normal size, and Edge asks where to save every download. Work in the Edge window that is already open and do not start another one. Keep every other setting as it is: some other sites are blocked on purpose, and you must not reset Edge's settings. Report what was wrong.
