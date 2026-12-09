# Setup and usage

## Prepare the guest and host

Use a Windows development VM with OpenSSH access and an active, unlocked desktop. Sign in to the desktop with the same account that SSH uses. Install dos-win-mcp on the guest with [the installer](install.md), quiet mode on a test VM, or with pip into a virtual environment as in the [quick start](../README.md#install-with-pip). The quick start also defines the stdio connection. Set up noninteractive SSH authentication from the development host before connecting the MCP client.

With the installer, the remote command is `dos-win-mcp attach`, because setup puts `%LOCALAPPDATA%\Programs\dos-win-mcp\bin` on the user's PATH and new SSH sessions see it. With pip, name the venv's `Scripts\dos-win-mcp.exe` unless that folder is on the PATH. The examples below use a pip checkout at `C:\dev\dos-win-mcp`.

In `attach` mode, SSH bridges MCP stdio to the guest loopback service. When nothing listens on the port, `attach` starts the service the same way as `dos-win-mcp service start`: it creates the interactive scheduled task `dos-win-mcp-<Windows user SID>-<port>` if there is none, starts it, and waits up to 90 seconds for the service to answer. Subsequent connections reuse the service. Check SSH stderr and `%LOCALAPPDATA%\dos-win-mcp\desktop-8765.log` for startup diagnostics. If a call returns `unavailable`, confirm that the guest desktop session is active and unlocked.

`attach` passes the name and version of the app that connected to it on to the service, so the service's [control interface](control.md) shows that app, such as `claude-ai`, rather than the relay.

## Run the service

`dos-win-mcp service` starts, stops and inspects the service on the guest. Run it as the user who is signed in to the desktop. `python -m dos_win_mcp` is the same command as `dos-win-mcp`.

```powershell
dos-win-mcp service status
dos-win-mcp service start
dos-win-mcp service stop
dos-win-mcp service restart
dos-win-mcp service autostart on
```

Each command takes `--port` for a service on a port other than 8765. `start` and `restart` take `--timeout`, in seconds, for how long to wait for the service to answer (default 60). A first start after installing can take longer than later ones.

To start the service whenever you sign in, run `dos-win-mcp service autostart on`. It adds a logon trigger for your account to the task, and creates the task if there is none. `autostart off` removes it, and `autostart status` reports it. Version 0.2.0 registered the task without a trigger, so its service did not come back after a reboot; `autostart on` fixes such a task in place.

`start` reuses a task that already runs this installation, whatever its run level, and leaves its triggers alone. A task created from an elevated prompt, as an SSH session of an administrator is, runs the service with administrator rights. A command run without elevation can start and stop that service, but cannot change its task, and `autostart` then fails with `needs_admin`. Run it once from an elevated prompt. If the task points at another installation's Python and cannot be changed, `start` starts it as it is and says so in `detail`.

With `--json`, a command prints exactly one JSON object and nothing else, and exits with 0 on success and 1 on failure. For example, `service status --json` prints:

```json
{"ok": true, "state": "running", "port": 8765, "pid": 1234, "version": "0.3.0", "autostart": true,
 "elevated": false, "task": "dos-win-mcp-S-1-5-…-8765", "log": "C:\\…\\desktop-8765.log",
 "install_mode": null, "paused": false}
```

`state` is `running`, `starting` (the task runs but the service does not answer yet) or `stopped`. `version`, `pid` and `paused` come from the running service; a service older than 0.3.0 reports no version, and `detail` says so. Until the service answers, `elevated` says whether the task asks for administrator rights. `install_mode` is the mode recorded by the installer, or `null` for a pip install. `autostart on|off|status` prints `{"ok": true, "autostart": true, "task": "…", "changed": false}`. A failure prints `{"ok": false, "error": "<code>", "message": "<sentence>"}`; the codes are `not_windows`, `port_in_use`, `start_failed`, `start_timeout`, `still_running`, `needs_admin`, `task_failed`, `stop_failed`, `busy`, `usage` and `internal`.

`dos-win-mcp clients` connects local agent apps such as Claude Desktop to dos-win-mcp, as the app's **Agents** page does. Run `dos-win-mcp clients --help` for its commands. The apps are `claude-desktop`, `claude-code`, `chatgpt-desktop`, `codex-cli` and `opencode-desktop` (OpenCode Desktop 2 or later; an older one is listed with a note to update it). The registered command carries `--port` when the service is not on 8765, taken from `--port` or from the installer's `install.json`.

OpenCode differs from the other apps in three ways. It loads a registration within a few seconds, with no restart; `/reload` in OpenCode does it by hand. It needs a model that accepts images: with a text-only model selected, OpenCode replaces every screenshot in a tool result with an error line before the model sees it, so the model gets only the list of controls. That is OpenCode's behaviour, and no setting in the registration changes it. And its background server keeps dos-win-mcp running after the OpenCode window is closed, so quitting OpenCode does not stop it; **Disconnect** does.

OpenCode reaches the tools of an MCP server through its Code Mode unless told otherwise. To have it offer dos-win-mcp's four tools to the model directly, which makes its calls more reliable, add `"codemode": false` to the `dos-win-mcp` entry under `mcp.servers` in your `opencode.json` or `opencode.jsonc`. Connect, upgrades and setup keep that key, like any other you add to the entry.

`clients list` prints one row per app. Besides `installed`, `registered` and `connected`, a row has `needs_restart` (false for OpenCode) and `can_connect` (false when Connect cannot work, such as an OpenCode older than 2; `detail` says why). Disconnect deletes a settings file that Connect created when nothing else is in it, and leaves a file you already had.

Two more commands are run by setup, not by you. `clients suspend` takes dos-win-mcp out of the settings of an app that keeps it open after it is quit, which is OpenCode, and records what it took in `%LOCALAPPDATA%\dos-win-mcp\suspended-registrations.json`. `clients resume` puts it back as it was: the same file, with the keys and comments you added to the entry, byte for byte when the file was not edited in between, and after the servers the file has now when it was. Both print `{"ok": true, "changed": true, "files": ["…"], "issues": [], "message": "…"}`, with `error` added when `ok` is false. With nothing recorded, `clients resume` does nothing. Connect puts a recorded entry back before it does anything else, so an entry that setup could not put back keeps your keys when you connect again; Disconnect and uninstall drop the record. [Installing](install.md#upgrade) says when setup runs them.

The default deployment is a single-user development VM. Any process or SSH client that can reach the guest loopback endpoint can run Python with the service user’s Windows permissions, including reading and writing guest files, using native APIs, and starting subprocesses. The [control interface](control.md) on the same port additionally needs a token that only the service user can read.

For the repository's Python scripts, install the checkout in a Python environment on the development host. From the host checkout with that environment active, run

```sh
python -m pip install .
python scripts/smoke.py --ssh <user>@<windows-host> --remote-command 'C:\dev\dos-win-mcp\.venv\Scripts\dos-win-mcp.exe attach'
```

If the guest command is on the SSH user's `PATH`, omit `--remote-command`. The smoke client verifies tool and resource discovery, a window query, a decodable PNG, and retrieval of the same run after reconnecting.

## Connect over tunneled HTTP

The fixture and recording scripts use Streamable HTTP. To launch the service manually, run this from the checkout in a PowerShell window on the guest desktop.

```powershell
.\.venv\Scripts\dos-win-mcp.exe serve
```

An existing service started by `attach` can also handle HTTP clients on that port. From the development host, open a separate terminal for the tunnel.

```sh
ssh -NT -L 127.0.0.1:8765:127.0.0.1:8765 <user>@<windows-host>
```

Point a Streamable HTTP MCP client at `http://127.0.0.1:8765/mcp` or run `python scripts/smoke.py` from the host checkout. The local end of the tunnel can be any port, for example `-L 127.0.0.1:28765:127.0.0.1:8765` with the client at `http://127.0.0.1:28765/mcp`. The [control interface](control.md) is the exception: it needs the same port at both ends. If you choose a custom guest port, pass `--port` to `serve` or `attach` and adjust the tunnel and client URL accordingly.

## Look and act

`observe` and `act` need no script. Use a guest display of at least 1920×1080. A whole window is returned at the size a display at 100% scaling would show it, and at most 1920×1080 pixels, because an image costs tokens by its pixel count. Pass `region` to `observe` to get part of it with every pixel of the screen.

1. Call `observe` with no arguments and take the `ref` of the window you want.
2. Call `observe` with that `window`. The reply lists the controls as numbered lines, includes the numbered screenshot and gives a `frame_id`.
3. Call `act` with an `action`, the `frame_id` and the `mark` of a control, or `x` and `y` in the screenshot for a surface without controls. The reply says whether the input was sent and returns the next observation, which follows a dialog that opens or closes.
4. When you already know the next few inputs, pass them to `act` as `steps` in place of `action`. They are sent in order and one observation follows the last. Key and type steps without a mark or point follow the application into a dialog that an earlier step opened.
5. When a step takes time, pass `until` to `act`, or call `wait` afterward. `until` set to `settled` returns once the screen is quiet and the application answers again. `wait` can also hold for a change, a window title, a window closing, or text appearing or going away. The reply says whether that happened, and how long it took.

Each call takes about 0.1 to 0.7 seconds on the fixture on the Windows 10 test VM at 100% scaling (median 0.5 seconds), plus whatever it waits for. Switch to `execute_script` when a task loops over many controls, reads a table, or should check its own result.

Revit's project window answers UI Automation too slowly to list in full. `observe` returns its screenshot with whatever the scan reached in four seconds, and `observe` with `limit` set to 0 returns the screenshot alone in about half a second. Click the ribbon and the canvas by `x` and `y`. Menus, drop-down lists and dialogs that open are numbered as usual.

## Write and recover a script

Each new script runs in a fresh worker with `win`, `emit`, and a JSON object named `args`. Pass inputs with `args` and use `emit.data(value)` and `emit.image(frame)` for results. Use the `ref` returned by `win.windows()` to bind a specific window in later calls. After an action, check the application state and use `emit.verified(observed)` to record the observed postcondition. [Read the Python signatures and examples](../src/dos_win_mcp/reference.md).

Choose a UUID for `run_id` before submitting a script that changes state. After a disconnect, reconnect and read `winmcp://runs/{run_id}` for the state, partial output, and any unverified helper effect. If a run timed out during an action, inspect the application before retrying. Submitting the same UUID with identical `source`, `args`, and `timeout_ms` retrieves the stored run. A `busy` result means the script did not start. If you still need to run it after the desktop is free, submit it with a new UUID. Run results, references, and frames are scoped to the running desktop service.

## Record an interaction

Before the workflow, submit this Python source in `execute_script` and keep the returned `recording_id`.

```python
recording = win.start_recording(fps=10, max_seconds=120)
emit.data(recording)
```

The recording continues across script calls and reconnects. A `region=(left, top, right, bottom)` limits capture to a fixed rectangle in physical screen pixels. After verifying the workflow, pass the ID in the `recording_id` key of the next call's `args` object.

```python
clip = win.stop_recording(args["recording_id"])
emit.data(clip)
```

You can also let the time limit finalize the recording and check it with `win.recording_status(recording_id)`. Once the recording state is `completed`, read `winmcp://recordings/{recording_id}` or copy the returned guest file path with SCP.

## Run the fixture

On the guest desktop, launch the fixture from a PowerShell window in the checkout.

```powershell
powershell -NoProfile -STA -ExecutionPolicy RemoteSigned -File .\scripts\fixture.ps1 -LogPath "$env:TEMP\dos-win-fixture.jsonl"
```

With the SSH tunnel active, use the absolute Windows log path printed by the fixture and choose a new output directory on the development host.

```sh
python scripts/trial.py --log-path 'C:\path\printed-by-fixture\dos-win-fixture.jsonl' --output ./trial-results --repeats 3
```

The trial saves tool transcripts, PNGs, elapsed times, and independently logged fixture events. Restart the fixture before each trial. With the fixture open, `python scripts/recording_smoke.py fixture.mp4` records a dialog across two MCP connections, downloads the MP4 to a new file, and compares its SHA-256 with the guest file. [See the recorded fixture results and paired benchmark](evidence/README.md). To compare dos-win-mcp with other desktop agents on Windows tasks, [run the benchmark](benchmark.md).

For the portable regression suite, install the checkout with its `test` extra and run pytest from the repository root.

```sh
python -m pip install '.[test]'
python -m pytest
```
