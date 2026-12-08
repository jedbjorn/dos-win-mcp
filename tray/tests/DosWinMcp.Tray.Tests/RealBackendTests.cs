using System.Net;
using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Tests;

/// <summary>What the real backends (service, control, clients) do beyond the contract's text.</summary>
public class RealBackendTests
{
    private static System.Text.Json.JsonElement Obj(string json) => BackendJson.ParseObject(json)!.Value;

    [Fact]
    public void Service_status_paused_detail_and_nulls()
    {
        var s = BackendJson.ServiceStatus(Obj("""
            {"ok": true, "state": "running", "port": 8765, "pid": 1, "version": null, "autostart": true, "elevated": false,
             "task": "t", "log": "l", "install_mode": null, "paused": true,
             "detail": "The service that runs is older than 0.3.0. Restart it to use this version."}
            """));
        Assert.True(s.Paused);
        Assert.Equal("", s.Version);
        Assert.Equal("", s.InstallMode);
        Assert.StartsWith("The service that runs is older", s.Detail);
    }

    [Fact]
    public void Autostart_reply()
    {
        var r = BackendJson.ServiceAction(Obj("""{"ok": true, "autostart": false, "task": "dos-win-mcp-S-1-8765", "changed": true}"""));
        Assert.False(r.Autostart);
        Assert.Null(r.Status);
    }

    [Fact]
    public void Sessions_read_last_seen()
    {
        var live = BackendJson.LiveStatus(Obj("""
            {"ok": true, "sessions": [
              {"client": "claude-ai", "client_version": "1.2.3", "connected_at": 100.0, "last_call_at": null, "last_seen": 100.0},
              {"client": "x", "connected_at": 50.0, "last_call_at": 70.0}]}
            """));
        Assert.Equal(0, live.Sessions[0].LastCallAt);
        Assert.Equal(100, live.Sessions[0].LastSeen);
        Assert.Equal(70, live.Sessions[1].LastSeen); // no last_seen: the later of the two
    }

    [Fact]
    public void Claude_Desktops_two_sessions_are_one_row()
    {
        var apps = AgentRules.ConnectedApps([
            new SessionInfo("claude-code", "2.1.0", 300, 0, 300),
            new SessionInfo("local-agent-mode-dos-win-mcp", "", 400, 390, 400),
            new SessionInfo("claude-ai", "0.14.10", 350, 200, 350),
            new SessionInfo("unknown", "", 100, 100, 100),
        ]);
        Assert.Equal(["Claude Desktop", "Claude Code", "Direct connection"], apps.Select(a => a.Name));
        Assert.Equal(new ConnectedApp("Claude Desktop", "0.14.10", 390, 400), apps[0]);
        Assert.Equal(0, apps[1].LastCallAt);
    }

    [Fact]
    public void Paused_from_the_cli_when_the_control_interface_cannot_be_asked()
    {
        var snapshot = new TraySnapshot(new ServiceStatus(ServiceState.Running, 8765, Paused: true),
            LiveError: new BackendError(BackendErrorKind.TokenUnreadable, "token_unreadable", "x"));
        Assert.Equal(DisplayState.Paused, snapshot.State);
    }

    [Fact]
    public void The_clis_detail_is_the_problem_shown()
    {
        var detail = "Another program uses port 8765.";
        var stopped = new TraySnapshot(new ServiceStatus(ServiceState.Stopped, 8765, Detail: detail),
            LiveError: new BackendError(BackendErrorKind.Unreachable, "unreachable", "x"));
        Assert.Equal(detail, StatusRules.Problem(stopped, 8765));
        var old = new TraySnapshot(new ServiceStatus(ServiceState.Running, 8765, Detail: "Older than 0.3.0."),
            LiveError: new BackendError(BackendErrorKind.TokenUnreadable, "token_unreadable", "x"));
        Assert.Equal("Older than 0.3.0.", StatusRules.Problem(old, 8765));
    }

    [Fact]
    public async Task Cancel_with_nothing_running_says_so()
    {
        var backend = new FakeBackend { State = ServiceState.Running };
        var model = new TrayModel(backend);
        await model.TickAsync(true, false);
        var outcome = await model.CancelCurrentAsync();
        Assert.True(outcome.Ok);
        Assert.Equal(TrayStrings.Action_NothingToStop, outcome.Message);

        backend.Current = new CurrentCall(4, "act", "claude-ai", 0);
        await model.TickAsync(true, false);
        Assert.Equal("", (await model.CancelCurrentAsync()).Message);
    }

