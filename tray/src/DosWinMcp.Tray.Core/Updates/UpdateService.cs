// Adapted from rst-c src/RST.Tray/Updates/TrayUpdates.cs (the checker) and src/RST.Core/Updates/InstallCoordinator.cs
// (the install, its hand-off to the updater and the updater's result), same owner.
// Changes: one product, so no catalog, detection, install queue, companions, removal or sister-app offer; the source
// (GitHub, or the QA test hook's base) and the running tray's own signature are resolved once, on first use, off the
// UI thread; it lives in DosWinMcp.Tray.Core, behind ISelfUpdater and IAuthenticode, so the tests drive it on Linux.
//
//   when      UpdateCheckLoop: 2-10 min after start, every 24 h, after a wake if a check came due in sleep, and Check
//             now (not within 30 s of the last check). Before every automatic slot it asks automaticChecksOn(), which
//             reads the setting fresh; off means no request at all. Check now always runs.
//   what      one HEAD to releases/latest (ReleaseFeed) through the tray's one HttpClient (TrayHttp).
//   failures  logged ONCE until it works again; retried at the next slot. Never a dialog or a notification. A failed
//             check never moves "last checked" (the last SUCCESSFUL check) and never claims "up to date"; its time and
//             reason are saved, so a tray started after it says "Couldn't check" too.
//   announce  NewVersionFound offers a version not announced yet (UpdateState.ShouldAnnounce). It is recorded as
//             announced (tray-updates.json) only when the tray has actually shown its notification and calls
//             MarkAnnounced; until then the next check offers it again.
//   install   only on InstallAsync (the user clicked Update), only for a setup install in user mode (UpdateMethod):
//             VerifiedDownload's four checks, then ISelfUpdater starts the updater copy and the tray quits.
//   result    the updater's result file is read once, at construction or RefreshResult, then deleted; the window shows
//             it until another install starts.
//
// Everything the window shows is an immutable UpdateSnapshot, published through post() (the tray's dispatcher; inline
// in tests). Building it reads no file and no registry.

namespace DosWinMcp.Tray.Updates;

/// <summary>Where an install is.</summary>
public enum InstallPhase
{
    Idle,

    /// <summary>Downloading and checking the setup.</summary>
    Downloading,

    /// <summary>The updater copy has started; the tray is quitting.</summary>
    HandingOff,

    /// <summary>A check refused the setup; nothing ran.</summary>
    Refused,

    /// <summary>The updater could not be started.</summary>
    Failed,
}

/// <summary>The install's state, for the window. Immutable.</summary>
public sealed record InstallProgress(InstallPhase Phase, ReleaseVersion? Version = null, InstallProblem Problem = InstallProblem.None,
                                     NetFailure? Net = null, int? Status = null)
{
    public static InstallProgress Idle { get; } = new(InstallPhase.Idle);

    /// <summary>Something is under way: Update is not offered.</summary>
    public bool IsBusy => Phase is InstallPhase.Downloading or InstallPhase.HandingOff;
}

/// <summary>Everything the Updates panel shows, at one moment. Immutable.</summary>
/// <param name="Installed">The running tray's version (null: a development build).</param>
/// <param name="Latest">The latest full release the last successful check found.</param>
/// <param name="LastCheckedUtc">When the last SUCCESSFUL check finished (null: never). A failed check never moves it.</param>
/// <param name="Checking">A check is running.</param>
/// <param name="AutomaticChecks">"Check for updates automatically" is on.</param>
/// <param name="Method">Whether this tray updates with the setup, or only links to the release page.</param>
/// <param name="Failure">The last check's failure (null: it did not fail).</param>
/// <param name="Install">The install's state.</param>
/// <param name="Result">The updater's result, shown until another install starts (null: none).</param>
public sealed record UpdateSnapshot(
    ReleaseVersion? Installed,
    ReleaseVersion? Latest,
    DateTimeOffset? LastCheckedUtc,
    bool Checking,
    bool AutomaticChecks,
    UpdateMethod Method,
    FeedResult? Failure,
    InstallProgress Install,
    UpdateResult? Result)
{
    public bool LastCheckFailed => Failure is not null;

    /// <summary>A newer full release is known.</summary>
    public bool UpdateAvailable => Installed is { } current && Latest is { } latest && latest > current;

    /// <summary>The Update button: a setup install, a newer release, nothing under way.</summary>
    public bool CanUpdate => Method == UpdateMethod.Setup && UpdateAvailable && !Install.IsBusy;

    public UpdateStatus StatusAt(DateTimeOffset now) => UpdateRules.StatusOf(Installed, Latest, LastCheckedUtc, LastCheckFailed, now);
}

