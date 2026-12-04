# W10C verification

On December 4, 2026, we exercised the MCP against a signed-in Windows 10 Pro 22H2 development VM, build 19045. The candidate was built with GPT-6.2 Sol development and review agents on high reasoning. The measurements below used scripted MCP clients and independently observed application state. All timings refer to this VM.

## Installed candidate

Commit `3f4dd5e` produced a wheel installed in a per-user CPython 3.12.10 environment. Every installed package file matched the source checkout. Both the Linux development host and W10C passed 19 tests and five subtests. A cold SSH stdio connection launched the interactive service. A second SSH connection read the previous run's metadata.

## Paired table read

Both implementations read the same live fixture, filtered Metric rows and returned the two expected discipline/precision records. The candidate used `execute_script`. Windows-MCP 0.9.1 used its `PowerShell` tool to run Python with its bundled UI Automation library. Each side ran one warm-up followed by three measured trials in alternating order over SSH-forwarded HTTP.

| Implementation | Verified | Calls per workflow | Client time to verified rows, ms | Median, ms | Median response text |
| --- | ---: | ---: | --- | ---: | ---: |
| dos-win-mcp | 3/3 | 1 | 837, 778, 793 | 793 | 311 bytes |
| Windows-MCP 0.9.1 | 3/3 | 1 | 1,549, 1,371, 1,549 | 1,549 | 121 bytes |

Median time from submission through checking the returned rows fell by 756 ms (48.8%) for this table on W10C. Both responses used text only. The candidate returned 190 more UTF-8 bytes at the median, including run and evidence metadata. The clients used prepared scripts, so model turns, tokens and selector-discovery time are outside the measurement. [Comparison driver](../../scripts/compare_table.py)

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

The main ribbon exceeded an initial UI Automation scan deadline. During development, W10C also exposed a hover tooltip that appeared in an owned-dialog preflight and a background window that Windows initially declined to focus. Those observations led to fixes in the provider deadline, dialog discovery and foreground activation paths. The subsequent cross-application test verified four switches between two fixture windows. Three real Revit startup add-in error dialogs were captured before dismissal. The test project was closed afterward.

## Screen recording

The fixture opened and closed its Project Units dialog while a recording continued across script workers and an MCP reconnection. We compared the downloaded file with the guest file by SHA-256, retrieved the same bytes through SSH stdio, and decoded the clip. The 57,074-byte MP4 contains one H.264 video stream, 706 × 462 pixels, 57 frames at 10 fps. A separate two-second recording finalized automatically. [Play the 5.7-second fixture recording](fixture-dialog.mp4).

## Reproduce the paired table read

To reproduce, start both servers in the same interactive session with the fixture visible. The measured baseline used Python 3.14.10 and `windows-mcp==0.9.1`, with anonymized telemetry disabled. Start it with `python -m windows_mcp serve --transport streamable-http --host 127.0.0.1 --port 8770 --no-control --stateless-http`. Forward the candidate and baseline ports over SSH, then run the comparator from the development host using the guest path of the baseline interpreter.

```sh
python scripts/compare_table.py \
  --candidate http://127.0.0.1:18765/mcp --baseline http://127.0.0.1:18770/mcp \
  --baseline-python 'C:\trial\baseline\python.exe' --candidate-revision 3f4dd5e \
  --guest-build 'Windows 10 19045, WinForms fixture, unchanged display' \
  --dpi 96 --output table-comparison.json
```
