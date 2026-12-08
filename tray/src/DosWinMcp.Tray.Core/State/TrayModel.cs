// dos-win-mcp's own: the tray's live picture of the service and the user's lifecycle actions, with no UI. The app's
// timer calls TickAsync (on the UI thread; every backend call inside is asynchronous, so the UI never waits), the
// window and the icon read Snapshot and Activity when Changed fires. One tick at a time; a tick that would overlap
// the previous one is skipped.

using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.State;

/// <summary>The result of a user action, in words for the window.</summary>
public sealed record ActionOutcome(bool Ok, string Message)
{
    public static ActionOutcome Done(string message = "") => new(true, message);

    public static ActionOutcome Failed(string message) => new(false, message);
}

public sealed class TrayModel
{
    /// <summary>The activity list keeps as many calls as the service's ring buffer.</summary>
    public const int ActivityLimit = 200;

    private readonly IBackend _backend;
    private readonly TimeProvider _clock;
    private readonly Func<int> _defaultPort;
    private readonly Action<string> _log;
    private readonly List<ActivityEvent> _activity = [];
    private long _activitySeq;
    private DateTimeOffset? _lastActiveAt;
    private bool _serviceCheckRequested = true;
    private bool _ticking;
    private bool _busy;
    private string _busyText = "";

    public TrayModel(IBackend backend, TimeProvider? clock = null, Func<int>? defaultPort = null, Action<string>? log = null)
    {
        _backend = backend ?? throw new ArgumentNullException(nameof(backend));
        _clock = clock ?? TimeProvider.System;
        _defaultPort = defaultPort ?? (() => BackendJson.DefaultPort);
        _log = log ?? (_ => { });
    }

    /// <summary>Raised after a tick or an action changed something (on the caller's context).</summary>
    public event EventHandler? Changed;

    public TraySnapshot Snapshot { get; private set; } = TraySnapshot.Initial;

    /// <summary>The state to show: the snapshot's, except Starting while a start the user asked for runs and the service is not up yet.</summary>
    public DisplayState State => _starting && !StatusRules.IsUp(Snapshot.State) ? DisplayState.Starting : Snapshot.State;

    private bool _starting;

    /// <summary>The recent calls, oldest first (only filled while the window asks for them).</summary>
    public IReadOnlyList<ActivityEvent> Activity => _activity;

    /// <summary>A lifecycle action is running (Start, Stop, Restart): its buttons are disabled.</summary>
    public bool IsBusy => _busy;

    /// <summary>What the running action is doing ("Starting the service…").</summary>
    public string BusyText => _busyText;

    /// <summary>The port the service uses: what it said, else the configured default.</summary>
    public int Port => Snapshot.Live?.Port ?? Snapshot.Service?.Port ?? _defaultPort();

    /// <summary>Run <c>service status</c> at the next tick.</summary>
    public void RequestServiceCheck() => _serviceCheckRequested = true;

    /// <summary>One poll: what <see cref="PollPlanner"/> says is due. Skipped while the previous one runs.</summary>
    public async Task TickAsync(bool windowVisible, bool wantActivity, CancellationToken cancellationToken = default)
    {
        if (_ticking) return;
        _ticking = true;
        try
        {
            var now = _clock.GetUtcNow();
            var plan = PollPlanner.Plan(new PollInputs(windowVisible, now, Snapshot.ServiceCheckedAt, Snapshot.ServiceError is not null,
                Snapshot.Live is not null, _serviceCheckRequested, wantActivity));

            var wasLive = Snapshot.Live is not null;
            await CheckLiveAsync(cancellationToken);
            // The service stopped answering: ask the CLI at once whether it stopped or only its control interface is gone.
            var checkService = plan.CheckService || (wasLive && Snapshot.Live is null);
            if (checkService) await CheckServiceAsync(cancellationToken);
            // The CLI says it runs but the live check ran first and failed (a start just finished): try again now.
            if (checkService && Snapshot.Live is null && Snapshot.Service?.State == ServiceState.Running)
                await CheckLiveAsync(cancellationToken);
            if (plan.FetchActivity && Snapshot.Live is not null) await FetchActivityAsync(cancellationToken);
            Changed?.Invoke(this, EventArgs.Empty);
        }
        finally
        {
            _ticking = false;
        }
    }

