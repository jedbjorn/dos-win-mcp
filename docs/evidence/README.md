# Verification on a Windows 10 test VM

On December 4, 2026, we exercised the MCP against a signed-in Windows 10 Pro 22H2 development VM, build 19045. The candidate was built with GPT-6.2 Sol development and review agents on high reasoning. The measurements below used scripted MCP clients and independently observed application state. All timings refer to this VM.

## Installed candidate

Commit `3f4dd5e` produced a wheel installed in a per-user CPython 3.12.10 environment. Every installed package file matched the source checkout. Both the Linux development host and the VM passed 19 tests and five subtests. A cold SSH stdio connection launched the interactive service. A second SSH connection read the previous run's metadata.

## Paired table read

Both implementations read the same live fixture, filtered Metric rows and returned the two expected discipline/precision records. The candidate used `execute_script`. Windows-MCP 0.9.1 used its `PowerShell` tool to run Python with its bundled UI Automation library. Each side ran one warm-up followed by three measured trials in alternating order over SSH-forwarded HTTP.

| Implementation | Verified | Calls per workflow | Client time to verified rows, ms | Median, ms | Median response text |
| --- | ---: | ---: | --- | ---: | ---: |
| dos-win-mcp | 3/3 | 1 | 837, 778, 793 | 793 | 311 bytes |
| Windows-MCP 0.9.1 | 3/3 | 1 | 1,549, 1,371, 1,549 | 1,549 | 121 bytes |

Median time from submission through checking the returned rows fell by 756 ms (48.8%) for this table on the VM. Both responses used text only. The candidate returned 190 more UTF-8 bytes at the median, including run and evidence metadata. The clients used prepared scripts, so model turns, tokens and selector-discovery time are outside the measurement. [Comparison driver](../../scripts/compare_table.py)

## Repeated fixture workflows

We ran five workflows three times at each display scale. Windows and the fixture independently reported 96 and 144 DPI at the same 1920 × 1080 resolution. The restored desktop reported its original 100% setting.

All 30 runs passed. The times below are client wall-clock medians for three workflow submissions at each scale. They include receiving and saving emitted PNGs where applicable. Independent fixture-log reads and cleanup calls ran separately. The recovery timing includes the deliberate eight-second worker deadline and reconnect. [Fixture trial driver](../../scripts/trial.py)

| Workflow and independent check | Passed at 100% | Median at 100% | Passed at 150% | Median at 150% |
| --- | ---: | ---: | ---: | ---: |
| Filter the settings table and match two known records in one script | 3/3 | 859 ms | 3/3 | 1,471 ms |
| Open and cancel an expected modal, restoring focus to the owner | 3/3 | 937 ms | 3/3 | 1,200 ms |
| Identify an unexpected owned modal and return a PNG while it remains open | 3/3 | 1,237 ms | 3/3 | 1,111 ms |
| Hit the custom canvas, reject a click after the window moves, then recapture and hit again | 3/3 | 1,416 ms | 3/3 | 1,615 ms |
| Disconnect after a visible action, recover the timed-out run, and verify one counter increment | 3/3 | 8,150 ms | 3/3 | 8,143 ms |

At each scale the driver submitted 15 workflow scripts, read the fixture log 34 times, and made six cleanup calls. Across the 15 submissions, the emitted PNGs totaled 74,940 bytes at 100% and 87,173 bytes at 150%.

After each interrupted run, a fresh connection retrieved the check the worker had emitted before its deadline, and the next script ran successfully. In a separate occlusion test, a real dialog covered the intended point. The frame click reported the changed input target, and the fixture logged only the dialog opening and closing.

## Revit 2026.4

We launched a new unsaved project and exercised Project Units three times. Each verified call used a captured ribbon frame to target the command, inspected 20 UI Automation controls in the resulting owned dialog, returned its PNG, invoked Cancel, and checked that the original project window regained focus. Server elapsed times were 1,328, 1,625 and 1,562 ms (median 1,562 ms). The corresponding client wall times were 1,504, 1,795 and 1,738 ms (median 1,738 ms). These timings start after setup, application launch and ribbon discovery.

The main ribbon exceeded an initial UI Automation scan deadline. During development, the VM also exposed a hover tooltip that appeared in an owned-dialog preflight and a background window that Windows initially declined to focus. Those observations led to fixes in the provider deadline, dialog discovery and foreground activation paths. The subsequent cross-application test verified four switches between two fixture windows. Three real Revit startup add-in error dialogs were captured before dismissal. The test project was closed afterward.