/// <summary>Starts the updater copy (the tray: copies itself under another name and starts it).</summary>
public interface ISelfUpdater
{
    /// <summary>
    /// Copies the tray to the updater folder under another exe name and starts it with --apply
    /// <paramref name="setupPath"/> --wait-pid &lt;this process&gt;. Null when it started; otherwise why not (for the log).
    /// </summary>
    string? Start(string setupPath);
}

public sealed class UpdateService : IDisposable
{
    private readonly HttpClient _http;
    private readonly IAuthenticode _authenticode;
    private readonly ISelfUpdater _self;
    private readonly UpdatePaths _paths;
    private readonly string _statePath;
    private readonly ReleaseVersion? _installed;
    private readonly UpdateMethod _method;
    private readonly Func<bool> _automaticChecksOn;
    private readonly TimeProvider _time;
    private readonly Action<Action> _post;
    private readonly Action<string> _log;
    private readonly Action<ReleaseVersion> _quitForUpdate;
    private readonly Lazy<(SignatureInfo Tray, UpdateSource Source)> _resolved;
    private readonly UpdateCheckLoop _loop;
    private readonly UpdateState _state;
    private readonly object _gate = new();
    private readonly CancellationTokenSource _stop = new();
    private FeedResult? _failure;
    private bool _failureLogged;
    private bool _checking;
    private InstallProgress _install = InstallProgress.Idle;
    private UpdateResult? _result;
    private bool _resultPending;
    private volatile bool _automaticChecks;
    private volatile bool _disposed;