    private async Task CheckServiceAsync(CancellationToken cancellationToken)
    {
        _serviceCheckRequested = false;
        var result = await _backend.ServiceStatusAsync(cancellationToken);
        if (result.Error?.Kind == BackendErrorKind.Cancelled) return;
        var now = _clock.GetUtcNow();
        if (result.Ok)
        {
            Snapshot = Snapshot with { Service = result.Value, ServiceError = null, ServiceCheckedAt = now };
            return;
        }
        if (Snapshot.ServiceError?.Code != result.Error!.Code) _log("service status: " + result.Error.Message + Detail(result.Error));
        // Not installed (any more): forget what an older answer said. Any other failure keeps it, marked stale by the error.
        Snapshot = Snapshot with
        {
            Service = result.Error.Kind == BackendErrorKind.NotInstalled ? null : Snapshot.Service,
            ServiceError = result.Error,
            ServiceCheckedAt = now,
        };
    }

    private async Task CheckLiveAsync(CancellationToken cancellationToken)
    {
        var result = await _backend.LiveStatusAsync(Port, cancellationToken);
        if (result.Error?.Kind == BackendErrorKind.Cancelled) return;
        var now = _clock.GetUtcNow();
        if (result.Ok)
        {
            var live = result.Value!;
            if (live.Current is not null) _lastActiveAt = now;
            var recent = _lastActiveAt is { } at && now - at < StatusRules.ActiveHold;
            if (Snapshot.Live is null) _log($"service answers on port {live.Port} (version {live.Version}, paused {live.Paused})");
            Snapshot = Snapshot with { Live = live, LiveError = null, LiveCheckedAt = now, RecentlyActive = recent };
            return;
        }
        if (Snapshot.Live is not null || Snapshot.LiveError?.Code != result.Error!.Code)
            _log("control status: " + result.Error!.Message + Detail(result.Error));
        Snapshot = Snapshot with { Live = null, LiveError = result.Error, LiveCheckedAt = now, RecentlyActive = false };
    }

    private async Task FetchActivityAsync(CancellationToken cancellationToken)
    {
        var result = await _backend.ActivityAsync(Port, _activitySeq, ActivityLimit, cancellationToken);
        if (!result.Ok) return;
        MergeActivity(result.Value!);
    }

    /// <summary>Adds the calls after the last one seen; starts over when the service restarted (its numbers went back).</summary>
    internal void MergeActivity(ActivityPage page)
    {
        if (page.Latest < _activitySeq)
        {
            _activity.Clear();
            _activitySeq = 0;
        }
        foreach (var e in page.Events)
        {
            if (e.Seq <= _activitySeq) continue;
            _activity.Add(e);
            _activitySeq = e.Seq;
        }
        if (_activity.Count > ActivityLimit) _activity.RemoveRange(0, _activity.Count - ActivityLimit);
    }

    // ----- user actions -----

    public Task<ActionOutcome> StartAsync(CancellationToken cancellationToken = default) =>
        LifecycleAsync(ServiceVerb.Start, TrayStrings.Busy_Starting, cancellationToken);

    public Task<ActionOutcome> RestartAsync(CancellationToken cancellationToken = default) =>
        LifecycleAsync(ServiceVerb.Restart, TrayStrings.Busy_Restarting, cancellationToken);

    /// <summary>
    /// Stops the service through the CLI. When there is no CLI (a broken install) but the service answers, its own
    /// shutdown call stops it instead.
    /// </summary>
    public async Task<ActionOutcome> StopAsync(CancellationToken cancellationToken = default)
    {
        var outcome = await LifecycleAsync(ServiceVerb.Stop, TrayStrings.Busy_Stopping, cancellationToken);
        if (outcome.Ok || Snapshot.ServiceError?.Kind != BackendErrorKind.NotInstalled || Snapshot.Live is null) return outcome;
        _log("stop: no CLI; asking the service to shut down");
        var shutdown = await _backend.ControlAsync(Port, ControlAction.Shutdown, cancellationToken);
        RequestServiceCheck();
        await TickAsync(windowVisible: true, wantActivity: false, cancellationToken);
        return shutdown.Ok ? ActionOutcome.Done() : ActionOutcome.Failed(shutdown.Error!.Message);
    }

