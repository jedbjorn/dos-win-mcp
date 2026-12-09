using System.Reflection;
using System.Xml.Linq;
using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Menu;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.State;
using DosWinMcp.Tray.Theming;

namespace DosWinMcp.Tray.Tests;

public class AgentRulesTests
{
    [Fact]
    public void States()
    {
        Assert.Equal(AgentState.NotInstalled, AgentRules.StateOf(FakeBackend.Client("codex-cli", "Codex", installed: false)));
        Assert.Equal(AgentState.NotConnected, AgentRules.StateOf(FakeBackend.Client("claude-desktop", "Claude Desktop")));
        Assert.Equal(AgentState.ConnectsAfterRestart, AgentRules.StateOf(FakeBackend.Client("claude-desktop", "Claude Desktop", registered: true)));
        Assert.Equal(AgentState.Connected, AgentRules.StateOf(FakeBackend.Client("claude-desktop", "Claude Desktop", registered: true, connected: true)));
        Assert.Equal(AgentState.Manual, AgentRules.StateOf(FakeBackend.Client("other", "Other apps", installed: false)));
    }

    [Fact]
    public void Buttons()
    {
        var fresh = FakeBackend.Client("claude-code", "Claude Code");
        Assert.True(AgentRules.CanConnect(fresh));
        Assert.False(AgentRules.CanDisconnect(fresh));
        var done = fresh with { Registered = true };
        Assert.False(AgentRules.CanConnect(done));
        Assert.True(AgentRules.CanDisconnect(done));
        Assert.False(AgentRules.CanConnect(fresh with { Installed = false }));
        var other = FakeBackend.Client("other", "Other apps", snippet: "{}");
        Assert.False(AgentRules.CanConnect(other));
        Assert.True(AgentRules.CanCopySettings(other));
        Assert.False(AgentRules.CanCopySettings(fresh));
    }

    [Fact]
    public void The_restart_hint_follows_the_backend()
    {
        var c = FakeBackend.Client("claude-desktop", "Claude Desktop", registered: true, hint: "Quit Claude fully and open it again.");
        Assert.EndsWith("Quit Claude fully and open it again.", AgentRules.Hint(c));
        Assert.Contains("Claude Desktop", AgentRules.Hint(c));
    }

