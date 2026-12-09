# Control interface

The desktop service answers a small HTTP interface beside `/mcp` on its own loopback port, under `/control/v1/`. The tray app uses it to show what the service is doing and to pause, cancel or stop it. Requests and replies are JSON.

## Authentication

When the service starts, it writes a random token to `%LOCALAPPDATA%\dos-win-mcp\control-<port>.token`, and removes the file when it stops. Send the token as `Authorization: Bearer <token>`. Only the Windows user that runs the service can read the file.

The service refuses, with status 403, any request that has an `Origin` header, and any request whose `Host` is not `127.0.0.1:<port>` or `localhost:<port>`. A web page therefore cannot call it. Through an SSH tunnel, forward the same port number on the development host, for example `ssh -NT -L 127.0.0.1:8765:127.0.0.1:8765 <user>@<windows-host>`, since a different local port changes the `Host` header. These checks cover `/control/` only. `/mcp` takes any loopback `Host` port, so an MCP client can use a tunnel on another local port.

Errors have an HTTP status and this body.

```json
{"ok": false, "error": "unauthorized", "message": "Send the token from the control token file as a bearer token."}
```

The codes are `unauthorized` (401), `origin_refused` and `host_refused` (403), `not_found` (404), `method_not_allowed` (405), `bad_request` (400) and `not_supported` (409).

## Requests

| Method and path | What it does |
| --- | --- |
| `GET /control/v1/status` | The live state below |
| `GET /control/v1/activity?after=<seq>&limit=<n>` | Recent tool calls with a sequence number above `after` (default 0), oldest first, at most `limit` (1 to 200, default 50) |
| `POST /control/v1/pause` | Refuse tool calls until resumed. Replies `{"ok": true, "paused": true}` |
| `POST /control/v1/resume` | Accept tool calls again. Replies `{"ok": true, "paused": false}` |
| `POST /control/v1/cancel` | Stop the run in progress, if any. Replies `{"ok": true, "cancelled": true, "seq": 12}` with the number of the current call (see Status), or `"cancelled": false` when nothing was running |
| `POST /control/v1/shutdown` | Reply `{"ok": true, "message": "dos-win-mcp is stopping."}`, stop the run in progress, and stop the service |

A tool call made while the service is paused is not run. It fails with a message saying that the user paused dos-win-mcp and nothing was sent to Windows. Pausing does not stop a run already in progress; cancel does. A cancelled run ends in the state `cancelled`, and its reply says the user stopped it.

### Status

```json
{"ok": true, "version": "0.3.0", "port": 8765, "pid": 1234, "started_at": 1796700000.0,
 "paused": false, "elevated": false, "user": "MACHINE\\name",
 "sessions": [{"client": "claude-ai", "client_version": "1.2.3", "connected_at": 1796700100.0,
               "last_call_at": 1796700160.0, "last_seen": 1796700160.0}],
 "current": {"seq": 12, "tool": "act", "client": "claude-ai", "started_at": 1796700159.5},
 "recording": false}
```

`elevated` says whether the service runs with administrator rights. `recording` says whether a screen recording is in progress. `current` is the tool call that has been running longest, or `null` when none is. Its `seq` numbers calls in the order they started; it is not an activity number. When agents make calls at the same time, cancel stops the run in progress, whichever call started it. Times are Unix seconds.

`sessions` lists the apps seen in the last 300 seconds, most recent first. `client` and `client_version` are the names the app gave in its MCP handshake. An app that speaks MCP revision 2026-07-28, such as OpenCode, has no handshake and names itself in every request instead; that name is used the same way. When an app connects through `dos-win-mcp attach`, the relay passes the app's own name and version to the service with every call, and repeats them once a minute, so `sessions` names the app and not the relay. `connected_at` is the last time the app introduced itself, by its handshake or the relay's once-a-minute repeat. `last_call_at` is the time of its last tool call, or `null`. `last_seen` is the later of the two. An app that connects straight to the HTTP endpoint is named by its handshake, but its tool calls are recorded under `unknown`, because the service keeps no session between requests. An app on revision 2026-07-28 names itself in each call, so its calls carry its name.

### Activity

```json
{"ok": true, "latest": 41, "events": [
  {"seq": 40, "time": 1796700158.2, "client": "claude-ai", "tool": "observe",
   "summary": "look, window \"Untitled - Notepad\"", "duration_ms": 198, "ok": true}]}
```

The service keeps the last 200 calls in memory. Calls are numbered in the order they finish, so the numbers only grow, and `latest` is the number of the newest finished call: the next poll can pass it as `after`. `ok` is false for a call that failed, timed out, was cancelled or was refused while paused.

A `summary` names only the kind of action and the window's title, such as `set_text, window "Sign in"`, `3 steps: click, type, key`, `wait until settled` or `script`. It never contains text an agent typed, keys, script source, script arguments or image data.