## Screen recording

The fixture opened and closed its Project Units dialog while a recording continued across script workers and an MCP reconnection. We compared the downloaded file with the guest file by SHA-256, retrieved the same bytes through SSH stdio, and decoded the clip. The 57,074-byte MP4 contains one H.264 video stream, 706 × 462 pixels, 57 frames at 10 fps. A separate two-second recording finalized automatically. [Play the 5.7-second fixture recording](fixture-dialog.mp4).

## Popups, pointer verbs, observe and act

On December 7, 2026, we extended the candidate on the same VM and reran the fixture trial from the working tree on branch `popup-input-verbs`, installed as a wheel. The fixture gained a drop-down list, a canvas context menu and two delayed tasks. The trial gained seven workflows: two scripted ones for the list and the menu, three that use only the `observe` and `act` tools, as a model would, with no script, and two that wait for the delayed tasks.

All 36 runs passed at 100% scale and all 36 at 150%. The times are client wall-clock medians of three runs, summed over the workflow's tool calls.

| Workflow and independent check | Tool calls | Median at 100% | Median at 150% |
| --- | ---: | ---: | ---: |
| Script: open the drop-down list, click an item, and match the fixture's logged selection | 1 | 1,384 ms | 1,407 ms |
| Script: right-click the canvas, read the context menu from its popup, click an item | 1 | 1,161 ms | 1,161 ms |
| `observe`/`act`: find the fixture, open the list by its number, pick an item | 4 | 3,663 ms | 3,693 ms |
| `observe`/`act`: open Project Units, follow the dialog, cancel it and return | 4 | 3,360 ms | 3,426 ms |
| `observe`/`act`: click the canvas target by pixel, right-click it, pick a menu item | 5 | 4,800 ms | 4,803 ms |
| `wait`: start a 2.5-second background task, wait for the text that marks its end | 4 | 5,635 ms | 5,525 ms |
| `act` with `until`: click a button that blocks the UI thread for 2.5 seconds, then confirm a quiet window reports no change | 4 | 7,222 ms | 7,473 ms |

The five original workflows passed again at both scales. Their medians at 100% scale ranged from 32% faster to 0.3% slower than on December 4. Across both scales, a single `observe` or `act` call that waits for nothing took 352 to 1,572 ms (median 940 ms). A prepared script remains faster for a known sequence. The tools remove the script a model would write for each look and each step.

Before the change, a click on an open menu, drop-down list or context menu was rejected by the input-target check in Notepad and in the fixture. `app.focus()` also failed when a hidden console window held the foreground, and now succeeds through a zero-pixel input event.

### Waiting

`wait`, and `act` with `until`, return when something has happened and say whether it did. In the two trial workflows above, the wait for the task's text ended 2.2 to 2.4 seconds in, after the fixture had logged the task complete. The click on the blocking button returned after 3.3 to 3.6 seconds, once the window answered messages again and had been quiet for 600 ms. A wait for a change on the idle fixture returned `timeout` with `still: unchanged` at its 1.2-second limit.

In Revit, the click on OK in the New Project dialog with `until` set to `settled` returned after 10 seconds of waiting with the loaded project window. Without it, the same click had returned the Home window while the project was still loading. A wait for the Revit window at startup returned `interrupted` after 16.6 seconds with the add-in failure dialog that had taken the foreground. Launch to the Home window, through three such dialogs, then took 30 seconds in five calls with no fixed delay.

Counting the "application starting" cursor as busy held every wait for about five seconds, because Windows shows it whenever a script worker process starts. Only the hourglass cursor counts.

### Revit 2026.4

Revit started behind three real add-in failure dialogs. One `act` call each (about one second) clicked Close and returned the next dialog, then the Home window. From there `observe` numbered 24 controls in 3.9 seconds, a click on the numbered New button returned the New Project dialog with its seven controls, and OK opened a project.

With a project open, Revit's UI Automation tree took 33 to 42 seconds to read in full (736 elements, in one cached request), so a control listing of that window is impractical. `observe` returns the 1920 × 1040 screenshot alone in 0.5 seconds with the scan skipped, or with the controls reached in four seconds. A click by pixel on the Wall drop-down arrow opened the ribbon popup, which was detected and numbered in 3.6 seconds, including disabled items. A hover over a numbered item showed Revit's tooltip, which was correctly left out of the popups. Keys and pixel clicks on that window took 0.7 to 1.0 seconds. Revit closed afterward with no project saved.