    [Fact]
    public void An_app_that_loads_the_change_while_it_runs_is_not_said_to_need_a_restart()
    {
        const string hint = "OpenCode loads the change by itself within a few seconds. If it does not, type /reload in OpenCode.";
        var c = FakeBackend.Client("opencode-desktop", "OpenCode Desktop", registered: true, hint: hint, needsRestart: false);
        Assert.Equal(AgentState.ConnectsWhenOpen, AgentRules.StateOf(c));
        var text = AgentRules.StateText(AgentRules.StateOf(c)) + " " + AgentRules.Hint(c);
        Assert.DoesNotContain("after restart", text, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("next time it starts", text, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("without a restart", text);
        Assert.EndsWith(hint, AgentRules.Hint(c));
        Assert.True(AgentRules.CanDisconnect(c));
        Assert.Equal(AgentState.Connected, AgentRules.StateOf(c with { Connected = true }));
        // Every other app, and a backend from before the field existed, reads as it did.
        Assert.Equal(AgentState.ConnectsAfterRestart, AgentRules.StateOf(c with { NeedsRestart = true }));
    }

    [Fact]
    public void An_app_too_old_to_connect_gets_the_reason_and_no_Connect_button()
    {
        const string why = "OpenCode Desktop 1.14.3 is installed. dos-win-mcp works with OpenCode Desktop 2 and later. Update OpenCode, then connect.";
        var old = FakeBackend.Client("opencode-desktop", "OpenCode Desktop", detail: why, needsRestart: false, canConnect: false);
        Assert.Equal(AgentState.NotConnected, AgentRules.StateOf(old));
        Assert.False(AgentRules.CanConnect(old));
        Assert.False(AgentRules.CanDisconnect(old));
        Assert.Equal(why, AgentRules.Hint(old));
        Assert.DoesNotContain("Connect it", AgentRules.Hint(old with { Detail = "" }));
        Assert.Contains("OpenCode Desktop", AgentRules.Hint(old with { Detail = "" }));
        // The same app once it is updated.
        var current = old with { CanConnect = true, Detail = "" };
        Assert.True(AgentRules.CanConnect(current));
        Assert.Contains("Connect it", AgentRules.Hint(current));
    }

    [Fact]
    public void Computer_use()
    {
        Assert.True(AgentRules.ShowsComputerUse(FakeBackend.Client("claude-desktop", "Claude Desktop")));
        Assert.False(AgentRules.ShowsComputerUse(FakeBackend.Client("claude-desktop", "Claude Desktop", installed: false)));
        Assert.True(AgentRules.ShowsComputerUse(FakeBackend.Client("chatgpt-desktop", "ChatGPT", computerUse: ComputerUseState.On)));
        Assert.False(AgentRules.ShowsComputerUse(FakeBackend.Client("codex-cli", "Codex")));
        // Claude Code reports off on Windows and refuses "on": no line.
        Assert.False(AgentRules.ShowsComputerUse(FakeBackend.Client("claude-code", "Claude Code", computerUse: ComputerUseState.Off)));
        // OpenCode Desktop has no computer use of its own: no line, so no switch.
        Assert.False(AgentRules.ShowsComputerUse(FakeBackend.Client("opencode-desktop", "OpenCode Desktop", computerUse: ComputerUseState.Off)));
        Assert.Equal(ComputerUseAction.Off, AgentRules.ComputerUseButton(ComputerUseState.On));
        Assert.Equal(ComputerUseAction.On, AgentRules.ComputerUseButton(ComputerUseState.Off));
        Assert.Equal(ComputerUseAction.Status, AgentRules.ComputerUseButton(ComputerUseState.Unknown));
    }

    [Fact]
    public void Other_is_listed_last()
    {
        var list = AgentRules.Ordered([FakeBackend.Client("other", "Other"), FakeBackend.Client("claude-desktop", "C"), FakeBackend.Client("codex-cli", "X")]);
        Assert.Equal(["claude-desktop", "codex-cli", "other"], list.Select(c => c.Id));
    }

    [Fact]
    public void First_run_opens_on_agents_only_for_a_user_install_with_nothing_set_up()
    {
        IReadOnlyList<ClientInfo> none = [FakeBackend.Client("claude-desktop", "C")];
        IReadOnlyList<ClientInfo> one = [FakeBackend.Client("claude-desktop", "C", registered: true)];
        Assert.True(AgentRules.OpenOnAgents(true, "user", none));
        Assert.False(AgentRules.OpenOnAgents(false, "user", none));
        Assert.False(AgentRules.OpenOnAgents(true, "quiet", none));
        // A pip install reports no mode: user mode.
        Assert.True(AgentRules.OpenOnAgents(true, null, none));
        Assert.True(AgentRules.OpenOnAgents(true, "", none));
        Assert.False(AgentRules.OpenOnAgents(true, "user", one));
        Assert.False(AgentRules.OpenOnAgents(true, "user", null));
    }

    [Theory]
    [InlineData("claude-ai", "Claude Desktop")]
    [InlineData("claude-code", "Claude Code")]
    [InlineData("codex-mcp-client", "Codex")]
    [InlineData("codex_cli_rs", "Codex")]
    [InlineData("opencode", "OpenCode")]
    [InlineData("local-agent-mode-dos-win-mcp", "Claude Desktop")]
    [InlineData("unknown", "Direct connection")]
    [InlineData("my-agent", "my-agent")]
    public void Client_names(string client, string name) => Assert.Equal(name, AgentRules.ClientDisplayName(client));
}

public class AgentsModelTests
{
    [Fact]
    public async Task Refresh_connect_and_notes()
    {
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("claude-desktop", "Claude Desktop", hint: "Quit Claude fully and open it again."));
        var clock = new ManualClock(DateTimeOffset.UnixEpoch);
        var model = new AgentsModel(backend, clock);
        Assert.True(model.IsStale);
        await model.RefreshAsync();
        Assert.False(model.IsStale);
        Assert.Single(model.Clients!);

        var note = await model.ConnectAsync("claude-desktop", connect: true);
        Assert.True(note.Ok);
        Assert.Contains("clients connect claude-desktop", backend.Calls);
        Assert.True(model.Clients!.Single().Registered);
        Assert.Equal(note, model.NoteFor("claude-desktop"));

        clock.Advance(AgentsModel.Stale);
        Assert.True(model.IsStale);
    }

    [Fact]
    public async Task Connecting_an_app_that_needs_no_restart_does_not_ask_for_one()
    {
        const string hint = "OpenCode loads the change by itself within a few seconds. If it does not, type /reload in OpenCode.";
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("opencode-desktop", "OpenCode Desktop", hint: hint, needsRestart: false));
        backend.Clients.Add(FakeBackend.Client("claude-desktop", "Claude Desktop", hint: "Quit Claude fully and open it again."));
        var model = new AgentsModel(backend);
        await model.RefreshAsync();

        // Without a sentence from the CLI the tray writes its own, and adds nothing to it.
        var note = await model.ConnectAsync("opencode-desktop", connect: true);
        Assert.True(note.Ok);
        Assert.Equal(TrayStrings.Agent_ConnectedMessage("OpenCode Desktop"), note.Message);
        // With the CLI's sentence, which ends in the same words as the row's hint, the line is that sentence once.
        backend.ClientMessage = "Registered dos-win-mcp with OpenCode Desktop. " + hint;
        note = await model.ConnectAsync("opencode-desktop", connect: true);
        Assert.Equal(backend.ClientMessage, note.Message);
        Assert.DoesNotContain("restart", note.Message, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("Quit", note.Message, StringComparison.Ordinal);

        // An app that does need one is still told how.
        backend.ClientMessage = "";
        note = await model.ConnectAsync("claude-desktop", connect: true);
        Assert.EndsWith("Quit Claude fully and open it again.", note.Message);
    }

    [Fact]
    public async Task A_failed_list_keeps_the_error()
    {
        var backend = new FakeBackend { CliInstalled = false };
        var model = new AgentsModel(backend);
        await model.RefreshAsync();
        Assert.Null(model.Clients);
        Assert.Equal(BackendErrorKind.NotInstalled, model.Error!.Kind);
    }

    [Fact]
    public async Task Computer_use_manual_steps_reach_the_note()
    {
        var backend = new FakeBackend();
        backend.Clients.Add(FakeBackend.Client("claude-desktop", "Claude Desktop", computerUse: ComputerUseState.On));
        backend.ComputerUseAnswers["claude-desktop"] = new ComputerUseResult(ComputerUseState.On, true, ["Open Registry Editor as administrator."], "Needs an administrator.");
        var model = new AgentsModel(backend);
        await model.RefreshAsync();
        var note = await model.ComputerUseAsync("claude-desktop", ComputerUseAction.Off);
        Assert.Equal(["Open Registry Editor as administrator."], note.ManualSteps);
    }
}

public class TrayMenuModelTests
{
    private static TrayMenuEntry Item(IReadOnlyList<TrayMenuEntry> entries, TrayMenuCommand command) => entries.Single(e => e.Command == command);