    private async Task<ActionOutcome> LifecycleAsync(ServiceVerb verb, string busyText, CancellationToken cancellationToken)
    {
        if (_busy) return ActionOutcome.Failed(TrayStrings.Busy_AlreadyWorking);
        _starting = verb == ServiceVerb.Start;
        SetBusy(true, busyText);
        try
        {
            _log($"service {verb.ToString().ToLowerInvariant()} (asked by the user)");
            var result = await _backend.ServiceAsync(verb, cancellationToken);
            if (result.Ok && result.Value!.Status is { } status)
                Snapshot = Snapshot with { Service = status, ServiceError = null, ServiceCheckedAt = _clock.GetUtcNow() };
            // start_timeout comes with "state": "starting": the service may still come up; show that until it does.
            if (!result.Ok && result.Error!.Reply is { } reply && BackendJson.Str(reply, "state").Length > 0)
                Snapshot = Snapshot with { Service = BackendJson.ServiceStatus(reply), ServiceCheckedAt = _clock.GetUtcNow() };
            if (!result.Ok && result.Error!.Kind == BackendErrorKind.NotInstalled)
                Snapshot = Snapshot with { Service = null, ServiceError = result.Error, ServiceCheckedAt = _clock.GetUtcNow() };
            RequestServiceCheck();
            _starting = false;
            SetBusy(false, "");
            await TickAsync(windowVisible: true, wantActivity: false, cancellationToken);
            if (result.Ok) return ActionOutcome.Done(result.Value!.Message);
            _log($"service {verb.ToString().ToLowerInvariant()}: {result.Error!.Message}{Detail(result.Error)}");
            return ActionOutcome.Failed(result.Error.Message);
        }
        finally
        {
            _starting = false;
            SetBusy(false, "");
        }
    }

    public Task<ActionOutcome> PauseAsync(CancellationToken cancellationToken = default) => ControlAsync(ControlAction.Pause, cancellationToken);

    public Task<ActionOutcome> ResumeAsync(CancellationToken cancellationToken = default) => ControlAsync(ControlAction.Resume, cancellationToken);

    public Task<ActionOutcome> CancelCurrentAsync(CancellationToken cancellationToken = default) => ControlAsync(ControlAction.Cancel, cancellationToken);

    private async Task<ActionOutcome> ControlAsync(ControlAction action, CancellationToken cancellationToken)
    {
        if (Snapshot.Live is null) return ActionOutcome.Failed(TrayStrings.Action_NotRunning);
        _log($"control {action.ToString().ToLowerInvariant()} (asked by the user)");
        var result = await _backend.ControlAsync(Port, action, cancellationToken);
        await TickAsync(windowVisible: true, wantActivity: false, cancellationToken);
        if (result.Ok)
            return action == ControlAction.Cancel && !result.Value ? ActionOutcome.Done(TrayStrings.Action_NothingToStop) : ActionOutcome.Done();
        _log($"control {action.ToString().ToLowerInvariant()}: {result.Error!.Message}{Detail(result.Error)}");
        return ActionOutcome.Failed(result.Error.Message);
    }

    /// <summary>"Start the service when I sign in": <c>service autostart on|off</c>.</summary>
    public async Task<ActionOutcome> SetAutostartAsync(bool on, CancellationToken cancellationToken = default)
    {
        _log($"service autostart {(on ? "on" : "off")} (asked by the user)");
        var result = await _backend.SetAutostartAsync(on, cancellationToken);
        if (result.Ok)
        {
            var autostart = result.Value!.Status?.Autostart ?? result.Value.Autostart ?? on;
            if (Snapshot.Service is { } service)
                Snapshot = Snapshot with { Service = service with { Autostart = autostart } };
            RequestServiceCheck();
            Changed?.Invoke(this, EventArgs.Empty);
            return ActionOutcome.Done(result.Value.Message);
        }
        _log($"service autostart: {result.Error!.Message}{Detail(result.Error)}");
        return ActionOutcome.Failed(result.Error.Message);
    }

    private void SetBusy(bool busy, string text)
    {
        if (_busy == busy && _busyText == text) return;
        _busy = busy;
        _busyText = text;
        Changed?.Invoke(this, EventArgs.Empty);
    }

    private static string Detail(BackendError error) => error.Detail.Length > 0 ? " (" + error.Detail + ")" : "";
}