## Faster calls and several steps per act

On December 8, 2026, we checked version 0.2.0's changes on the same VM with the working tree of branch `faster-calls`, installed as a wheel. The change shortens the default quiet window of a settled wait from 600 to 400 ms. The service keeps the next script worker started and loaded, so a call no longer waits for the interpreter and its imports. A look reads a window's controls one level per UI Automation call and encodes the PNGs kept only for comparison at a faster, lower compression level. `attach` keeps one session open to the service. `act` takes a list of `steps` and returns one observation after the last. Only 100% display scale was tested. 150% was not rerun.

The smoke check passed, and the fixture trial passed all 36 runs. Its 54 `observe` and `act` calls that wait for nothing took 128 to 719 ms on the client, with a median of 534 ms and a 90th percentile of 661 ms. On December 7 such calls had taken 352 to 1,572 ms, with a median of 940 ms, across both scales.

Single calls, with pauses between them like a model's, took these times before and after the change:

| Call | Before | After |
| --- | ---: | ---: |
| `observe` with no window, listing the desktop | 281 ms | about 35 ms |
| `observe` of Notepad | about 400 ms | about 180 ms |
| `act` key press with a full look | about 560 ms | about 380 ms |
| `act` key press with `until: "settled"` | about 1,100 ms | about 600 ms |
| `observe` of an Explorer window on `System32`, a long list | about 1,700 ms | about 950 ms |

An `act` key press with `after: "none"` took about 40 ms.

Reading the controls of that Explorer window took 954 ms with one UI Automation call per element, 696 ms with one cached read per parent, and 430 ms with one cached read of the whole subtree. The per-parent read is the one used. The whole-subtree read was rejected because a slow provider can take tens of seconds for a whole tree, as Revit did on December 7, and one call cannot be stopped part-way at the scan budget. A provider that rejects a per-parent read, or takes more than 400 ms over one, is read one control at a time from then on.

A five-step `act` call opened Notepad's Replace dialog and typed into it. The key and type steps after the one that opened the dialog went to the dialog. `attach` now makes one HTTP request per call after a single handshake, where it connected anew for every call before. Revit was not retested with this change.

## Comparison with other desktop agents

On December 7, 2026, a separate benchmark gave nine tasks to dos-win-mcp, Windows-MCP 0.9.1, Terminator 0.24.28 and Claude Desktop's computer use on a Windows 11 laptop, not this VM. dos-win-mcp and Windows-MCP each passed 9/9 in 239 s, Terminator 9/9 in 715 s and Claude Desktop 7/9 in 317 s. One run per cell, so small differences are noise. [Read the report, notes, result data, recordings and transcripts](showdown-pilot-1/README.md). The folder lists what was left out for privacy.

In that run dos-win-mcp cost $1.00 against Windows-MCP's $0.91, because it sent screenshots at the laptop's 150% scaling. On December 8, after it began sending a window at the size a display at 100% scaling would show, three more passes of dos-win-mcp all passed 9/9 and averaged 226 s and $0.72. [Read the three passes](showdown-pilot-2/README.md).

Later on December 8, three passes with the changes described in [Faster calls and several steps per act](#faster-calls-and-several-steps-per-act), on the same laptop, all passed 9/9 and averaged 185 s, 57 tool calls and $0.58, against 226 s, 80 calls and $0.72 before. The model used `steps` in 36 of its 105 `act` calls. The other contenders were not rerun. [Read the three passes](showdown-pilot-3/README.md). [Run the benchmark](../benchmark.md).

## Reproduce the paired table read

To reproduce, start both servers in the same interactive session with the fixture visible. The measured baseline used Python 3.14.10 and `windows-mcp==0.9.1`, with anonymized telemetry disabled. Start it with `python -m windows_mcp serve --transport streamable-http --host 127.0.0.1 --port 8770 --no-control --stateless-http`. Forward the candidate and baseline ports over SSH, then run the comparator from the development host using the guest path of the baseline interpreter.

```sh
python scripts/compare_table.py \
  --candidate http://127.0.0.1:18765/mcp --baseline http://127.0.0.1:18770/mcp \
  --baseline-python 'C:\trial\baseline\python.exe' --candidate-revision 3f4dd5e \
  --guest-build 'Windows 10 19045, WinForms fixture, unchanged display' \
  --dpi 96 --output table-comparison.json
```
