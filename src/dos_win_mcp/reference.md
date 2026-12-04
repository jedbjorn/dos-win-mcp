# Windows development desktop

Call `execute_script(source, args={}, timeout_ms=15000, run_id=None)`. The source runs once in a fresh Python process on the signed-in desktop under the service user's Windows token. Import installed packages, call Win32, read/write guest files and launch processes as usual. Globals are `args` (JSON object), `win` and `emit`. Use `emit.data(json_value)` and `emit.image(frame)` to return evidence.

```python
windows = win.windows()
emit.data(windows)
emit.image(win.capture(resize=(640, 360)))
```

The first MCP text block is JSON with `run_id`, `state`, `elapsed_ms`, `data[]`, `images[]`, `checks[]`, `last_action`, and `unverified_effect`. Each image also follows as an MCP PNG block, in emission order. On script failure, inspect `error` and any partial evidence. A native action may already have taken effect when a worker times out. Child applications launched by scripts can outlive their worker.

Choose a UUID before submitting an action you may need to recover. Read `winmcp://runs/{run_id}` from a new connection to see its current or terminal state. Resubmitting the same UUID and payload returns the existing result. A busy request did not start a worker and needs a new UUID to try again. References and evidence live until the interactive service exits. Use `emit.image(win.frame(frame_id))` to retrieve pixels from a prior run. `emit.verified(observed)` records the postcondition your script actually checked and clears the last unverified helper effect. Effects from your own native calls are outside helper tracking.

## Find a target

| Call | Result |
| --- | --- |
| `win.processes(name=None)` | List of process records with PID, parent PID and executable name. |
| `win.windows(title=None, pid=None, include_hidden=False, include_owned=True)` | List of observed windows with title, HWND, PID, class, owner, visibility and session reference. A null reference means Windows denied lifetime tagging. |
| `win.bind(ref)`, `win.bind(title=..., pid=...)` | A Window with `.ref`, `.hwnd`, `.pid`, `.title`, and `.bounds()`. A selector must identify one window. Ambiguity errors contain candidates. |
| `win.focused_window()`, `app.owned_dialogs()` | Foreground window record or None, and a list of visible owned window records respectively. |

## Read and act

`app.query(*, name=None, role=None, automation_id=None, state=None, ancestor=None, fields=..., depth=12, offset=0, limit=100, scan_limit=2000, timeout_ms=2500)` returns a list of dictionaries. Select only the fields you need. Available fields include ref, name, role, automation_id, class_name, value, bounds, patterns, hwnd, pid, depth, ancestry, state and individual state fields. Pass a state dictionary such as `{"enabled": True}`. An ancestor can be a name or a selector dictionary. Strings match case-insensitively. A Python predicate can test an individual property. Bounds are physical screen pixels in left, top, right, bottom order.

```python
app = win.bind(args["window_ref"])
page = app.query(role="Button", fields=["ref", "name", "bounds"], limit=30)
emit.data(page.page())
emit.image(app.capture(marks=page))
```

`page.page()` includes rows, visited count, offset, next_offset, truncated and incomplete_reason. Request the next page with its offset. If the provider deadline or scan limit cut a scan short, narrow the selector or adjust the limit before treating a missing match as conclusive.

`app.find(**selectors)` returns one Element. `app.element(element_ref)` rebinds an observed element. Use `element.read(field)`, or read `.name`, `.role` and `.value`. Pattern actions are `.invoke()`, `.select()`, `.toggle()` and `.set_value(value)`. Elements and windows support `.focus()`. Actions accept a timeout where UI Automation needs a provider response.

Focus a window before foreground input. `app.type_text(text)` sends literal Unicode. `app.shortcut("Ctrl+Shift+S")` sends a key chord. `app.click(x,y)`, `app.drag(x,y,to_x,to_y)` and `app.scroll(x,y,delta,horizontal=False)` take physical screen pixels. Wheel delta uses Win32 wheel units (120 per detent). Input dispatch returns a status. Check the subsequent application state.

```python
app = win.bind(args["window_ref"])
app.find(name="Open Project Units", role="Button").invoke()
dialog = app.wait_for_owned_dialog(timeout_ms=3000)
if dialog.title == "Project Units":
    dialog.find(name="Cancel", role="Button").invoke()
    dialog.wait_for_disappearance()
    focus = app.wait_for_focus()
    assert focus["hwnd"] == app.hwnd
    emit.verified({"focus_restored": app.ref})
else:
    emit.data({"unexpected_dialog": dialog.title, "ref": dialog.ref})
    emit.image(dialog.capture())
```

Waits accept `timeout_ms=3000` and `poll_ms=100`. `wait_for_control(**selectors)` returns the Element. `wait_for_value(expected, **selectors)` returns the observed value. `wait_for_owned_dialog(title=None)` returns a Window. `wait_for_focus(focused=True, **selectors)` returns the foreground window record. `wait_for_disappearance(**selectors)` returns true when the control disappears, or when the bound window closes if selectors are omitted. On a timeout, inspect the error details for focus and owned dialogs.

## Capture and record

`win.capture(region=None, resize=None, marks=None)` captures desktop pixels. `app.capture(...)` captures the visible window. Use a left/top/right/bottom crop rectangle, relative to the window for window captures. `resize` is a width/height pair. Marks take query records with bounds, name, role and ref. The returned frame has PNG bytes in `.png` and a JSON `.metadata` dictionary with frame ID, target, UTC timestamp, dimensions, scale, crop origin and overlay legend. `win.frame(frame_id, clean=True)` reloads the clean copy.

`app.click(image_x, image_y, frame_id=frame_id)` maps a bound-window frame to the current desktop. Check its `state`. A `changed` response explains why the script should recapture. A `sent` response includes the screen point. Verify the effect in the application.

```python
# Call 1, before the interaction
recording = win.start_recording(fps=10, max_seconds=120)
emit.data(recording)

# Later call, after the test has checked its result
# emit.data(win.stop_recording(args["recording_id"]))
```

Record the desktop or a fixed physical screen rectangle with `win.start_recording(*, fps=10, max_seconds=120, region=None)`. The recording continues across script calls and SSH reconnects. Poll `win.recording_status(recording_id)` or call `win.stop_recording(recording_id)` to finalize early. The time limit also finalizes the clip. Completed recordings have a guest file path. Copy it with SCP, or read the binary MCP resource `winmcp://recordings/{recording_id}` in the same service session. The video is an H.264 MP4 with no audio.