    /// <param name="http">The client; its handler must not follow redirects (TrayHttp).</param>
    /// <param name="traySignature">Reads the running tray's own signature (asked once, on first use, off the UI thread).</param>
    /// <param name="testBase">DOS_WIN_MCP_UPDATE_BASE, honoured only when the tray is unsigned (UpdateSourceRule).</param>
    /// <param name="authenticode">Reads the setup's signature.</param>
    /// <param name="self">Starts the updater copy.</param>
    /// <param name="paths">updates\ and its folders.</param>
    /// <param name="statePath">tray-updates.json.</param>
    /// <param name="installed">The running tray's version (null: a development build).</param>
    /// <param name="method">Setup install in user mode, or the release page only (UpdateRules.MethodFor).</param>
    /// <param name="automaticChecksOn">The setting, read fresh; asked before every automatic slot.</param>
    /// <param name="automaticChecksNow">The setting as the tray read it at start, for the window.</param>
    /// <param name="time">The clock (TimeProvider.System).</param>
    /// <param name="post">Runs an action on the UI thread (events are raised there).</param>
    /// <param name="log">Information lines.</param>
    /// <param name="quitForUpdate">Quits the tray once the updater copy has started.</param>
    /// <param name="firstDelay">The start delay (default random 2-10 min).</param>
    public UpdateService(
        HttpClient http,
        Func<SignatureInfo> traySignature,
        string? testBase,
        IAuthenticode authenticode,
        ISelfUpdater self,
        UpdatePaths paths,
        string statePath,
        ReleaseVersion? installed,
        UpdateMethod method,
        Func<bool> automaticChecksOn,
        bool automaticChecksNow,
        TimeProvider time,
        Action<Action> post,
        Action<string> log,
        Action<ReleaseVersion> quitForUpdate,
        Func<TimeSpan>? firstDelay = null)
    {
        ArgumentNullException.ThrowIfNull(traySignature);
        _http = http ?? throw new ArgumentNullException(nameof(http));
        _authenticode = authenticode ?? throw new ArgumentNullException(nameof(authenticode));
        _self = self ?? throw new ArgumentNullException(nameof(self));
        _paths = paths ?? throw new ArgumentNullException(nameof(paths));
        _statePath = statePath ?? throw new ArgumentNullException(nameof(statePath));
        _installed = installed;
        _method = method;
        _automaticChecksOn = automaticChecksOn ?? throw new ArgumentNullException(nameof(automaticChecksOn));
        _automaticChecks = automaticChecksNow;
        _time = time ?? throw new ArgumentNullException(nameof(time));
        _post = post ?? throw new ArgumentNullException(nameof(post));
        _log = log ?? (_ => { });
        _quitForUpdate = quitForUpdate ?? throw new ArgumentNullException(nameof(quitForUpdate));
        _resolved = new Lazy<(SignatureInfo, UpdateSource)>(() =>
        {
            SignatureInfo tray;
            try
            {
                tray = traySignature();
            }
            catch (Exception ex)
            {
                // A tray whose signature cannot be read is treated as signed: the stricter rules apply.
                tray = new SignatureInfo(SignatureStatus.Invalid, null, "could not be read: " + ex.Message);
            }
            _log($"update source: this tray is {tray}");
            return (tray, UpdateSourceRule.Choose(testBase, SignaturePolicy.IsSigned(tray), _log));
        }, LazyThreadSafetyMode.ExecutionAndPublication);
        _state = UpdateState.Read(statePath, _log);
        // The most recent check, before this tray started, failed: say so until a check succeeds.
        if (_state.LastCheckFailed)
            _failure = FeedResult.Fail("the last check, before this tray started, failed", _state.LastFailure, _state.LastFailureStatus);
        _loop = new UpdateCheckLoop(time, SlotPolicy, RunCheckAsync, firstDelay, _log);
        ReadResult();
    }

    /// <summary>The window's data changed (raised through post).</summary>
    public event EventHandler? Changed;

    /// <summary>
    /// A check found a version not announced yet (raised through post). The handler shows the notification and, only if
    /// it was shown, calls <see cref="MarkAnnounced"/>; otherwise the next check offers it again.
    /// </summary>
    public event EventHandler<ReleaseVersion>? NewVersionFound;

    /// <summary>What the window shows now. Reads no file and no registry.</summary>
    public UpdateSnapshot Current
    {
        get { lock (_gate) return BuildLocked(); }
    }

    /// <summary>The loop, for tests (the next slot, the running check).</summary>
    public UpdateCheckLoop Loop => _loop;

    /// <summary>The source in use (resolving it on first use).</summary>
    public UpdateSource Source => _resolved.Value.Source;

    /// <summary>An accepted updater result has not been presented in the window yet.</summary>
    public bool HasUnpresentedResult
    {
        get { lock (_gate) return _resultPending; }
    }

    /// <summary>Arms the start slot. Nothing is sent before it.</summary>
    public void Start()
    {
        _loop.Start();
        if (_loop.NextDueUtc is { } due)
            _log($"update checks: first slot at {due:u}{(_automaticChecks ? "" : " (checks are off: it will make no request)")}");
    }

    /// <summary>Checks now, whatever the setting. Joins a running check; within 30 s of the last one, makes no request.</summary>
    public Task CheckNowAsync() => _loop.CheckNowAsync();

    /// <summary>The user changed "Check for updates automatically".</summary>
    public void AutomaticChecksChanged(bool on)
    {
        _automaticChecks = on;
        if (on) _loop.ChecksTurnedOn();
        Publish();
    }

    /// <summary>The PC woke from sleep: a slot missed while asleep runs soon.</summary>
    public void Resumed() => _loop.Resync();

