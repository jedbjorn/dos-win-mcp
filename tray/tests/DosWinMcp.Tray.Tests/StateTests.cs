using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Tests;

public class StatusRulesTests
{
    private static readonly LiveStatus Live = new("0.3.0", 8765, 1, 0, false, false, "u", [], null, false);
    private static ServiceStatus Service(ServiceState state) => new(state, 8765);
    private static BackendError Err(BackendErrorKind kind) => new(kind, kind.ToString(), "message " + kind);

    [Fact]
    public void Nothing_yet_is_checking() => Assert.Equal(DisplayState.Checking, TraySnapshot.Initial.State);

    [Fact]
    public void Live_wins_over_the_cli()
    {
        Assert.Equal(DisplayState.Running, new TraySnapshot(Service(ServiceState.Stopped), Live: Live).State);
        Assert.Equal(DisplayState.Paused, new TraySnapshot(Live: Live with { Paused = true, Current = new CurrentCall(1, "act", "c", 0) }).State);
        Assert.Equal(DisplayState.Active, new TraySnapshot(Live: Live with { Current = new CurrentCall(1, "act", "c", 0) }).State);
        Assert.Equal(DisplayState.Active, new TraySnapshot(Live: Live, RecentlyActive: true).State);
    }

    [Theory]
    [InlineData(ServiceState.Running, DisplayState.Running)]
    [InlineData(ServiceState.Starting, DisplayState.Starting)]
    [InlineData(ServiceState.Stopped, DisplayState.Stopped)]
    [InlineData(ServiceState.Unknown, DisplayState.Unknown)]
    public void Without_live_the_cli_decides(ServiceState service, DisplayState expected) =>
        Assert.Equal(expected, new TraySnapshot(Service(service), LiveError: Err(BackendErrorKind.TokenUnreadable)).State);

    [Fact]
    public void Unknown_cli_state_and_nothing_answering_is_stopped() =>
        Assert.Equal(DisplayState.Stopped, new TraySnapshot(Service(ServiceState.Unknown), LiveError: Err(BackendErrorKind.Unreachable)).State);

    [Fact]
    public void Cli_errors()
    {
        Assert.Equal(DisplayState.NotInstalled, new TraySnapshot(ServiceError: Err(BackendErrorKind.NotInstalled)).State);
        Assert.Equal(DisplayState.Unknown, new TraySnapshot(ServiceError: Err(BackendErrorKind.Timeout)).State);
        // A failed check keeps the last answer that worked.
        Assert.Equal(DisplayState.Running, new TraySnapshot(Service(ServiceState.Running), Err(BackendErrorKind.Timeout)).State);
    }

    [Theory]
    [InlineData(DisplayState.Running, IconState.Running)]
    [InlineData(DisplayState.Active, IconState.Active)]
    [InlineData(DisplayState.Paused, IconState.Paused)]
    [InlineData(DisplayState.Stopped, IconState.Stopped)]
    [InlineData(DisplayState.Starting, IconState.Stopped)]
    [InlineData(DisplayState.NotInstalled, IconState.Stopped)]
    [InlineData(DisplayState.Unknown, IconState.Stopped)]
    [InlineData(DisplayState.Checking, IconState.Stopped)]
    public void Icons(DisplayState state, IconState icon) => Assert.Equal(icon, StatusRules.IconOf(state));

    [Fact]
    public void Every_state_has_words_and_a_short_tooltip()
    {
        foreach (var state in Enum.GetValues<DisplayState>())
        {
            Assert.NotEmpty(StatusRules.Headline(state));
            Assert.NotEmpty(StatusRules.Explanation(state));
            Assert.InRange(StatusRules.Tooltip(state).Length, 1, 127);
            Assert.StartsWith("dos-win-mcp", StatusRules.Tooltip(state));
        }
    }