    [Fact]
    public void Stopped_offers_start()
    {
        var e = TrayMenuModel.Entries(DisplayState.Stopped, live: false, paused: false, callInProgress: false, busy: false);
        Assert.True(Item(e, TrayMenuCommand.Open).IsDefault);
        Assert.True(Item(e, TrayMenuCommand.StartService).Enabled);
        Assert.DoesNotContain(e, x => x.Command == TrayMenuCommand.StopService);
        Assert.False(Item(e, TrayMenuCommand.PauseAgents).Enabled);
        Assert.False(Item(e, TrayMenuCommand.StopCurrentAction).Enabled);
        Assert.True(Item(e, TrayMenuCommand.Quit).Enabled);
    }

    [Fact]
    public void Running_with_a_call()
    {
        var e = TrayMenuModel.Entries(DisplayState.Active, live: true, paused: false, callInProgress: true, busy: false);
        Assert.True(Item(e, TrayMenuCommand.StopService).Enabled);
        Assert.True(Item(e, TrayMenuCommand.PauseAgents).Enabled);
        Assert.True(Item(e, TrayMenuCommand.StopCurrentAction).Enabled);
    }

    [Fact]
    public void Paused_offers_resume_and_busy_disables()
    {
        var e = TrayMenuModel.Entries(DisplayState.Paused, live: true, paused: true, callInProgress: false, busy: true);
        Assert.False(Item(e, TrayMenuCommand.ResumeAgents).Enabled);
        Assert.False(Item(e, TrayMenuCommand.StopService).Enabled);
        Assert.False(TrayMenuModel.Entries(DisplayState.NotInstalled, false, false, false, false).Single(x => x.Command == TrayMenuCommand.StartService).Enabled);
    }