    [Fact]
    public async Task Starting_shows_while_a_start_runs()
    {
        var backend = new FakeBackend { ServiceGate = new TaskCompletionSource() };
        var model = new TrayModel(backend);
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Stopped, model.State);
        var start = model.StartAsync();
        Assert.Equal(DisplayState.Starting, model.State);
        Assert.True(model.IsBusy);
        backend.ServiceGate.SetResult();
        Assert.True((await start).Ok);
        Assert.Equal(DisplayState.Running, model.State);
    }

    [Fact]
    public async Task A_start_timeout_leaves_the_service_starting()
    {
        var backend = new FakeBackend();
        var model = new TrayModel(backend);
        await model.TickAsync(true, false);
        backend.NextCliFailure = FakeBackend.CliFailure("""
            {"ok": false, "error": "start_timeout", "state": "starting", "port": 8765,
             "message": "The service did not answer within 60 seconds. It may still be starting."}
            """);
        var start = await model.StartAsync();
        Assert.False(start.Ok);
        Assert.StartsWith("The service did not answer", start.Message);
        // The tick after the start asks the CLI again (stopped in the fake); before that, the reply's state was used.
        Assert.Contains("service status", backend.Calls);
    }

    private sealed class Handler(Func<HttpRequestMessage, HttpResponseMessage> answer) : HttpMessageHandler
    {
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken) =>
            Task.FromResult(answer(request));
    }

    [Theory]
    [InlineData("""{"ok": true, "cancelled": true, "seq": 41}""", true)]
    [InlineData("""{"ok": true, "cancelled": false, "seq": null}""", false)]
    public async Task Cancel_reply(string body, bool cancelled)
    {
        var client = new ControlClient(new Handler(_ => new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent(body) }),
            _ => TokenRead.Of("t"));
        Assert.Equal(cancelled, (await client.PostAsync(8765, ControlAction.Cancel, CancellationToken.None)).Value);
        Assert.True((await client.PostAsync(8765, ControlAction.Pause, CancellationToken.None)).Value);
    }

    [Fact]
    public async Task The_token_is_read_again_after_the_service_stopped_answering()
    {
        var up = true;
        var reads = 0;
        var client = new ControlClient(new Handler(_ => up
                ? new HttpResponseMessage(HttpStatusCode.OK) { Content = new StringContent("""{"ok": true}""") }
                : throw new HttpRequestException("refused")),
            _ => TokenRead.Of("t" + ++reads));
        await client.StatusAsync(8765, CancellationToken.None);
        await client.StatusAsync(8765, CancellationToken.None);
        Assert.Equal(1, reads);
        up = false;
        await client.StatusAsync(8765, CancellationToken.None);
        up = true;
        await client.StatusAsync(8765, CancellationToken.None);
        Assert.Equal(2, reads);
        client.ForgetTokens();
        await client.StatusAsync(8765, CancellationToken.None);
        Assert.Equal(3, reads);
    }

    [Fact]
    public async Task Claude_Desktop_off_needs_admin_and_shows_the_steps()
    {
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("claude-desktop", "Claude Desktop", computerUse: ComputerUseState.On));
        backend.ComputerUseFailures["claude-desktop"] = FakeBackend.CliFailure("""
            {"ok": false, "error": "needs_admin", "state": "on", "needs_admin": true,
             "manual_steps": ["Open Registry Editor as an administrator.", "Set the policy value to 0."],
             "message": "Only an administrator can turn this off."}
            """);
        var model = new AgentsModel(backend);
        await model.RefreshAsync();
        var note = await model.ComputerUseAsync("claude-desktop", ComputerUseAction.Off);
        Assert.False(note.Ok);
        Assert.Equal("Only an administrator can turn this off.", note.Message);
        Assert.Equal(2, note.ManualSteps.Count);
    }

    [Fact]
    public async Task ChatGPT_off_is_done_with_steps_left_for_the_user()
    {
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("chatgpt-desktop", "ChatGPT", computerUse: ComputerUseState.On));
        backend.ComputerUseAnswers["chatgpt-desktop"] = new ComputerUseResult(ComputerUseState.Off, false, ["Quit ChatGPT and open it again."], "");
        var model = new AgentsModel(backend);
        await model.RefreshAsync();
        var note = await model.ComputerUseAsync("chatgpt-desktop", ComputerUseAction.Off);
        Assert.True(note.Ok);
        Assert.Equal(["Quit ChatGPT and open it again."], note.ManualSteps);
        Assert.Equal(ComputerUseState.Off, model.Clients!.Single().ComputerUse);
    }

    [Fact]
    public async Task A_failed_connect_brings_the_settings_to_paste()
    {
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("codex-cli", "Codex"));
        backend.ClientFailures["codex-cli"] = FakeBackend.CliFailure("""
            {"ok": false, "error": "unreadable_config", "restart_needed": false,
             "message": "Codex's settings file could not be read.",
             "client": {"id": "codex-cli", "name": "Codex", "installed": true, "registered": false, "connected": false,
                        "restart_hint": "", "computer_use": "unknown", "manual_snippet": "[mcp_servers.dos-win-mcp]", "detail": "config.toml: line 3"}}
            """);
        var model = new AgentsModel(backend);
        await model.RefreshAsync();
        var note = await model.ConnectAsync("codex-cli", connect: true);
        Assert.False(note.Ok);
        // The list is read again after the action; the fake's list has no snippet, so check the note and the call order.
        Assert.Equal("Codex's settings file could not be read.", note.Message);
        Assert.Equal(["clients list", "clients connect codex-cli", "clients list"], backend.Calls);
    }

    [Fact]
    public async Task The_failed_connects_row_is_used_until_the_list_is_read_again()
    {
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("codex-cli", "Codex"));
        backend.ClientFailures["codex-cli"] = FakeBackend.CliFailure("""
            {"ok": false, "error": "conflict", "message": "x",
             "client": {"id": "codex-cli", "name": "Codex", "installed": true, "manual_snippet": "[mcp_servers.dos-win-mcp]"}}
            """);
        var model = new AgentsModel(backend);
        await model.RefreshAsync();
        IReadOnlyList<ClientInfo>? seen = null;
        model.Changed += (_, _) => seen ??= model.NoteFor("codex-cli") is not null ? model.Clients : null;
        await model.ConnectAsync("codex-cli", connect: true);
        Assert.Equal("[mcp_servers.dos-win-mcp]", seen!.Single().ManualSnippet);
    }
}