    [Fact]
    public void Problems()
    {
        var running = Service(ServiceState.Running);
        Assert.Equal(TrayStrings.Problem_TokenUnreadable, StatusRules.Problem(new TraySnapshot(running, LiveError: Err(BackendErrorKind.TokenUnreadable)), 8765));
        Assert.Equal(TrayStrings.Problem_TokenRefused, StatusRules.Problem(new TraySnapshot(running, LiveError: Err(BackendErrorKind.Unauthorized)), 8765));
        Assert.Contains("8765", StatusRules.Problem(new TraySnapshot(running, LiveError: Err(BackendErrorKind.Unreachable)), 8765));
        Assert.Null(StatusRules.Problem(new TraySnapshot(running, Live: Live), 8765));
        Assert.Null(StatusRules.Problem(new TraySnapshot(Service(ServiceState.Stopped), LiveError: Err(BackendErrorKind.Unreachable)), 8765));
        Assert.Equal("message Timeout", StatusRules.Problem(new TraySnapshot(ServiceError: Err(BackendErrorKind.Timeout)), 8765));
        // Not installed is the headline's job, not a banner's.
        Assert.Null(StatusRules.Problem(new TraySnapshot(ServiceError: Err(BackendErrorKind.NotInstalled)), 8765));
    }

    [Fact]
    public void Start_and_stop_offers()
    {
        Assert.True(StatusRules.CanStart(DisplayState.Stopped));
        Assert.True(StatusRules.CanStart(DisplayState.Unknown));
        Assert.False(StatusRules.CanStart(DisplayState.NotInstalled));
        Assert.False(StatusRules.CanStart(DisplayState.Checking));
        Assert.True(StatusRules.IsUp(DisplayState.Paused));
        Assert.True(StatusRules.IsUp(DisplayState.Starting));
        Assert.False(StatusRules.IsUp(DisplayState.Stopped));
    }
}

public class PollPlannerTests
{
    private static readonly DateTimeOffset T0 = new(2026, 12, 8, 12, 0, 0, TimeSpan.Zero);

    private static PollPlan Plan(bool visible, double? secondsSinceCheck, bool failed = false, bool live = false, bool requested = false, bool activity = false) =>
        PollPlanner.Plan(new PollInputs(visible, T0, secondsSinceCheck is { } s ? T0.AddSeconds(-s) : null, failed, live, requested, activity));

    [Fact]
    public void Tick_interval_values()
    {
        Assert.Equal(TimeSpan.FromSeconds(1), PollPlanner.TickInterval(true));
        Assert.Equal(TimeSpan.FromSeconds(5), PollPlanner.TickInterval(false));
    }

    [Fact]
    public void The_first_tick_and_a_request_ask_the_cli()
    {
        Assert.True(Plan(false, null).CheckService);
        Assert.True(Plan(false, 0.5, live: true, requested: true).CheckService);
    }

    [Fact]
    public void Live_answers_make_the_cli_rare()
    {
        Assert.False(Plan(true, 30, live: true).CheckService);
        Assert.True(Plan(true, 61, live: true).CheckService);
        Assert.False(Plan(false, 200, live: true).CheckService);
        Assert.True(Plan(false, 301, live: true).CheckService);
    }

    [Fact]
    public void Nothing_answering_watches_for_the_service()
    {
        Assert.False(Plan(true, 4).CheckService);
        Assert.True(Plan(true, 5).CheckService);
        Assert.False(Plan(false, 29).CheckService);
        Assert.True(Plan(false, 30).CheckService);
    }

    [Fact]
    public void A_broken_cli_is_retried_slowly()
    {
        Assert.False(Plan(true, 29, failed: true).CheckService);
        Assert.True(Plan(true, 30, failed: true).CheckService);
        Assert.False(Plan(false, 119, failed: true).CheckService);
        Assert.True(Plan(false, 120, failed: true).CheckService);
    }

    [Fact]
    public void Live_every_tick_activity_only_when_shown()
    {
        Assert.True(Plan(false, 1).CheckLive);
        Assert.False(Plan(false, 1, activity: true).FetchActivity);
        Assert.False(Plan(true, 1, activity: false).FetchActivity);
        Assert.True(Plan(true, 1, activity: true).FetchActivity);
    }
}

public class TrayModelTests
{
    private static readonly DateTimeOffset T0 = new(2026, 12, 8, 12, 0, 0, TimeSpan.Zero);