    [Theory]
    [InlineData("_Open dos-win-mcp", "&Open dos-win-mcp")]
    [InlineData("Stop & quit", "Stop && quit")]
    [InlineData("a__b _c _d", "a_b &c _d")]
    public void Win32_text(string wpf, string win32) => Assert.Equal(win32, TrayMenuModel.Win32Text(wpf));

    [Fact]
    public void Chosen_only_returns_enabled_items()
    {
        var e = TrayMenuModel.Entries(DisplayState.Stopped, false, false, false, false);
        Assert.Equal(TrayMenuCommand.Quit, TrayMenuModel.Chosen(e, (int)TrayMenuCommand.Quit));
        Assert.Equal(TrayMenuCommand.None, TrayMenuModel.Chosen(e, (int)TrayMenuCommand.PauseAgents));
        Assert.Equal(TrayMenuCommand.None, TrayMenuModel.Chosen(e, 0));
        Assert.Equal(TrayMenuCommand.None, TrayMenuModel.Chosen(e, 999));
    }
}

public class SettingsTests
{
    [Fact]
    public void Round_trip()
    {
        var s = new TraySettings { Theme = TrayThemeChoice.Dark, FirstRunDone = true, Port = 9001 };
        Assert.Equal(s, TraySettings.Parse(s.ToJson()));
        Assert.Equal(9001, s.EffectivePort);
    }

    [Theory]
    [InlineData("")]
    [InlineData("not json")]
    [InlineData("""{"theme": 3, "port": "x"}""")]
    public void Bad_files_give_defaults(string text)
    {
        var s = TraySettings.Parse(text);
        Assert.Equal(TrayThemeChoice.System, s.Theme);
        Assert.False(s.FirstRunDone);
        Assert.Equal(8765, s.EffectivePort);
    }

    [Fact]
    public void Write_and_read()
    {
        var dir = Directory.CreateTempSubdirectory("tray-settings-");
        try
        {
            var path = Path.Combine(dir.FullName, "sub", "tray.json");
            Assert.Equal(new TraySettings(), TraySettings.Read(path));
            Assert.True(new TraySettings { Theme = TrayThemeChoice.Light }.Write(path));
            Assert.Equal(TrayThemeChoice.Light, TraySettings.Read(path).Theme);
            Assert.False(File.Exists(path + ".tmp"));
        }
        finally
        {
            dir.Delete(recursive: true);
        }
    }

    [Fact]
    public void Install_record()
    {
        Assert.Equal(new InstallRecord("user", "0.3.0", null), InstallRecord.Parse("""{"mode": "user", "version": "0.3.0"}"""));
        // What setup writes.
        var written = InstallRecord.Parse("""{"mode": "quiet", "version": "0.3.0", "app": "D:\\x", "port": 18765}""")!;
        Assert.Equal(@"D:\x\python\python.exe", written.Python);
        Assert.Equal(18765, written.Port);
        Assert.Null(InstallRecord.Parse("nope"));
    }

    [Fact]
    public void Port_comes_from_the_install_record_then_tray_json_then_the_default()
    {
        var record = new InstallRecord("user", "0.3.0", null, 18765);
        Assert.Equal(18765, InstallRecord.ResolvePort(record, new TraySettings { Port = 9001 }));
        Assert.Equal(9001, InstallRecord.ResolvePort(null, new TraySettings { Port = 9001 }));
        Assert.Equal(9001, InstallRecord.ResolvePort(record with { Port = null }, new TraySettings { Port = 9001 }));
        Assert.Equal(8765, InstallRecord.ResolvePort(null, new TraySettings()));
        Assert.Equal(8765, InstallRecord.ResolvePort(record with { Port = 70000 }, new TraySettings()));
    }

