using DosWinMcp.Tray.Backend;

namespace DosWinMcp.Tray.Tests;

public class BackendJsonTests
{
    private static System.Text.Json.JsonElement Obj(string json) => BackendJson.ParseObject(json) ?? throw new Xunit.Sdk.XunitException("not an object");

    [Fact]
    public void ServiceStatus_reads_the_contract_example()
    {
        var s = BackendJson.ServiceStatus(Obj("""
            {"ok": true, "state": "running", "port": 8765, "pid": 1234,
             "version": "0.3.0", "autostart": true, "elevated": false,
             "task": "dos-win-mcp-S-1-5-21-1-8765", "log": "C:\\Users\\u\\AppData\\Local\\dos-win-mcp\\desktop-8765.log", "install_mode": "user"}
            """));
        Assert.Equal(ServiceState.Running, s.State);
        Assert.Equal(8765, s.Port);
        Assert.Equal(1234, s.Pid);
        Assert.Equal("0.3.0", s.Version);
        Assert.True(s.Autostart);
        Assert.False(s.Elevated);
        Assert.Equal(@"C:\Users\u\AppData\Local\dos-win-mcp\desktop-8765.log", s.Log);
        Assert.Equal("user", s.InstallMode);
    }

    [Theory]
    [InlineData("stopped", ServiceState.Stopped)]
    [InlineData("starting", ServiceState.Starting)]
    [InlineData("RUNNING", ServiceState.Running)]
    [InlineData("exploded", ServiceState.Unknown)]
    public void ServiceStatus_states(string text, ServiceState expected) =>
        Assert.Equal(expected, BackendJson.ServiceStatus(Obj($$"""{"ok": true, "state": "{{text}}"}""")).State);

    [Fact]
    public void Missing_or_mistyped_fields_get_defaults()
    {
        var s = BackendJson.ServiceStatus(Obj("""{"ok": true, "state": "stopped", "port": "eighty", "pid": null, "autostart": "yes"}"""));
        Assert.Equal(BackendJson.DefaultPort, s.Port);
        Assert.Null(s.Pid);
        Assert.Null(s.Autostart);
        Assert.Equal("", s.Version);
    }

    [Fact]
    public void LiveStatus_reads_sessions_and_current()
    {
        var live = BackendJson.LiveStatus(Obj("""
            {"ok": true, "version": "0.3.0", "port": 8765, "pid": 1234, "started_at": 1796700000.0,
             "paused": false, "elevated": true, "user": "MACHINE\\name",
             "sessions": [{"client": "claude-ai", "client_version": "1.2", "connected_at": 1.5, "last_call_at": 2.5}],
             "current": {"seq": 41, "tool": "act", "client": "claude-ai", "started_at": 3.0},
             "recording": true}
            """));
        Assert.True(live.Elevated);
        Assert.Equal(@"MACHINE\name", live.User);
        var session = Assert.Single(live.Sessions);
        Assert.Equal("claude-ai", session.Client);
        Assert.Equal(2.5, session.LastCallAt);
        Assert.Equal(new CurrentCall(41, "act", "claude-ai", 3.0), live.Current);
        Assert.True(live.Recording);
    }

    [Fact]
    public void LiveStatus_current_null_is_idle() =>
        Assert.Null(BackendJson.LiveStatus(Obj("""{"ok": true, "paused": true, "current": null, "sessions": []}""")).Current);

    [Fact]
    public void Activity_is_sorted_oldest_first()
    {
        var page = BackendJson.ActivityPage(Obj("""
            {"ok": true, "latest": 41, "events": [
              {"seq": 41, "time": 2.0, "client": "claude-ai", "tool": "act", "summary": "click", "duration_ms": 50, "ok": false},
              {"seq": 40, "time": 1.0, "client": "claude-ai", "tool": "observe", "summary": "window \"Untitled - Notepad\"", "duration_ms": 198, "ok": true}]}
            """));
        Assert.Equal(41, page.Latest);
        Assert.Equal([40L, 41L], page.Events.Select(e => e.Seq));
        Assert.Equal("window \"Untitled - Notepad\"", page.Events[0].Summary);
        Assert.False(page.Events[1].Ok);
        Assert.Equal(198, page.Events[0].DurationMs);
    }

