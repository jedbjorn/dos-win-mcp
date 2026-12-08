# Windows development desktop

Call `execute_script(source, args={}, timeout_ms=15000, run_id=None)`. The source runs once in a fresh Python process on the signed-in desktop under the service user's Windows token. Import installed packages, call Win32, read/write guest files and launch processes as usual. Globals are `args` (JSON object), `win` and `emit`. Use `emit.data(json_value)` and `emit.image(frame)` to return evidence.

```python
windows = win.windows()
emit.data(windows)
emit.image(win.capture())
```

An image costs tokens by its pixel count, so `observe`, `act` and `wait` send a whole window at the size a display at 100% scaling would show it, and never more than 1920×1080 pixels. A `region` of that image comes back with every pixel of the screen, up to the same limit. Script captures are native resolution unless you pass `fit` or `resize`. The guest display should be at least 1920×1080.

## Look and act without a script

Two tools cover exploring and single steps. `observe()` lists the open windows. `observe(window=ref)` brings that window to the foreground and returns a screenshot with its usable controls numbered, the same controls as text lines such as `14 ComboBox "Display Units" = "Metric"`, any open dialogs, and a `frame_id`. `act(action, frame_id, mark=14)` does one thing to a numbered control and returns what changed with a fresh observation, so each step is one call. `act(frame_id, steps=[...])` does several and returns one observation. Target a pixel of the frame image with `x` and `y` where a surface has no controls.

| Action | Needs | Effect |
| --- | --- | --- |
| `click`, `double_click`, `right_click`, `middle_click`, `hover` | mark or x, y | Verified pointer input at the control centre or the point. |
| `scroll` | mark or x, y, and `amount` | Wheel notches. Negative scrolls down, or right with `horizontal`. |
| `set_text` | mark, `text` | Sets the value. Falls back to click, Ctrl+A and typing. |
| `type` | `text`, optional mark or x, y | Clicks the target if given, then types. |
| `key` | `keys` | Chords in order, such as `["Ctrl+S"]` or `["Alt+Down", "Down", "Enter"]`. |
| `select`, `toggle`, `expand`, `collapse` | mark | The UI Automation pattern, or the equivalent click or Escape without one. |
| `invoke` | mark | The Invoke pattern, with no pointer. A handler that opens a modal window may not answer in time. |
| `focus` | a frame or `window` | Brings the window to the foreground. |

`key`, `type` and `focus` can take `window=ref` in place of a frame. The reply has an `outcome`. `done` means the input or pattern call was sent. `changed` means the frame was stale (see `reason`) and nothing was sent. `rejected` means the control cannot do that. The observation that follows is of the same window, or of the dialog or window that took the foreground, with `previous_window` saying which window you left and whether it closed. `changed_region` bounds the pixels that differ from the frame you acted on, and `pixels_changed: false` says nothing visibly happened. `after` picks the image: `full` (default), `changed` (a native-resolution cut of the changed pixels, with `view` giving its place in the window, and marks and points still valid against the returned `frame_id`), `text` (controls only) or `none` (skip the observation).

### Several steps in one call

`act(frame_id, steps=[...])` sends several inputs in order and returns one observation after the last, which saves a round trip for every step you already know. Each step is an object with an `action` and what that action needs: `mark` or `x` and `y`, `text`, `keys`, `amount`, `horizontal`, and optionally its own `until`. Marks and points are those of the one `frame_id`.

```json
{"frame_id": "<frame_id>", "until": "settled", "steps": [
  {"action": "set_text", "mark": 4, "text": "draft"},
  {"action": "set_text", "mark": 5, "text": "final"},
  {"action": "click", "mark": 9}
]}
```

```json
{"window": "<window ref>", "steps": [
  {"action": "key", "keys": ["Ctrl+S"], "until": "changed"},
  {"action": "type", "text": "visit.txt"},
  {"action": "key", "keys": ["Enter"]}
]}
```

- A call takes up to 30 steps. Every step is checked before the first is sent. A malformed step, or a mark the frame does not have, is an error and sends nothing.
- A `key` or `type` step without a mark or point goes to the window of the same application that holds the foreground when its turn comes, so the second example types into the Save As dialog that the first step opened. A step with a mark or point always addresses the frame's window, and its pointer input is not sent once a dialog covers it.
- A step that cannot be sent stops the rest. So does another application taking the foreground (`reason: "foreground_changed"`), and a step's own `until` that is not met within `wait_ms`. The reply's `sent` lists the steps that were sent, and `stopped` names where it ended and why. `outcome` and `reason` are those of the step that stopped it.
- The steps follow one another after a short pause. Give a step `until` (`settled` or `changed`) when the next one needs its effect to have arrived, such as a dialog that takes a moment to open. The call's own `until` applies to the last step, and the reply's `wait` is that of the last step sent.
- A control that only appears after an earlier step has no mark in the frame. Reach it with keys, or end the call there and act on the next observation.