    /// <summary>Records <paramref name="shown"/> as announced, once its notification has been shown.</summary>
    public void MarkAnnounced(ReleaseVersion shown)
    {
        lock (_gate)
        {
            if (_state.Notified is { } done && done >= shown) return;
            _state.Notified = shown;
            _state.Write(_statePath, _log);
        }
    }

    /// <summary>The window has shown the updater's result. Reading the file alone does not present it.</summary>
    public void MarkResultPresented()
    {
        lock (_gate) _resultPending = false;
    }

    /// <summary>
    /// Looks for the updater's result again: a tray that started before the updater wrote it (setup restarted it, and
    /// the updater's own launch only brings this one forward) picks it up here. Cheap: one File.Exists.
    /// </summary>
    public void RefreshResult()
    {
        if (_disposed || !File.Exists(_paths.ResultFile)) return;
        ReadResult();
        Publish();
    }

    /// <summary>
    /// Update: downloads and checks the latest release's setup, then hands over to the updater and quits. Does nothing
    /// (logged) unless <see cref="UpdateSnapshot.CanUpdate"/>. Never throws.
    /// </summary>
    public Task InstallAsync()
    {
        ReleaseVersion version;
        lock (_gate)
        {
            var now = BuildLocked();
            if (_disposed || !now.CanUpdate || now.Latest is not { } latest)
            {
                _log($"update: Update not started ({(now.Method != UpdateMethod.Setup ? "not a setup install in user mode" : now.Install.IsBusy ? "an update is under way" : "no newer release known")})");
                return Task.CompletedTask;
            }
            version = latest;
            _install = new InstallProgress(InstallPhase.Downloading, version);
            _result = null;
            _resultPending = false;
        }
        _log($"update: the user asked to update {_installed} to {version}");
        Publish();
        CancellationToken token;
        try
        {
            token = _stop.Token;
        }
        catch (ObjectDisposedException)
        {
            return Task.CompletedTask;
        }
        return Task.Run(() => InstallCoreAsync(version, token));
    }

    /// <summary>Removes the updater copy and the cached setups that are not newer than this tray. Off the UI thread.</summary>
    public Task CleanUpAsync() => Task.Run(() =>
    {
        lock (_gate)
            if (_disposed || _install.IsBusy) return;
        var removed = UpdateCache.CleanUp(_paths, _installed, _log);
        if (removed.Count > 0) _log("update: removed " + string.Join(", ", removed));
    });

    public void Dispose()
    {
        lock (_gate)
        {
            if (_disposed) return;
            _disposed = true;
        }
        _loop.Dispose();
        _stop.Cancel();
        _stop.Dispose();
    }

    private async Task InstallCoreAsync(ReleaseVersion version, CancellationToken cancel)
    {
        try
        {
            var (tray, source) = _resolved.Value;
            var download = new VerifiedDownload(_http, source, _authenticode, tray, _paths.CacheRoot, _log, _time);
            var verified = await download.RunAsync(version, _installed, cancel).ConfigureAwait(false);
            if (!verified.Ok)
            {
                Set(new InstallProgress(verified.Problem == InstallProblem.Cancelled ? InstallPhase.Idle : InstallPhase.Refused,
                                        version, verified.Problem, verified.Net, verified.Status));
                return;
            }
            if (_disposed) return;
            Set(new InstallProgress(InstallPhase.HandingOff, version));
            var why = _self.Start(verified.Setup!.Path);
            if (why is null)
            {
                _log($"update: the updater installs dos-win-mcp {version}; the tray quits");
                _quitForUpdate(version);
                return;
            }
            _log("update: the updater could not start: " + why);
            Set(new InstallProgress(InstallPhase.Failed, version, InstallProblem.UpdaterFailed));
        }
        catch (Exception ex)
        {
            _log("update: failed unexpectedly: " + ex);
            Set(new InstallProgress(InstallPhase.Failed, version, InstallProblem.UpdaterFailed));
        }
    }