    [Theory]
    [InlineData(TrayThemeChoice.System, false, false, UiTheme.Dark)]
    [InlineData(TrayThemeChoice.System, true, false, UiTheme.Light)]
    [InlineData(TrayThemeChoice.System, null, false, UiTheme.Light)]
    [InlineData(TrayThemeChoice.Dark, true, false, UiTheme.Dark)]
    [InlineData(TrayThemeChoice.Dark, false, true, UiTheme.Light)]
    [InlineData(TrayThemeChoice.Light, false, false, UiTheme.Light)]
    public void Theme(TrayThemeChoice choice, bool? appsLight, bool highContrast, UiTheme expected) =>
        Assert.Equal(expected, TrayTheme.Resolve(choice, appsLight, highContrast));

    [Fact]
    public void Arguments()
    {
        Assert.True(TrayArguments.Parse(["--STARTUP"]).StartHidden);
        var other = TrayArguments.Parse(["", "--foo"]);
        Assert.False(other.StartHidden);
        Assert.Equal(["--foo"], other.Unknown);
    }

    [Fact]
    public void Elevation()
    {
        Assert.Equal(StartRefusal.None, TrayStartupToken.Check(1, false));
        Assert.Equal(StartRefusal.None, TrayStartupToken.Check(3, false));
        Assert.Equal(StartRefusal.Elevated, TrayStartupToken.Check(2, false));
        Assert.Equal(StartRefusal.System, TrayStartupToken.Check(1, true));
    }

    [Fact]
    public void Run_value()
    {
        const string exe = @"C:\Users\u\AppData\Local\Programs\dos-win-mcp\tray\dos-win-mcp-tray.exe";
        var data = TrayPaths.RunValueData(exe);
        Assert.Equal("\"" + exe + "\" --startup", data);
        Assert.True(TrayPaths.RunValueStarts(data, exe));
        Assert.True(TrayPaths.RunValueStarts(data.ToUpperInvariant(), exe));
        Assert.False(TrayPaths.RunValueStarts(@"""C:\other\dos-win-mcp-tray.exe"" --startup", exe));
        Assert.False(TrayPaths.RunValueStarts(null, exe));
    }

    [Fact]
    public void Names_carry_the_sid()
    {
        Assert.Equal(@"Local\dos-win-mcp.Tray.S-1-5-21-1", TrayPaths.MutexName("S-1-5-21-1"));
        Assert.Throws<ArgumentException>(() => TrayPaths.MutexName(@"S-1\..\x"));
    }
}

public class PaletteTests
{
    [Theory]
    [InlineData(UiTheme.Light)]
    [InlineData(UiTheme.Dark)]
    public void Every_contrast_requirement_holds(UiTheme theme)
    {
        var palette = UiPalette.For(theme);
        foreach (var r in UiPalette.Requirements)
        {
            var ratio = UiColor.ContrastRatio(palette[r.Foreground], palette[r.Background]);
            Assert.True(ratio >= r.Minimum, $"{theme} {r.Foreground} on {r.Background} ({r.Use}): {ratio:0.00} < {r.Minimum}");
        }
    }
}

public class StringsTests
{
    private static string ResxPath()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir is not null; dir = dir.Parent)
        {
            var candidate = Path.Combine(dir.FullName, "src", "DosWinMcp.Tray.Core", "Resources", "TrayStrings.resx");
            if (File.Exists(candidate)) return candidate;
        }
        throw new FileNotFoundException("TrayStrings.resx");
    }

    [Fact]
    public void Every_resx_string_has_an_accessor_and_every_accessor_a_string()
    {
        var keys = XDocument.Load(ResxPath()).Root!.Elements("data").Select(d => (string)d.Attribute("name")!).ToHashSet();
        var members = typeof(TrayStrings).GetMembers(BindingFlags.Public | BindingFlags.Static)
            .Where(m => m is PropertyInfo || (m is MethodInfo mi && !mi.IsSpecialName))
            .Select(m => m.Name)
            .Where(n => n is not ("Get" or "Equals" or "ReferenceEquals" or "ResourceManager" or "Culture"))
            .ToHashSet();
        Assert.Empty(keys.Except(members));
        Assert.Empty(members.Except(keys));
    }

    [Fact]
    public void Every_string_resolves()
    {
        foreach (var p in typeof(TrayStrings).GetProperties(BindingFlags.Public | BindingFlags.Static).Where(p => p.PropertyType == typeof(string)))
        {
            if (p.Name is "ResourceManager" or "Culture") continue;
            Assert.False(string.IsNullOrWhiteSpace((string?)p.GetValue(null)), p.Name);
        }
    }
}