Scripts call the same thing with `win.act(frame_id=..., steps=[...])`.

`observe` also takes `region` (left, top, right, bottom in pixels of the window's whole image, returned at the screen's resolution for reading small text), `image=False` for text only (static text is then listed too), `marks=False` for a clean image, `limit` (default 80, the rest counted in `more_controls`), `roles` to choose control types, and `focus=False` to leave the window order alone. Title-bar buttons and scroll-bar arrows are left out.

Some applications answer UI Automation slowly. Revit's project window needs about 35 seconds for its whole tree. The scan stops at its budget (`scan_ms`, default 4000 in scripts) and the observation lists what it reached, with `incomplete: "provider_timeout"`. Open popups are scanned first, so a menu or list that an action opened is listed even then. After an action on such a window only its popups are rescanned (`incomplete: "slow_window"`), which keeps each step quick. Work from the screenshot there: use `x` and `y` for the window itself and marks for its popups and dialogs, or pass `limit=0` to skip the scan.

### Wait for the screen

`wait(until, frame_id)` blocks until something happens and then returns an observation, so that a load, an export or a slow dialog needs no guessed delay. The reply always says whether it happened.

| `until` | Met when | Unmet `wait.still` |
| --- | --- | --- |
| `settled` (default) | The screen is quiet. | `changing`, `not_responding`, `busy_cursor` |
| `changed` | Something changed since `frame_id`, or since the call without one, and the screen is quiet again. | `unchanged` |
| `window` | A window whose title contains `title` is open. | `no_window` |
| `closed` | The window is gone. | `window_open` |
| `text`, `gone` | A control name containing `text` is present, or absent. | `text_absent`, `text_present` |

Quiet means all of these for `quiet_ms` (default 400): no pixel changed in the window, its popups or the foreground window, no popup or foreground change, the window's thread answers messages, and the pointer shows no hourglass over it. A blinking text caret is ignored. Every condition also waits for quiet, so the observation is not taken halfway through a repaint.

`outcome` is `done` when the condition was met, `timeout` when `timeout_ms` (default 30000, at most 300000) ran out, and `interrupted` when another window took the foreground before a `window`, `closed`, `text` or `gone` condition was met, which is how an error dialog shows up. `wait` holds `until`, `met`, `ms` and `changed` (whether anything changed at all), and `still` when unmet. The observation follows the same rules as after `act`, including `after`, `changed_region` and `previous_window`. After a timeout, call `wait` again to keep waiting. Pass `window=ref` in place of a frame. With neither, the foreground window is watched. `region` limits the watched pixels, which keeps an animation elsewhere in the window from holding the wait.

`act(..., until="settled")` or `until="changed"` does the same after its own action, measured from just before the input, for up to `wait_ms` (default 30000). The reply then carries the same `wait` object and `outcome` stays `done`, since the input was sent.

A window that works on a background thread without repainting looks quiet. `settled` cannot tell that from finished. Wait for the text, window or change that marks the end.

Scripts can call the same functions. `win.observe(window_ref)`, `app.observe()`, `win.act(action, frame_id=..., mark=...)`, `win.wait(until, frame_id=...)` and `app.wait(until)` return an object with `.data` and `.frame`.