    /// <summary>The loop's slot policy, on the loop's thread: reads the setting, and caches the answer for the window.</summary>
    private bool SlotPolicy()
    {
        bool on;
        try
        {
            on = _automaticChecksOn();
        }
        catch (Exception ex)
        {
            _log("update checks: could not read the setting (" + ex.Message + "); treated as off");
            on = false;
        }
        if (on != _automaticChecks)
        {
            _automaticChecks = on;
            Publish();
        }
        return on;
    }

    private async Task RunCheckAsync(UpdateCheckTrigger trigger, CancellationToken cancel)
    {
        lock (_gate) _checking = true;
        Publish();
        ReleaseVersion? announce = null;
        try
        {
            var source = _resolved.Value.Source;
            var result = await ReleaseFeed.GetLatestAsync(_http, source, cancel).ConfigureAwait(false);
            cancel.ThrowIfCancellationRequested();
            UpdateSnapshot snapshot;
            lock (_gate)
            {
                Apply(result);
                if (_state.ShouldAnnounce(_installed)) announce = _state.Latest;
                _state.Write(_statePath, _log);
                snapshot = BuildLocked();
            }
            _log($"update check ({(trigger == UpdateCheckTrigger.User ? "Check now" : "automatic")}, {source}): this tray {_installed?.ToString() ?? "development build"}, "
                 + $"latest {(result.Outcome == FeedOutcome.Failed ? "unknown (failed)" : snapshot.Latest?.ToString() ?? "none")}: {snapshot.StatusAt(_time.GetUtcNow())}");
        }
        finally
        {
            lock (_gate) _checking = false;
            Publish();
        }
        if (announce is { } version && !_disposed) _post(() => NewVersionFound?.Invoke(this, version));
    }

    /// <summary>Records the feed's answer. A failure keeps the last known latest and is logged once.</summary>
    private void Apply(FeedResult result)
    {
        switch (result.Outcome)
        {
            case FeedOutcome.Latest:
            case FeedOutcome.NoRelease:
                _state.Latest = result.Version;
                // "Last checked" is the last SUCCESSFUL check: a failed one leaves it where it was.
                _state.LastCheckedUtc = _time.GetUtcNow();
                _failure = null;
                if (_failureLogged) _log("update check: checks work again");
                _failureLogged = false;
                break;
            default:
                _failure = result;
                _state.LastFailedUtc = _time.GetUtcNow();
                _state.LastFailure = result.Failure;
                _state.LastFailureStatus = result.Status;
                if (!_failureLogged)
                    _log($"update check: couldn't check ({result.Reason}); trying again at the next check, not logged again until it works");
                _failureLogged = true;
                break;
        }
    }

    /// <summary>The updater's result from the last update, shown once, then removed.</summary>
    private void ReadResult()
    {
        string text;
        try
        {
            if (!File.Exists(_paths.ResultFile)) return;
            text = File.ReadAllText(_paths.ResultFile);
            File.Delete(_paths.ResultFile);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _log("update: the updater's result could not be read: " + ex.Message);
            return;
        }
        var result = UpdateResult.Accept(text, _time.GetUtcNow(), _log);
        if (result is null) return;
        lock (_gate)
        {
            _result = result;
            _resultPending = true;
        }
        _log($"update: the updater reported dos-win-mcp {result.Version}: {result.Outcome} (exit {result.ExitCode?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "none"}{(result.Problem is { } p ? ", " + p : "")}{(result.Log is { } l ? ", log " + l : "")})");
    }

    private void Set(InstallProgress progress)
    {
        lock (_gate) _install = progress;
        Publish();
    }

    private UpdateSnapshot BuildLocked() => new(
        _installed, _state.Latest, _state.LastCheckedUtc, _checking, _automaticChecks, _method, _failure, _install, _result);

    private void Publish()
    {
        if (_disposed) return;
        _post(() => Changed?.Invoke(this, EventArgs.Empty));
    }
}
