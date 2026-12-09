import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from dos_win_mcp import __version__, control, server
from dos_win_mcp.control import Control, summarize

PORT = 8765
BASE = f"http://127.0.0.1:{PORT}"


class Clock:
    def __init__(self, now=1_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    return tmp_path


def client_for(ctl):
    app = Starlette(routes=[Route(control.PATH, control.endpoint(ctl), methods=["GET", "POST"])])
    return TestClient(app, base_url=BASE)


def auth(ctl, **headers):
    return {"Authorization": f"Bearer {ctl.token}", **headers}


# Privacy of the activity summary

def test_summary_names_the_action_and_window_but_never_typed_text_keys_or_script():
    secret = "hunter2 password"
    act = summarize("act", {"action": "set_text", "text": secret, "mark": 3},
                    {"window": {"title": "Sign in - App", "ref": "w1"}, "controls": [f'4 edit "{secret}"']})
    assert act == 'set_text, window "Sign in - App"'
    steps = summarize("act", {"steps": [{"action": "type", "text": secret}, {"action": "key", "keys": ["Ctrl+S"]}]})
    assert steps == "2 steps: type, key"
    waited = summarize("wait", {"until": "window", "title": secret, "text": secret})
    assert waited == "wait until window"
    script = summarize("execute_script", {"source": f"win.type('{secret}')"},
                       {"window": {"title": "should not show"}, "data": [secret]})
    assert script == "script"
    for summary in (act, steps, waited, script):
        assert "hunter2" not in summary and "Ctrl+S" not in summary


def test_summary_ignores_values_outside_the_known_actions_and_cleans_titles():
    assert summarize("act", {"action": "typed: secret"}) == "act"
    assert summarize("wait", {"until": "secret"}) == "wait"
    assert summarize("observe", {"window": "w1"}, {"window": {"title": "a\nb\x07c" + "x" * 200}}).startswith(
        'look, window "a b c')
    assert len(summarize("observe", {"window": "w1"}, {"window": {"title": "x" * 500}})) < 110
    assert summarize("observe", {}) == "list windows"


# Ring buffer and sessions

def test_activity_keeps_the_last_200_calls_oldest_first_after_a_sequence_number(state):
    ctl = Control(PORT)
    for index in range(250):
        seq = ctl.begin("observe", "claude-ai")
        ctl.end(seq, "observe", "claude-ai", f"call {index}", True)
    everything = ctl.activity(0, 200)
    assert everything["latest"] == 250
    assert [event["seq"] for event in everything["events"]] == list(range(51, 251))
    page = ctl.activity(after=240, limit=5)
    assert [event["seq"] for event in page["events"]] == [241, 242, 243, 244, 245]
    assert set(page["events"][0]) == {"seq", "time", "client", "tool", "summary", "duration_ms", "ok"}


def test_overlapping_calls_keep_the_activity_in_order_and_the_first_call_current(state):
    """A second agent's call is refused as busy at once while the first still runs."""

    class Runtime:
        def cancel(self):
            return "first-run"

    ctl = Control(PORT, Runtime())
    first = ctl.begin("execute_script", "claude-ai")
    second = ctl.begin("act", "codex")
    ctl.end(second, "act", "codex", "click, refused busy", False)
    assert ctl.status()["current"]["seq"] == first and ctl.status()["current"]["tool"] == "execute_script"
    assert ctl.activity()["latest"] == 1
    assert ctl.cancel() == {"ok": True, "cancelled": True, "seq": first}
    ctl.end(first, "execute_script", "claude-ai", "script", False)
    page = ctl.activity()
    assert page["latest"] == 2 and [event["seq"] for event in page["events"]] == [1, 2]
    assert [event["tool"] for event in page["events"]] == ["act", "execute_script"]
    assert ctl.activity(after=1)["events"][0]["tool"] == "execute_script"  # Nothing is skipped.
    assert ctl.status()["current"] is None


def test_cancel_stops_a_run_even_when_no_call_is_recorded(state):
    class Runtime:
        def cancel(self):
            return "run"

    assert Control(PORT, Runtime()).cancel() == {"ok": True, "cancelled": True, "seq": None}


def test_current_call_is_reported_until_it_ends(state):
    ctl = Control(PORT)
    seq = ctl.begin("act", "claude-code")
    assert ctl.status()["current"] == {"seq": seq, "tool": "act", "client": "claude-code",
                                       "started_at": ctl.status()["current"]["started_at"]}
    ctl.end(seq, "act", "claude-code", "click", False)
    assert ctl.status()["current"] is None
    assert ctl.activity()["events"][-1]["ok"] is False


def test_sessions_name_apps_seen_in_the_last_five_minutes_but_not_our_own_probes(state):
    clock = Clock()
    ctl = Control(PORT, clock=clock)
    ctl.seen("claude-ai", "1.0")
    ctl.seen("dos-win-mcp-cli", "0.3.0")
    ctl.seen("dos-win-mcp-attach", "0.3.0")
    clock.now += 100
    ctl.seen("codex-mcp-client", "2.0", call=True)
    sessions = ctl.sessions()
    assert [entry["client"] for entry in sessions] == ["codex-mcp-client", "claude-ai"]
    assert sessions[0]["last_call_at"] == clock.now and sessions[1]["last_call_at"] is None
    clock.now += 250
    assert [entry["client"] for entry in ctl.sessions()] == ["codex-mcp-client"]


def test_a_heartbeat_keeps_an_idle_app_connected_by_connected_at(state):
    # The clients package takes the later of connected_at and last_call_at as "last seen".
    clock = Clock()
    ctl = Control(PORT, clock=clock)
    ctl.seen("claude-ai", "1.0")
    first = clock.now
    clock.now += 280
    ctl.seen("claude-ai", "1.0")  # attach's ping
    clock.now += 280
    (entry,) = ctl.sessions()
    assert entry["connected_at"] == first + 280 and entry["last_call_at"] is None
    assert clock.now - max(entry["connected_at"], entry["last_call_at"] or 0) < control.PRESENCE_SECONDS


# HTTP

def test_status_has_the_contract_fields(state):
    ctl = Control(PORT)
    response = client_for(ctl).get("/control/v1/status", headers=auth(ctl))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"ok", "version", "port", "pid", "started_at", "paused", "elevated", "user", "sessions",
                         "current", "recording"}
    assert body["ok"] is True and body["version"] == __version__ and body["port"] == PORT