```python
seen = win.bind(args["window_ref"]).observe()
emit.data(seen.data)
emit.image(seen.frame)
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
| `app.popups()` | Records, with bounds, for the open menus, drop-down lists and other transient popups of the window. They are listed here and left out of `owned_dialogs()`. |

## Read and act

`app.query(*, name=None, role=None, automation_id=None, state=None, ancestor=None, fields=..., depth=12, offset=0, limit=100, scan_limit=2000, timeout_ms=2500)` returns a list of dictionaries. Select only the fields you need. Available fields include ref, name, role, automation_id, class_name, value, bounds, patterns, hwnd, pid, depth, ancestry, state and individual state fields (enabled, visible, focused, focusable, selected, toggle_state, expand_state). `expand_state` is collapsed, expanded, partial or leaf, or None without the ExpandCollapse pattern. Pass a state dictionary such as `{"enabled": True}`. An ancestor can be a name or a selector dictionary. Strings match case-insensitively. A Python predicate can test an individual property. Bounds are physical screen pixels in left, top, right, bottom order.

```python
app = win.bind(args["window_ref"])
page = app.query(role="Button", fields=["ref", "name", "bounds"], limit=30)
emit.data(page.page())
emit.image(app.capture(marks=page))
```

`page.page()` includes rows, visited count, offset, next_offset, truncated and incomplete_reason. Request the next page with its offset. If the provider deadline or scan limit cut a scan short, narrow the selector or adjust the limit before treating a missing match as conclusive.

`app.find(**selectors)` returns one Element. `app.element(element_ref)` rebinds an observed element. Use `element.read(field)`, or read `.name`, `.role` and `.value`. Pattern actions are `.invoke()`, `.select()`, `.toggle()`, `.set_value(value)`, `.expand()` and `.collapse()`. A control without the matching pattern raises an error that names it. `element.click(button="left", double=False)` and `element.hover()` send verified pointer input to the centre of the control, for controls that lack a pattern. Elements and windows support `.focus()`. Actions accept a timeout where UI Automation needs a provider response.

`app.focus()` brings the window to the foreground, restoring it if minimized. Focus a window before foreground input. `app.type_text(text)` sends literal Unicode. `app.shortcut("Ctrl+Shift+S")` sends a key chord. `app.click(x,y, button="left", double=False)`, `app.hover(x,y)`, `app.drag(x,y,to_x,to_y)` and `app.scroll(x,y,delta,horizontal=False)` take physical screen pixels. Buttons are left, right and middle. Wheel delta uses Win32 wheel units (120 per detent). Input dispatch returns a status. Check the subsequent application state.

Pointer input may land on the window or on one of its open popups. Anything else at the point raises an error with the window that was hit. Open a menu or list with `.expand()` (or `.click()` when the control has no ExpandCollapse pattern), then wait for the popup. Its items usually join the window's own tree. Where they do not, as with some context menus, bind the popup and query that.

```python
app = win.bind(args["window_ref"])
app.focus()
app.find(name="Display Units", role="ComboBox").click()
app.wait_for_popup()
app.find(name="Imperial", role="ListItem").click()
emit.verified({"units": app.wait_for_value("Imperial", name="Display Units", role="ComboBox")})

app.find(name="Trial Canvas").click(button="right")
menu = win.bind(app.wait_for_popup()[0]["ref"])
emit.image(menu.capture(marks=menu.query(role="MenuItem")))   # the menu's pixels only
```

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

Waits accept `timeout_ms=3000` and `poll_ms=100`. `wait_for_control(**selectors)` returns the Element. `wait_for_value(expected, **selectors)` returns the observed value. `wait_for_owned_dialog(title=None)` returns a Window. `wait_for_popup(present=True)` returns the popup records once one is open, or once none is with `present=False`. `wait_for_focus(focused=True, **selectors)` returns the foreground window record. `wait_for_disappearance(**selectors)` returns true when the control disappears, or when the bound window closes if selectors are omitted. On a timeout, inspect the error details for focus and owned dialogs.

## Capture and record

`win.capture(region=None, resize=None, fit=None, marks=None)` captures desktop pixels. `app.capture(...)` captures the visible window together with its open popups, which may extend past its frame. Use a left/top/right/bottom crop rectangle, relative to the window for window captures. `resize` is a width/height pair. `fit="look"` sizes the image as `observe` does, and `fit="detail"` only limits it to 1920×1080 pixels. Coordinates of a resized frame still map to the screen. Marks take query records with bounds, name, role and ref. The returned frame has PNG bytes in `.png` and a JSON `.metadata` dictionary with frame ID, target, UTC timestamp, dimensions, scale, crop origin, popup bounds and overlay legend. `win.frame(frame_id, clean=True)` reloads the clean copy.

`app.click(image_x, image_y, frame_id=frame_id)` maps a bound-window frame to the current desktop, as does `app.hover(image_x, image_y, frame_id=frame_id)`. Check its `state`. A `changed` response explains why the script should recapture, including a popup that opened or closed since the frame (`popup_changed`). A `sent` response includes the screen point. Verify the effect in the application.

```python
# Call 1, before the interaction
recording = win.start_recording(fps=10, max_seconds=120)
emit.data(recording)

# Later call, after the test has checked its result
# emit.data(win.stop_recording(args["recording_id"]))
```

Record the desktop or a fixed physical screen rectangle with `win.start_recording(*, fps=10, max_seconds=120, region=None)`. The recording continues across script calls and SSH reconnects. Poll `win.recording_status(recording_id)` or call `win.stop_recording(recording_id)` to finalize early. The time limit also finalizes the clip. Completed recordings have a guest file path. Copy it with SCP, or read the binary MCP resource `winmcp://recordings/{recording_id}` in the same service session. The video is an H.264 MP4 with no audio.