    private static (TrayModel Model, FakeBackend Backend, ManualClock Clock) Make()
    {
        var backend = new FakeBackend();
        var clock = new ManualClock(T0);
        return (new TrayModel(backend, clock), backend, clock);
    }

    [Fact]
    public async Task First_tick_asks_both_and_sees_a_stopped_service()
    {
        var (model, backend, _) = Make();
        await model.TickAsync(windowVisible: false, wantActivity: false);
        Assert.Equal(["control status", "service status"], backend.Calls);
        Assert.Equal(DisplayState.Stopped, model.State);
    }

    [Fact]
    public async Task Hidden_and_stopped_the_cli_is_asked_every_30_seconds()
    {
        var (model, backend, clock) = Make();
        await model.TickAsync(false, false);
        backend.Calls.Clear();
        clock.Advance(TimeSpan.FromSeconds(5));
        await model.TickAsync(false, false);
        Assert.Equal(["control status"], backend.Calls);
        clock.Advance(TimeSpan.FromSeconds(25));
        await model.TickAsync(false, false);
        Assert.Contains("service status", backend.Calls);
    }

    [Fact]
    public async Task Start_then_running_then_pause_and_resume()
    {
        var (model, backend, _) = Make();
        await model.TickAsync(true, false);
        var started = await model.StartAsync();
        Assert.True(started.Ok);
        Assert.Contains("service start", backend.Calls);
        Assert.Equal(DisplayState.Running, model.State);
        Assert.False(model.IsBusy);

        Assert.True((await model.PauseAsync()).Ok);
        Assert.Equal(DisplayState.Paused, model.State);
        Assert.True((await model.ResumeAsync()).Ok);
        Assert.Equal(DisplayState.Running, model.State);
    }