@pytest.mark.parametrize("headers, status, code", [
    ({}, 401, "unauthorized"),
    ({"Authorization": "Bearer wrong"}, 401, "unauthorized"),
    ({"Authorization": "Basic x"}, 401, "unauthorized"),
    ({"Origin": "http://127.0.0.1:8765", "AUTH": True}, 403, "origin_refused"),
    ({"Origin": "null", "AUTH": True}, 403, "origin_refused"),
    ({"Host": "evil.example:8765", "AUTH": True}, 403, "host_refused"),
    ({"Host": "127.0.0.1:9999", "AUTH": True}, 403, "host_refused"),
])
def test_requests_without_the_token_or_from_a_web_page_are_refused(state, headers, status, code):
    ctl = Control(PORT)
    if headers.pop("AUTH", False):
        headers["Authorization"] = f"Bearer {ctl.token}"
    response = client_for(ctl).get("/control/v1/status", headers=headers)
    assert response.status_code == status
    assert response.json() == {"ok": False, "error": code, "message": response.json()["message"]}


def test_localhost_is_accepted_as_well_as_127_0_0_1(state):
    ctl = Control(PORT)
    response = client_for(ctl).get("/control/v1/status", headers=auth(ctl, Host=f"localhost:{PORT}"))
    assert response.status_code == 200


def test_unknown_commands_wrong_methods_and_bad_queries_get_json_errors(state):
    ctl = Control(PORT)
    http = client_for(ctl)
    assert http.get("/control/v1/nothing", headers=auth(ctl)).json()["error"] == "not_found"
    wrong = http.get("/control/v1/pause", headers=auth(ctl))
    assert (wrong.status_code, wrong.json()["error"]) == (405, "method_not_allowed")
    assert http.post("/control/v1/status", headers=auth(ctl)).status_code == 405
    for query in ("after=x", "after=-1", "limit=0", "limit=201"):
        bad = http.get(f"/control/v1/activity?{query}", headers=auth(ctl))
        assert (bad.status_code, bad.json()["error"]) == (400, "bad_request")


