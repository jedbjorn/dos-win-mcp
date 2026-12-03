# dos-win-mcp

## MVP specification

Give a multimodal coding agent a Python interpreter, structured Windows desktop data, and pixels in a disposable Windows development VM. The agent should be able to inspect a running application, drive a workflow, and bring back exactly the evidence it needs. A loop over 50 controls costs one MCP call. An unexpected dialog can go back to the model as an image in that same call.

The first release targets one signed-in interactive Windows 11 guest session. The operator owns the guest and restores snapshots outside the server. Optimize for time to a verified result, model round trips, and coverage of real development tasks.

### Execution contract

Expose one work tool, `execute_script(source, args, timeout_ms)`. Publish the Python API signatures, return shapes and short examples in a discoverable MCP reference, with a pointer in the tool description. Keep the startup instructions short enough for an agent to run its first script immediately.

- Run generated Python in a fresh worker process under the interactive guest user's account. The VM is the sandbox. Scripts may use installed Python packages, native Windows APIs, the guest filesystem and subprocesses. Routine actions execute immediately. The MVP has no per-action approval, rehearsal or application allowlist.
- Start the server from the interactive guest session. Bind streamable HTTP to guest loopback and let the development host use its existing VM tunnel. Provide a standalone launch command and a connection smoke test. VM provisioning, snapshots, tunnels and Subfloor installation stay outside the project.
- Keep variables local to a call. A small persistent guest service owns capture artifacts, target references and run results for the current server session. Serialize scripts that use the desktop. Return a busy result on contention and a clear session status when the desktop is locked or unavailable.
- A script emits JSON data and, optionally, MCP image content. Return a run ID, elapsed time, completion state, and any emitted evidence. A failed or timed-out run identifies the last observed helper action and any unverified effect. An interrupted native action may already have taken effect. Preserve partial output and allow lookup of the run result after a transport interruption. Never automatically replay submitted input.

### Python library

Use ordinary Python control flow for filtering, branching, loops and assertions. Start with a thin library over Windows UI Automation (UIA), Win32 input and screen capture. Select the backend through the acceptance tasks below.

| Surface | MVP behavior |
| --- | --- |
| Discover and bind | Enumerate processes, top-level windows and owned dialogs. Bind a window by its observed identity. Return candidates on ambiguity. Detect a closed or replaced window, including handle reuse. |
| Read | Query by name, role, automation ID, state and ancestry. Select fields, limit depth and page large results. Return values, bounds, supported patterns and truncation information. Bound slow provider calls. |
| Act | Invoke, select, toggle and set values using UIA patterns. Support focus, typing, shortcuts, scroll, drag and pointer input for custom controls. Verify the input target before sending foreground input. |
| Wait and check | Wait with a deadline for a control, value, owned dialog, focus change or disappearance. Return the observed value or window on completion. Include current focus and owned dialogs when an expectation times out. |
| Capture and emit | Capture the desktop, a window or a region. Crop, resize and optionally mark selected controls. Emit JSON, one or more images, or both. Images arrive directly in the MCP response for the calling model. |

### Vision

Pixels are a first-class observation. The model can ask for a clean, full-resolution crop of a custom-drawn pane even when its UIA tree is empty. Image interpretation runs in the calling model. A local vision model is optional future work.

Ship **clean crops and optional numbered overlays** first. An overlay takes a script-selected set of UIA results and emits a legend with the control reference, role, name and image-space bounds. Preserve the clean source frame so the model can inspect pixels obscured by a label. Capture metadata records the frame ID, target, timestamp, crop origin, scale and dimensions. Convert image coordinates through that metadata, including Windows DPI scaling. If the target moved or another window now covers the intended point, return the changed state so the script can recapture.

Evaluate two augmentations against the plain crop once the baseline works. **OCR with word boxes** can recover visible text on owner-drawn surfaces. **Before/after changed-region crops** can show exactly what a click or render changed. Keep an augmentation when it improves verified completion or reduces time or image volume on a recorded task. Both should be callable from scripts only when needed.

### Example interaction

Proposed Python interface, illustrated at the point where a workflow expects an application dialog.

```python
app = win.bind(args["window_ref"])
app.find(name="Project Units", role="Button").invoke()
dialog = app.wait_for_owned_dialog(timeout_ms=3000)

if dialog.title == "Project Units":
    rows = dialog.query(role="DataItem", fields=["name", "value"])
    emit.data({"dialog": dialog.ref, "rows": rows})
    if not rows:
        emit.image(dialog.capture())
else:
    emit.data({"unexpected_dialog": dialog.title, "ref": dialog.ref})
    emit.image(dialog.capture(marks=dialog.query(role="Button")))
```

The caller can use the returned dialog reference in a later script. For a canvas interaction it can supply a frame ID and image coordinates. After the input, the script can wait for an observable change and return a second crop. Record which check actually passed. A successful input dispatch alone cannot establish that the application completed the command.

### MVP trial and decision

Use a restored snapshot and the same model, prompt, application build, display settings and starting state for each comparison. Record the installed baseline Windows-MCP version and the candidate commit. Run each workflow at least three times per implementation. Save the prompt, tool transcript, elapsed time, model turns, tool calls, output tokens where available, image bytes, and observed final state. Report failed and timed-out runs alongside completions.

| Workflow | Independent success check |
| --- | --- |
| Read a populated Windows settings table or development fixture. Filter rows and return selected columns. | Returned records match known fixture values. The candidate completes the read and filter in one script call. |
| Open Revit Project Units on the intended instance, inspect it and cancel. Repeat with an unexpected owned modal. | The ordinary case returns focus to the original window. In the alternate case the correct modal is identified and returned with a readable crop before further input. |
| Choose a visual target on a custom-drawn test canvas with no UIA child. Repeat at 100% and 150% display scaling, then move the window between capture and click. | The fixture logs the chosen target at both scales. The moved-window case requests a fresh frame before input and succeeds after recapture. |
| Interrupt a script after a visible action, then reconnect and inspect the result. | A fixture counter increments once. The result identifies the completed or uncertain step and the guest accepts the next script. |

Pursue the project if the prototype completes the data and visual workflows reliably across the trial, recovers from interruption, and improves median time to verified completion or model round trips on a representative workflow without sacrificing completion rate. Build the first slice in this order: one call returning a window query and real image end to end, then data and visual interaction, then interruption handling and the comparative trial.
