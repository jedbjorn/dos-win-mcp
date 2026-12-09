using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Tests;

/// <summary>
/// The tray reads what the real dos-win-mcp 0.3.0 printed on Windows (Captured/*.json: the CLI's --json output and the
/// control interface's replies, after a quiet install; the user name, profile path and SID replaced).
/// </summary>
public class CapturedOutputTests
{
    private static System.Text.Json.JsonElement Captured(string name)
    {
        var text = File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "Captured", name));
        return BackendJson.ParseObject(text) ?? throw new InvalidDataException($"{name} is not one JSON object.");
    }

    [Fact]
    public void Service_status()
    {
        var o = Captured("service-status.json");
        Assert.True(BackendJson.IsOk(o));
        var s = BackendJson.ServiceStatus(o);
        Assert.Equal(ServiceState.Running, s.State);
        Assert.Equal(8765, s.Port);
        Assert.Equal("0.3.0", s.Version);
        Assert.True(s.Autostart);
        Assert.Equal("quiet", s.InstallMode);
        Assert.False(s.Paused);
        Assert.StartsWith("dos-win-mcp-S-1-5-21-", s.Task);
    }

    [Fact]
    public void Autostart_reply()
    {
        var r = BackendJson.ServiceAction(Captured("service-autostart.json"));
        Assert.True(r.Autostart);
        Assert.Null(r.Status);
    }

    [Fact]
    public void Clients_list()
    {
        var clients = BackendJson.ClientList(Captured("clients-list.json"));
        Assert.Equal(["claude-desktop", "claude-code", "chatgpt-desktop", "codex-cli", "opencode-desktop", "other"], clients.Select(c => c.Id));
        var claude = clients[0];
        Assert.True(claude.Installed && claude.Registered);
        Assert.Equal(ComputerUseState.Off, claude.ComputerUse);
        Assert.Contains("File > Exit", claude.RestartHint);
        Assert.Contains("Registered through ChatGPT Desktop", clients[3].Detail);
        var opencode = clients[4];
        Assert.True(opencode.Installed && opencode.Registered);
        Assert.Equal(ComputerUseState.Off, opencode.ComputerUse);
        Assert.Contains("/reload", opencode.RestartHint);
        Assert.False(opencode.NeedsRestart);
        Assert.Equal(AgentState.ConnectsWhenOpen, AgentRules.StateOf(opencode));
        Assert.True(claude.NeedsRestart && claude.CanConnect && opencode.CanConnect);
        Assert.Equal(AgentState.ConnectsAfterRestart, AgentRules.StateOf(claude));
        Assert.False(clients[5].CanConnect);
        Assert.False(AgentRules.ShowsComputerUse(opencode));
        Assert.Contains("\"attach\"", clients[5].ManualSnippet);
        Assert.Equal(ComputerUseState.Unknown, clients[5].ComputerUse);
    }

    [Fact]
    public void Computer_use_state()
    {
        var r = BackendJson.ComputerUseResult(Captured("clients-computer-use.json"));
        Assert.Equal(ComputerUseState.Off, r.State);
        Assert.False(r.NeedsAdmin);
        Assert.Empty(r.ManualSteps);
    }

    [Fact]
    public void A_usage_error_is_the_contracts_error_object()
    {
        var o = Captured("clients-usage-error.json");
        Assert.False(BackendJson.IsOk(o));
        var (code, message) = BackendJson.ErrorOf(o);
        Assert.Equal("usage", code);
        Assert.Contains("bogus", message);
    }

    [Fact]
    public void Control_status_and_activity()
    {
        var live = BackendJson.LiveStatus(Captured("control-status.json"));
        Assert.Equal("0.3.0", live.Version);
        Assert.Equal(@"MACHINE\name", live.User);
        Assert.Null(live.Current);
        Assert.Single(live.Sessions);
        Assert.True(live.Sessions[0].LastSeen >= live.Sessions[0].LastCallAt);

        var page = BackendJson.ActivityPage(Captured("control-activity.json"));
        Assert.Equal(4, page.Latest);
        Assert.Equal([1L, 2L, 3L, 4L], page.Events.Select(e => e.Seq));
        Assert.All(page.Events, e => Assert.True(e.Ok));
        Assert.Contains(page.Events, e => e.Tool == "execute_script" && e.Summary == "script");
    }
}