def test_pause_resume_cancel_and_shutdown(state):
    class Runtime:
        cancelled = 0
        running = False

        def cancel(self):
            if not self.running:
                return None
            self.cancelled += 1
            return "run-id"

    runtime = Runtime()
    ctl = Control(PORT, runtime)
    stopped = []
    ctl.shutdown = lambda: stopped.append(True)
    http = client_for(ctl)
    assert http.post("/control/v1/pause", headers=auth(ctl)).json() == {"ok": True, "paused": True}
    assert ctl.paused and http.get("/control/v1/status", headers=auth(ctl)).json()["paused"] is True
    assert http.post("/control/v1/resume", headers=auth(ctl)).json() == {"ok": True, "paused": False}
    assert http.post("/control/v1/cancel", headers=auth(ctl)).json() == {"ok": True, "cancelled": False, "seq": None}
    seq = ctl.begin("act", "claude-ai")
    runtime.running = True
    assert http.post("/control/v1/cancel", headers=auth(ctl)).json() == {"ok": True, "cancelled": True, "seq": seq}
    assert runtime.cancelled == 1
    assert http.post("/control/v1/shutdown", headers=auth(ctl)).json()["ok"] is True
    assert stopped == [True]


def test_the_token_file_is_written_for_the_port_and_removed_only_by_its_owner(state):
    ctl = Control(PORT)
    path = ctl.write_token()
    assert path == control.token_path(PORT) and path.read_text() == ctl.token
    other = Control(PORT)
    other.remove_token()  # A different token: leaves the file alone.
    assert path.exists()
    ctl.remove_token()
    assert not path.exists()


def test_the_control_client_reports_a_service_that_is_not_running(state):
    with pytest.raises(control.Unavailable):
        control.request(1, "status")


# The tools under control

class FakeRuntime:
    def __init__(self):
        self.calls = 0

    def execute(self, source, args, timeout_ms, run_id=None):
        self.calls += 1
        return {"run_id": "run", "state": "completed", "elapsed_ms": 5, "images": [], "unverified_effect": None,
                "data": [{"outcome": "observed", "window": {"ref": "w1", "title": "Untitled - Notepad"}}]}


def test_a_paused_service_refuses_tool_calls_without_running_them(state):
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    mcp = server.build_server(runtime, PORT, ctl)
    ctl.paused = True
    result = asyncio.run(mcp.call_tool("observe", {"window": "w1"}))
    assert result.is_error and "paused dos-win-mcp" in result.content[0].text
    assert runtime.calls == 0
    assert ctl.activity()["events"][-1]["summary"] == "look, refused while paused"
    ctl.paused = False
    result = asyncio.run(mcp.call_tool("observe", {"window": "w1"}))
    assert not result.is_error and runtime.calls == 1
    event = ctl.activity()["events"][-1]
    assert (event["tool"], event["summary"], event["ok"], event["client"]) == (
        "observe", 'look, window "Untitled - Notepad"', True, "unknown")


def test_the_client_of_a_call_comes_from_the_relay_stamp(state):
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    mcp = server.build_server(runtime, PORT, ctl)

    class Ctx:
        method = "tools/call"
        params = {"name": "observe", "arguments": {}, "_meta": {control.CLIENT_META: {"name": "claude-ai",
                                                                                       "version": "1.5"}}}

    async def call(ctx):
        return await mcp.call_tool("observe", {})

    asyncio.run(mcp.middleware[-1](Ctx(), call))
    assert ctl.activity()["events"][-1]["client"] == "claude-ai"
    assert ctl.sessions()[0]["client_version"] == "1.5" and ctl.sessions()[0]["last_call_at"]