    [Fact]
    public void Clients_list_reads_every_field()
    {
        var clients = BackendJson.ClientList(Obj("""
            {"ok": true, "clients": [
              {"id": "claude-desktop", "name": "Claude Desktop", "installed": true, "registered": true, "connected": false,
               "restart_hint": "Quit Claude fully (File > Exit) and open it again.", "computer_use": "on",
               "manual_snippet": "", "detail": ""},
              {"id": "other", "name": "Other apps", "installed": false, "registered": false, "connected": false,
               "restart_hint": "", "computer_use": "unknown", "manual_snippet": "{\"mcpServers\": {}}", "detail": ""},
              {"name": "no id is dropped"}]}
            """));
        Assert.Equal(2, clients.Count);
        Assert.Equal(ComputerUseState.On, clients[0].ComputerUse);
        Assert.StartsWith("Quit Claude", clients[0].RestartHint);
        Assert.Equal("{\"mcpServers\": {}}", clients[1].ManualSnippet);
    }

    [Fact]
    public void Client_fields_added_after_0_3_0_default_to_what_was_true_before()
    {
        var before = BackendJson.Client(Obj("""{"id": "claude-desktop", "installed": true}"""));
        Assert.True(before.NeedsRestart && before.CanConnect);
        var now = BackendJson.Client(Obj("""{"id": "opencode-desktop", "installed": true, "needs_restart": false, "can_connect": false, "detail": "Too old."}"""));
        Assert.False(now.NeedsRestart);
        Assert.False(now.CanConnect);
        Assert.Equal("Too old.", now.Detail);
    }

    [Fact]
    public void Client_name_falls_back_to_id() =>
        Assert.Equal("codex-cli", BackendJson.Client(Obj("""{"id": "codex-cli"}""")).Name);

    [Fact]
    public void ComputerUse_result_reads_steps()
    {
        var r = BackendJson.ComputerUseResult(Obj("""
            {"ok": true, "state": "on", "needs_admin": true, "manual_steps": ["Open Registry Editor as administrator.", "", 3]}
            """));
        Assert.Equal(ComputerUseState.On, r.State);
        Assert.True(r.NeedsAdmin);
        Assert.Equal(["Open Registry Editor as administrator."], r.ManualSteps);
    }

    [Fact]
    public void ClientAction_reads_restart_needed()
    {
        var r = BackendJson.ClientAction(Obj("""
            {"ok": true, "client": {"id": "claude-desktop", "name": "Claude Desktop", "registered": true}, "message": "Done.", "restart_needed": true}
            """));
        Assert.True(r.RestartNeeded);
        Assert.Equal("Done.", r.Message);
        Assert.True(r.Client!.Registered);
    }

    [Fact]
    public void ClientAction_for_OpenCode_asks_for_no_restart()
    {
        // What "clients connect opencode-desktop --json" prints: the two fields agree.
        var r = BackendJson.ClientAction(Obj("""
            {"ok": true, "client": {"id": "opencode-desktop", "name": "OpenCode Desktop", "installed": true, "registered": true,
              "connected": false, "restart_hint": "OpenCode loads the change by itself within a few seconds. If it does not, type /reload in OpenCode.",
              "computer_use": "off", "manual_snippet": "", "detail": "", "needs_restart": false, "can_connect": true},
             "message": "Registered dos-win-mcp with OpenCode Desktop. OpenCode loads the change by itself within a few seconds. If it does not, type /reload in OpenCode.",
             "restart_needed": false}
            """));
        Assert.False(r.RestartNeeded);
        Assert.False(r.Client!.NeedsRestart);
    }

    [Fact]
    public void ServiceAction_with_and_without_status()
    {
        var withStatus = BackendJson.ServiceAction(Obj("""{"ok": true, "state": "running", "port": 8765}"""));
        Assert.Equal(ServiceState.Running, withStatus.Status!.State);
        var autostart = BackendJson.ServiceAction(Obj("""{"ok": true, "autostart": "on"}"""));
        Assert.Null(autostart.Status);
        Assert.True(autostart.Autostart);
    }

    [Fact]
    public void Error_shape()
    {
        var o = Obj("""{"ok": false, "error": "not_running", "message": "The service is not running."}""");
        Assert.False(BackendJson.IsOk(o));
        Assert.Equal(("not_running", "The service is not running."), BackendJson.ErrorOf(o));
    }

    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("usage: dos-win-mcp [-h] {serve,attach} ...")]
    [InlineData("[1, 2]")]
    [InlineData("\"text\"")]
    public void Not_an_object_is_null(string text) => Assert.Null(BackendJson.ParseObject(text));

    [Fact]
    public void A_stray_line_before_the_object_is_tolerated()
    {
        var o = BackendJson.ParseObject("Warning: something Python printed\r\n{\"ok\": true, \"state\": \"stopped\"}\r\n");
        Assert.NotNull(o);
        Assert.Equal(ServiceState.Stopped, BackendJson.ServiceStatus(o.Value).State);
    }
}