    [Fact]
    public async Task An_agent_call_shows_active_and_holds_briefly()
    {
        var (model, backend, clock) = Make();
        backend.State = ServiceState.Running;
        backend.Current = new CurrentCall(7, "observe", "claude-ai", 0);
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Active, model.State);
        backend.Current = null;
        clock.Advance(TimeSpan.FromSeconds(1));
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Active, model.State);
        clock.Advance(TimeSpan.FromSeconds(2));
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Running, model.State);
    }

    [Fact]
    public async Task Losing_the_service_asks_the_cli_at_once()
    {
        var (model, backend, clock) = Make();
        backend.State = ServiceState.Running;
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Running, model.State);
        backend.State = ServiceState.Stopped;
        backend.Calls.Clear();
        clock.Advance(TimeSpan.FromSeconds(1));
        await model.TickAsync(true, false);
        Assert.Equal(["control status", "service status"], backend.Calls);
        Assert.Equal(DisplayState.Stopped, model.State);
    }

    [Fact]
    public async Task Not_installed_then_installed()
    {
        var (model, backend, clock) = Make();
        backend.CliInstalled = false;
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.NotInstalled, model.State);
        var start = await model.StartAsync();
        Assert.False(start.Ok);
        Assert.Equal("not installed", start.Message);

        backend.CliInstalled = true;
        clock.Advance(TimeSpan.FromSeconds(30));
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Stopped, model.State);
    }

    [Fact]
    public async Task Token_unreadable_is_running_with_a_problem()
    {
        var (model, backend, _) = Make();
        backend.State = ServiceState.Running;
        backend.ControlFailure = new BackendError(BackendErrorKind.TokenUnreadable, "token_unreadable", "x");
        await model.TickAsync(true, false);
        Assert.Equal(DisplayState.Running, model.State);
        Assert.Equal(TrayStrings.Problem_TokenUnreadable, StatusRules.Problem(model.Snapshot, model.Port));
        var pause = await model.PauseAsync();
        Assert.False(pause.Ok);
    }

    [Fact]
    public async Task Activity_is_fetched_only_when_wanted_and_merged()
    {
        var (model, backend, _) = Make();
        backend.State = ServiceState.Running;
        backend.Events.Add(new ActivityEvent(1, 1, "claude-ai", "observe", "", 10, true));
        backend.Events.Add(new ActivityEvent(2, 2, "claude-ai", "act", "", 20, true));
        await model.TickAsync(true, wantActivity: false);
        Assert.Empty(model.Activity);
        await model.TickAsync(true, wantActivity: true);
        Assert.Equal([1L, 2L], model.Activity.Select(e => e.Seq));
        backend.Events.Add(new ActivityEvent(3, 3, "claude-ai", "wait", "", 30, true));
        await model.TickAsync(true, wantActivity: true);
        Assert.Contains("control activity after=2", backend.Calls);
        Assert.Equal([1L, 2L, 3L], model.Activity.Select(e => e.Seq));
    }

    [Fact]
    public void A_restarted_service_starts_the_list_over()
    {
        var (model, _, _) = Make();
        model.MergeActivity(new ActivityPage(50, [new ActivityEvent(49, 0, "", "a", "", null, true), new ActivityEvent(50, 0, "", "b", "", null, true)]));
        model.MergeActivity(new ActivityPage(2, [new ActivityEvent(1, 0, "", "c", "", null, true), new ActivityEvent(2, 0, "", "d", "", null, true)]));
        Assert.Equal(["c", "d"], model.Activity.Select(e => e.Tool));
    }

    [Fact]
    public void The_list_keeps_the_last_200()
    {
        var (model, _, _) = Make();
        model.MergeActivity(new ActivityPage(250, Enumerable.Range(1, 250).Select(i => new ActivityEvent(i, 0, "", "t", "", null, true)).ToList()));
        Assert.Equal(200, model.Activity.Count);
        Assert.Equal(51, model.Activity[0].Seq);
    }

    [Fact]
    public async Task Stop_without_a_cli_asks_the_service_to_shut_down()
    {
        var (model, backend, _) = Make();
        backend.State = ServiceState.Running;
        await model.TickAsync(true, false);
        backend.CliInstalled = false;
        var stop = await model.StopAsync();
        Assert.True(stop.Ok);
        Assert.Contains("control shutdown", backend.Calls);
        Assert.Equal(ServiceState.Stopped, backend.State);
    }

    [Fact]
    public async Task Cancel_current_and_autostart()
    {
        var (model, backend, _) = Make();
        backend.State = ServiceState.Running;
        backend.Current = new CurrentCall(3, "execute_script", "claude-code", 0);
        await model.TickAsync(true, false);
        Assert.True((await model.CancelCurrentAsync()).Ok);
        Assert.Contains("control cancel", backend.Calls);

        Assert.True((await model.SetAutostartAsync(true)).Ok);
        Assert.True(model.Snapshot.Service!.Autostart);
        Assert.Contains("service autostart on", backend.Calls);
    }

    [Fact]
    public async Task A_failed_start_says_why()
    {
        var (model, backend, _) = Make();
        await model.TickAsync(true, false);
        backend.NextCliFailure = new BackendError(BackendErrorKind.Failed, "no_session", "Nobody is signed in to the desktop.");
        var start = await model.StartAsync();
        Assert.False(start.Ok);
        Assert.Equal("Nobody is signed in to the desktop.", start.Message);
    }
}

public class TimeTextTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 8, 12, 0, 0, TimeSpan.Zero);

    [Fact]
    public void Ago()
    {
        Assert.Equal("just now", TimeText.Ago(Now.AddSeconds(-2), Now));
        Assert.Equal("12 s ago", TimeText.Ago(Now.AddSeconds(-12), Now));
        Assert.Equal("4 min ago", TimeText.Ago(Now.AddMinutes(-4), Now));
        Assert.Equal("2 h ago", TimeText.Ago(Now.AddHours(-2.5), Now));
    }

    [Fact]
    public void Duration()
    {
        Assert.Equal("198 ms", TimeText.Duration(TimeSpan.FromMilliseconds(198)));
        Assert.Equal("1.2 s", TimeText.Duration(TimeSpan.FromMilliseconds(1234)));
        Assert.Equal("42 s", TimeText.Duration(TimeSpan.FromSeconds(42.7)));
        Assert.Equal("1 min 4 s", TimeText.Duration(TimeSpan.FromSeconds(64)));
    }

    [Fact]
    public void Unix() => Assert.Equal(new DateTimeOffset(2026, 12, 8, 0, 0, 0, TimeSpan.Zero), TimeText.FromUnix(1796688000));
}