def test_the_handshake_reports_the_version():
    assert server.build_server(None).version == __version__
    tomllib = pytest.importorskip("tomllib")
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())
    assert project["project"]["version"] == __version__


def test_attach_passes_the_upstream_app_through_to_the_service():
    sent = []

    class Session:
        async def call_tool(self, name, arguments, meta=None):
            sent.append(("call", name, meta))

        async def send_ping(self, meta=None):
            sent.append(("ping", meta))

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def connect(port):
        yield Session()

    class Hello:
        method = "initialize"
        params = {"clientInfo": {"name": "claude-ai", "version": "1.2.3"}}

    async def main():
        relayed = server.build_server(None, 9876)
        async with relayed.settings.lifespan(relayed):
            await relayed.call_tool("observe", {})  # Before the handshake: nothing to pass on.

            async def done(ctx):
                return None

            await relayed.middleware[-1](Hello(), done)
            await asyncio.sleep(0.05)
            await relayed.call_tool("observe", {})

    with patch.object(server, "connect", connect):
        asyncio.run(main())
    stamp = {control.CLIENT_META: {"name": "claude-ai", "version": "1.2.3"}}
    assert sent == [("call", "observe", None), ("ping", stamp), ("call", "observe", stamp)]


def test_attach_learns_the_app_from_a_request_when_there_is_no_handshake():
    """MCP revision 2026-07-28 has no initialize: OpenCode names itself in every request's _meta."""
    sent = []

    class Session:
        async def call_tool(self, name, arguments, meta=None):
            sent.append(("call", name, meta))

        async def send_ping(self, meta=None):
            sent.append(("ping", meta))

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def connect(port):
        yield Session()

    def request(method, name, version):
        class Request:
            params = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                                server.ENVELOPE_CLIENT: {"name": name, "version": version}}}

        Request.method = method
        return Request()

    async def main():
        relayed = server.build_server(None, 9876)
        async with relayed.settings.lifespan(relayed):
            async def done(ctx):
                return None

            await relayed.middleware[-1](request("server/discover", "opencode", "2.4.2"), done)
            await relayed.middleware[-1](request("tools/list", "opencode", "2.4.2"), done)
            await asyncio.sleep(0.05)
            await relayed.call_tool("observe", {})

    with patch.object(server, "connect", connect):
        asyncio.run(main())
    stamp = {control.CLIENT_META: {"name": "opencode", "version": "2.4.2"}}
    assert sent == [("ping", stamp), ("call", "observe", stamp)]


def test_the_service_names_an_app_by_its_request_envelope_but_the_relay_stamp_wins(state):
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    mcp = server.build_server(runtime, PORT, ctl)
    envelope = {server.ENVELOPE_CLIENT: {"name": "opencode", "version": "2.4.2"}}

    class Direct:  # An app that speaks the 2026-07-28 revision straight to /mcp.
        method = "tools/list"
        params = {"_meta": envelope}

    class Relayed:  # The relay's own request, stamped with the app behind it.
        method = "tools/call"
        params = {"name": "observe", "arguments": {}, "_meta": {
            server.ENVELOPE_CLIENT: {"name": "dos-win-mcp-attach", "version": "0"},
            control.CLIENT_META: {"name": "claude-ai", "version": "1.5"}}}

    async def nothing(ctx):
        return None

    async def call(ctx):
        return await mcp.call_tool("observe", {})

    asyncio.run(mcp.middleware[-1](Direct(), nothing))
    assert [(entry["client"], entry["client_version"]) for entry in ctl.sessions()] == [("opencode", "2.4.2")]
    asyncio.run(mcp.middleware[-1](Relayed(), call))
    assert ctl.activity()["events"][-1]["client"] == "claude-ai"
    assert {entry["client"] for entry in ctl.sessions()} == {"opencode", "claude-ai"}


def test_an_app_that_speaks_revision_2026_07_28_to_mcp_is_named_without_a_handshake(state):
    """Through the SDK itself: no initialize, the app's name in every request's _meta."""
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    app = server.http_app(server.build_server(runtime, PORT, ctl))
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            server.ENVELOPE_CLIENT: {"name": "opencode", "version": "2.9.9"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "MCP-Protocol-Version": "2026-07-28"}

    def post(http, method, **params):
        named = {"Mcp-Name": params["name"]} if "name" in params else {}
        answer = http.post("/mcp", headers={**headers, "Mcp-Method": method, **named}, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": {**params, "_meta": meta}})
        assert answer.status_code == 200, answer.text
        return answer.json()["result"]

    with TestClient(app, base_url=BASE) as http:
        assert "2026-07-28" in post(http, "server/discover")["supportedVersions"]
        assert [(entry["client"], entry["client_version"], entry["last_call_at"]) for entry in ctl.sessions()] == [
            ("opencode", "2.9.9", None)]
        post(http, "tools/call", name="observe", arguments={})
    assert ctl.activity()["events"][-1]["client"] == "opencode"
    assert ctl.sessions()[0]["last_call_at"]


def test_without_the_sdks_middleware_the_service_starts_and_records_unknown(state, monkeypatch, capsys):
    """The SDK marks MCPServer.middleware provisional: if it goes or changes shape, nothing else breaks."""

    class NoMiddleware(server.MCPServer):
        @property
        def middleware(self):
            raise AttributeError("middleware")

    monkeypatch.setattr(server, "MCPServer", NoMiddleware)
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    mcp = server.build_server(runtime, PORT, ctl)
    result = asyncio.run(mcp.call_tool("observe", {"window": "w1"}))
    assert not result.is_error and runtime.calls == 1
    assert ctl.activity()["events"][-1]["client"] == "unknown"
    assert "no usable middleware chain" in capsys.readouterr().err
    relayed = server.build_server(None, PORT)  # The relay builds too.
    assert relayed.name == "dos-win-mcp"


def test_a_request_of_an_unexpected_shape_is_passed_on_and_recorded_as_unknown(state, capsys):
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    mcp = server.build_server(runtime, PORT, ctl)

    class Odd:  # No method, no params: what a changed SDK might hand over.
        pass

    async def call(ctx, *more, **extra):
        assert more == ("extra",) and extra == {"flag": True}
        return await mcp.call_tool("observe", {})

    asyncio.run(mcp.middleware[-1](Odd(), call, "extra", flag=True))
    assert ctl.activity()["events"][-1]["client"] == "unknown"
    assert "recorded as 'unknown'" in capsys.readouterr().err


def test_attach_still_relays_when_the_sdk_takes_no_meta(capsys):
    sent = []

    class Session:  # An SDK whose session methods have no `meta`.
        async def call_tool(self, name, arguments):
            sent.append(("call", name))

        async def send_ping(self):
            sent.append(("ping",))

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def connect(port):
        yield Session()

    class Hello:
        method = "initialize"
        params = {"clientInfo": {"name": "claude-ai", "version": "1.2.3"}}

    async def main():
        relayed = server.build_server(None, 9876)
        async with relayed.settings.lifespan(relayed):
            async def done(ctx):
                return None

            await relayed.middleware[-1](Hello(), done)
            await asyncio.sleep(0.05)
            await relayed.call_tool("observe", {})
            await relayed.call_tool("observe", {})

    with patch.object(server, "connect", connect):
        asyncio.run(main())
    assert sent == [("ping",), ("call", "observe"), ("call", "observe")]
    assert capsys.readouterr().err.count("does not take 'meta'") == 1


def test_mcp_answers_through_a_tunnel_on_another_port_but_control_does_not(state):
    """Other projects and the benchmark reach /mcp through e.g. local 28765 -> guest 8765."""
    runtime = FakeRuntime()
    ctl = Control(PORT, runtime)
    app = server.http_app(server.build_server(runtime, PORT, ctl))
    hello = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "tunnel", "version": "1"}}}
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    with TestClient(app, base_url="http://127.0.0.1:28765") as http:
        for host in ("127.0.0.1:28765", "localhost:28765", f"127.0.0.1:{PORT}"):
            answer = http.post("/mcp", json=hello, headers={**headers, "Host": host})
            assert answer.status_code == 200, (host, answer.text)
            assert answer.json()["result"]["serverInfo"]["name"] == "dos-win-mcp"
        refused = http.get("/control/v1/status", headers=auth(ctl, Host="127.0.0.1:28765"))
        assert (refused.status_code, refused.json()["error"]) == (403, "host_refused")
        own = http.get("/control/v1/status", headers=auth(ctl, Host=f"127.0.0.1:{PORT}"))
        assert own.status_code == 200 and own.json()["port"] == PORT
        # Another host name is still refused on /mcp, as before.
        other = http.post("/mcp", json=hello, headers={**headers, "Host": "attacker.test:28765"})
        assert other.status_code >= 400


def test_status_reports_an_active_recording(state, tmp_path):
    from dos_win_mcp.runtime import Runtime

    runtime = Runtime(check_desktop=False)
    try:
        ctl = Control(PORT, runtime)
        assert ctl.status()["recording"] is False
        folder = runtime.path.parent / "recordings" / "abc"
        folder.mkdir(parents=True)
        (folder / "status.json").write_text(json.dumps({"state": "recording"}))
        assert ctl.status()["recording"] is True
    finally:
        runtime.close()


def test_a_real_relay_on_stdio_names_the_app_to_a_real_service(state):
    """The whole path OpenCode uses: a relay process on stdio in front of the service over HTTP.

    Nothing is stubbed between them. Revision 2026-07-28 first, as OpenCode speaks it (no initialize,
    the name in every request), then the older handshake, as Claude speaks it.
    """
    import os
    import socket
    import subprocess
    import sys
    import threading
    import time

    import uvicorn

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    runtime = FakeRuntime()
    ctl = Control(port, runtime)
    service = uvicorn.Server(uvicorn.Config(server.http_app(server.build_server(runtime, port, ctl)),
                                            host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=service.run, daemon=True)
    thread.start()
    source = str(Path(server.__file__).parents[1])
    envelope = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {},
                server.ENVELOPE_CLIENT: {"name": "opencode", "version": "2.9.9"}}

    def relay(messages):
        """Each request's reply, from a relay started for these messages alone."""
        process = subprocess.Popen(
            [sys.executable, "-B", "-c",
             (f"import sys; sys.path.insert(0, {source!r}); from dos_win_mcp import server; "
              f"server.build_server(None, {port}).run('stdio')")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=dict(os.environ))
        try:
            replies = []
            for message in messages:
                process.stdin.write(json.dumps(message) + "\n")
                process.stdin.flush()
                if "id" in message:
                    replies.append(json.loads(process.stdout.readline()))
            return replies
        finally:
            process.stdin.close()
            process.wait(timeout=20)

    def request(number, method, **params):
        return {"jsonrpc": "2.0", "id": number, "method": method, "params": params}

    try:
        for _ in range(200):
            if service.started:
                break
            time.sleep(0.05)
        assert service.started
        replies = relay([request(1, "server/discover", _meta=envelope), request(2, "tools/list", _meta=envelope),
                         request(3, "tools/call", name="observe", arguments={}, _meta=envelope)])
        assert all("result" in reply for reply in replies), replies
        assert "2026-07-28" in replies[0]["result"]["supportedVersions"]
        assert "observe" in [tool["name"] for tool in replies[1]["result"]["tools"]]
        assert [(entry["client"], entry["client_version"], bool(entry["last_call_at"])) for entry in ctl.sessions()] == [
            ("opencode", "2.9.9", True)]
        assert [event["client"] for event in ctl.activity()["events"]] == ["opencode"]

        replies = relay([
            request(0, "initialize", protocolVersion="2025-06-18", capabilities={},
                    clientInfo={"name": "claude-ai", "version": "1.5"}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            request(1, "tools/call", name="observe", arguments={})])
        assert all("result" in reply for reply in replies), replies
        assert ctl.activity()["events"][-1]["client"] == "claude-ai"
        assert {entry["client"] for entry in ctl.sessions()} == {"opencode", "claude-ai"}
        assert runtime.calls == 2
    finally:
        service.should_exit = True
        thread.join(timeout=20)
