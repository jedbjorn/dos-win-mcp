// Adapted from rst-c src/RST.Tray/TrayHost.cs, same owner.
// Changes: RST's add-ins, health, activity fold, product catalog and install queue are gone; its update checks and
// self-update are reduced to one product (UpdateService). What stays is RST's shape: the icon and the show signal
// first, then settings and theme, then the window unless --startup; the window built lazily, rebuilt on a theme change
// and released when closed; the quit paths (menu, WM_CLOSE from an installer, sign-out) and the icon's add retries; a
// new-version notification that waits until the icon is really in the notification area, and is recorded as shown only
// once Windows took it. New for dos-win-mcp: the backend (TrayModel, AgentsModel) polled on a DispatcherTimer whose
// every call is asynchronous, the icon that shows the service's state, the menu's service actions, Quit asking whether
// to stop the service too, and Update asking to quit the agents that hold dos-win-mcp open.

using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Reflection;
using System.Windows;
using System.Windows.Threading;
using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Dialogs;
using DosWinMcp.Tray.Menu;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.Shell;
using DosWinMcp.Tray.State;
using DosWinMcp.Tray.Theming;
using DosWinMcp.Tray.Updates;
using DosWinMcp.Tray.Windows;

namespace DosWinMcp.Tray;

internal sealed class TrayHost : ITrayHost, IDisposable
{
    public const string QuitDialogId = "TrayQuitDialog";

    public const string UpdateDialogId = "TrayUpdateDialog";

    /// <summary>How long after start the leftover updater copy and old downloads are removed.</summary>
    private static readonly TimeSpan CleanUpDelay = TimeSpan.FromMinutes(2);

    private static readonly TimeSpan[] IconRetries =
        [TimeSpan.FromSeconds(2), TimeSpan.FromSeconds(5), TimeSpan.FromSeconds(10), TimeSpan.FromSeconds(20), TimeSpan.FromSeconds(40), TimeSpan.FromSeconds(60)];

    private readonly TrayArguments _args;
    private readonly SingleInstance _instance;
    private readonly Dispatcher _dispatcher;
    private TraySettings _settings = new();
    private DosWinMcpBackend? _backend;
    private TrayModel? _model;
    private AgentsModel? _agents;
    private DispatcherTimer? _timer;
    private TrayIcon? _icon;
    private IconState? _shownIcon;
    private string _shownTooltip = "";
    private TrayWindow? _window;
    private TrayPage _page = TrayPage.Status;
    private bool _quitting;
    private int _iconFailures;
    private DispatcherTimer? _iconRetry;
    private string? _cliSource;
    private bool? _trayAtSignIn;
    private HttpClient? _http;
    private UpdateService? _updates;
    private ReleaseVersion? _pendingAnnounce;
    private bool _resultNoticePending;
    private TrayPage _notificationPage = TrayPage.Status;
    private DispatcherTimer? _cleanUp;

    public TrayHost(TrayArguments args, SingleInstance instance)
    {
        _args = args ?? throw new ArgumentNullException(nameof(args));
        _instance = instance ?? throw new ArgumentNullException(nameof(instance));
        _dispatcher = Dispatcher.CurrentDispatcher;
    }

    /// <summary>Why the tray ended, for the exit log line.</summary>
    public string ExitReason { get; private set; } = "dispatcher stopped";

    // ----- ITrayHost -----

    public TrayModel Model => _model ?? throw new InvalidOperationException("the backend did not start");

    public AgentsModel Agents => _agents ?? throw new InvalidOperationException("the backend did not start");

    public TrayThemeChoice ThemeChoice => _settings.Theme;

    public bool? TrayAtSignIn => _trayAtSignIn ??= WindowsState.TrayAtSignIn();

    public string AppVersion { get; } = CurrentVersion();

    public string LogFolder
    {
        get
        {
            var log = _model?.Snapshot.Service?.Log;
            try
            {
                if (!string.IsNullOrWhiteSpace(log) && Path.GetDirectoryName(log) is { Length: > 0 } dir) return dir;
            }
            catch (ArgumentException)
            {
                // A path Windows would not accept: fall back to the state folder.
            }
            return TrayPaths.StateDir;
        }
    }

    public bool SetTheme(TrayThemeChoice choice)
    {
        var updated = _settings with { Theme = choice };
        if (!updated.Write(TrayPaths.SettingsFile, m => Log.Warning("{Message}", m))) return false;
        _settings = updated;
        Log.Information("theme set to {Choice}", choice);
        _dispatcher.BeginInvoke(() => ReapplyTheme(force: false));
        return true;
    }

    public bool SetTrayAtSignIn(bool on)
    {
        if (!WindowsState.SetTrayAtSignIn(on)) return false;
        _trayAtSignIn = on;
        return true;
    }

    public void OpenLogFolder()
    {
        var folder = LogFolder;
        try
        {
            Directory.CreateDirectory(folder);
            Process.Start(new ProcessStartInfo("explorer.exe") { ArgumentList = { folder }, UseShellExecute = true });
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "could not open the log folder {Folder}", folder);
        }
    }

    public bool CopyToClipboard(string text)
    {
        // The clipboard may be held by another app for a moment: a few tries.
        for (var attempt = 0; attempt < 5; attempt++)
        {
            try
            {
                Clipboard.SetText(text);
                return true;
            }
            catch (System.Runtime.InteropServices.COMException)
            {
                Thread.Sleep(50);
            }
        }
        Log.Warning("could not copy to the clipboard");
        return false;
    }

    public UpdateSnapshot? Updates => _updates?.Current;

    public bool CheckForUpdatesSetting => _settings.CheckForUpdates;

    public bool SetCheckForUpdates(bool on)
    {
        var updated = _settings with { CheckForUpdates = on };
        if (!updated.Write(TrayPaths.SettingsFile, m => Log.Warning("{Message}", m))) return false;
        _settings = updated;
        Log.Information("check for updates automatically: {On}", on ? "on" : "off");
        _updates?.AutomaticChecksChanged(on);
        return true;
    }

    public Task CheckForUpdatesAsync() => _updates?.CheckNowAsync() ?? Task.CompletedTask;

    public IReadOnlyList<string> AgentsToQuit => UpdateRules.AgentsToQuit(_model?.Snapshot.Live?.Sessions);

    /// <summary>
    /// Update: when agents other than OpenCode are connected, says which to quit first (setup cannot replace files an
    /// agent holds open, and then changes nothing); the user may try anyway.
    /// </summary>
    public void Update()
    {
        if (_quitting || _updates is null) return;
        var agents = AgentsToQuit;
        if (agents.Count > 0)
        {
            var go = new DialogService(_window).Confirm(TrayStrings.Notice_Title, TrayStrings.Updates_ConfirmHeading,
                TrayStrings.Updates_ConfirmMessage(string.Join(", ", agents)), TrayStrings.Updates_UpdateAnyway, UpdateDialogId);
            Log.Information("update: connected agents {Agents}: {Choice}", string.Join(", ", agents), go ? "update anyway" : "cancelled");
            if (!go) return;
        }
        _ = _updates.InstallAsync();
    }

    public void OpenReleasePage()
    {
        if (_updates is not { } updates) return;
        var latest = updates.Current.Latest;
        // Off the UI thread: the source is resolved (the tray's signature read) on first use.
        _ = Task.Run(() =>
        {
            var url = updates.Source.ReleasePageUri(latest).ToString();
            try
            {
                Process.Start(new ProcessStartInfo(url) { UseShellExecute = true });
                Log.Information("opened the release page {Url}", url);
            }
            catch (Exception ex)
            {
                Log.Warning(ex, "could not open the release page {Url}", url);
            }
        });
    }

    // ----- start -----

    /// <summary>
    /// Starts the tray: the icon and the show signal first, so a tray that runs can always be seen and found by a
    /// second launch; then the settings and theme, the backend, and the window (unless --startup). A later step that
    /// fails is logged and the tray runs without it; when the icon cannot be made at all the tray ends.
    /// </summary>
    public void Start()
    {
        Log.Information("dos-win-mcp tray {Version} starting (pid {Pid}, {Mode}), {Runtime}",
            AppVersion, Environment.ProcessId, _args.StartHidden ? "--startup, hidden" : "window", System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription);
        try
        {
            StartIcon();
        }
        catch (Exception ex)
        {
            Log.Fatal(ex, "the tray icon could not be made; exiting");
            ExitReason = "could not start: icon";
            _quitting = true;
            Application.Current?.Shutdown(2);
            return;
        }
        Step("show signal", WireShowSignal);
        Step("session end", WatchSessionEnd);
        Step("settings and theme", ReadSettingsAndTheme);
        Step("backend", StartBackend);
        Step("updates", StartUpdates);
        Step("window", () =>
        {
            if (!_args.StartHidden) OpenLaunchWindow();
        });
    }

    private static void Step(string name, Action step)
    {
        try
        {
            step();
        }
        catch (Exception ex)
        {
            Log.Error(ex, "start step {Step} failed; the tray runs without it", name);
        }
    }

    private void StartIcon()
    {
        _icon = new TrayIcon(TrayAssets.NotificationIcon(IconState.Stopped), StatusRules.Tooltip(DisplayState.Checking), m => Log.Warning("{Message}", m));
        _shownIcon = IconState.Stopped;
        _icon.Activated += (_, _) => OpenWindow(null);
        _icon.MenuRequested += (_, point) => OpenMenu(point);
        _icon.NotificationClicked += (_, _) => OpenWindow(_notificationPage);
        _icon.CloseRequested += (_, _) => Quit("WM_CLOSE");
        _icon.SessionEnding += (_, _) => QuitNow("sign-out", insideWindowMessage: true);
        _icon.ThemeChanged += (_, _) => ReapplyTheme(force: false);
        _icon.Readded += (_, _) =>
        {
            Log.Information("tray icon added again (Explorer restarted)");
            if (_pendingAnnounce is { } pending) Announce(pending);
            if (_resultNoticePending) AnnounceResult();
        };
        _icon.Resumed += (_, _) => _updates?.Resumed();
        ShowIcon();
    }

    /// <summary>A later launch of the tray asks this one to show its window.</summary>
    private void WireShowSignal() =>
        _instance.OnShowRequested(() => _dispatcher.BeginInvoke(() =>
        {
            Log.Information("another launch asked for the window");
            OpenLaunchWindow();
        }));

    private void WatchSessionEnd()
    {
        if (Application.Current is { } app) app.SessionEnding += (_, e) => OnSessionEnding(e.ReasonSessionEnding.ToString());
    }

    private void ReadSettingsAndTheme()
    {
        _settings = TraySettings.Read(TrayPaths.SettingsFile, m => Log.Warning("{Message}", m));
        ApplyTheme();
        Log.Information("theme {Choice} -> {Theme}", _settings.Theme, AppTheme.Current);
    }

    private void StartBackend()
    {
        void Info(string m) => Log.Information("{Message}", m);
        var cli = new CliBackend(LocateCli, new ProcessCommandRunner(), () => ServicePort(), Info);
        var control = new ControlClient(ControlClient.DefaultHandler(),
            port => ControlClient.ReadTokenFile(ControlClient.TokenPath(TrayPaths.StateDir, port)));
        _backend = new DosWinMcpBackend(cli, control);
        _model = new TrayModel(_backend, TimeProvider.System, ServicePort, Info);
        _model.Changed += (_, _) => OnModelChanged();
        _agents = new AgentsModel(_backend, TimeProvider.System, Info);
        _agents.Changed += (_, _) => _window?.ViewModel.Agents.Refresh();
        _timer = new DispatcherTimer(DispatcherPriority.Background, _dispatcher) { Interval = TimeSpan.FromMilliseconds(100) };
        _timer.Tick += OnTick;
        _timer.Start();
    }

    /// <summary>
    /// The update checks (UpdateService): the first 2-10 minutes after start, then daily, when the setting is on; Check
    /// now always. Update is offered only to a tray that setup installed in user mode (UpdateRules.MethodFor).
    /// </summary>
    private void StartUpdates()
    {
        void Info(string m) => Log.Information("{Message}", m);
        var installed = ReleaseVersion.TryParseInstalled(AppVersion);
        var exe = WindowsState.ExePath;
        var method = UpdateRules.MethodFor(InstallRecord.Read(TrayPaths.InstallRecordFile), exe);
        var paths = new UpdatePaths(TrayPaths.UpdatesDir);
        var authenticode = new Authenticode();
        var testBase = Environment.GetEnvironmentVariable(UpdateSource.TestBaseVariable);
        _http = TrayHttp.CreateClient();
        _updates = new UpdateService(
            _http,
            () => authenticode.Inspect(exe),
            testBase,
            authenticode,
            new SelfUpdater(AppContext.BaseDirectory, paths.UpdaterDir, Environment.ProcessId, Info),
            paths,
            TrayPaths.UpdateStateFileFor(testBase),
            installed,
            method,
            automaticChecksOn: () => _settings.CheckForUpdates,
            automaticChecksNow: _settings.CheckForUpdates,
            TimeProvider.System,
            action => _dispatcher.BeginInvoke(action),
            Info,
            quitForUpdate: version => Quit("update: the updater installs dos-win-mcp " + version));
        _updates.Changed += (_, _) => _window?.ViewModel.Updates.Refresh();
        _updates.NewVersionFound += (_, version) => Announce(version);
        Log.Information("updates: this tray {Version}; {Method}", installed?.ToString() ?? "is a development build",
            method == UpdateMethod.Setup ? "Update runs the release's setup" : "not a setup install in user mode: the release page only");
        _updates.Start();
        // A tray started hidden (at sign-in) that finds the updater's result opens no window: a notification says it.
        if (_args.StartHidden && _updates.HasUnpresentedResult) AnnounceResult();
        _cleanUp = new DispatcherTimer(CleanUpDelay, DispatcherPriority.Background, (_, _) =>
        {
            _cleanUp?.Stop();
            _cleanUp = null;
            _ = _updates?.CleanUpAsync();
        }, _dispatcher);
    }

    /// <summary>
    /// One notification for a version a check found for the first time ("dos-win-mcp 0.4.1 is available"). It is
    /// recorded as announced only once Windows has shown it; while the icon is not in the notification area (Explorer
    /// still starting) it waits in <see cref="_pendingAnnounce"/> and goes out when the icon is added.
    /// </summary>
    private void Announce(ReleaseVersion version)
    {
        if (_quitting || _icon is null || _updates is null) return;
        if (!_icon.IsShown)
        {
            _pendingAnnounce = version;
            Log.Information("notification waits for the tray icon: dos-win-mcp {Version}", version);
            return;
        }
        _pendingAnnounce = null;
        _notificationPage = TrayPage.Settings;
        var title = TrayStrings.Notify_UpdateTitle(version.ToString());
        var shown = _icon.ShowNotification(title, TrayStrings.Notify_UpdateText);
        Log.Information("notification {Shown}: {Title}", shown ? "shown" : "refused by the shell (offered again at the next check)", title);
        if (shown) _updates.MarkAnnounced(version);
    }

    /// <summary>
    /// One notification for the updater's result, for a tray that started hidden; clicking it opens Settings, where the
    /// result shows. It waits for the icon as <see cref="Announce"/> does.
    /// </summary>
    private void AnnounceResult()
    {
        if (_quitting || _icon is null || _updates?.Current.Result is not { } result) return;
        if (!_icon.IsShown)
        {
            _resultNoticePending = true;
            return;
        }
        _resultNoticePending = false;
        _notificationPage = TrayPage.Settings;
        var text = result.Outcome == UpdateOutcome.Installed
            ? TrayStrings.Updates_ResultInstalled(result.Version)
            : TrayStrings.Notify_UpdateProblem(result.Version);
        var shown = _icon.ShowNotification(TrayStrings.Notice_Title, text);
        Log.Information("notification {Shown}: {Text}", shown ? "shown" : "refused by the shell", text);
    }

    /// <summary>The service's port, read now: the install record's (setup's /PORT), else tray.json's, else 8765.</summary>
    private int ServicePort() => InstallRecord.ResolvePort(InstallRecord.Read(TrayPaths.InstallRecordFile), _settings);

    /// <summary>Finds the CLI now (an install or repair while the tray runs is picked up); logs where, when that changes.</summary>
    private CliCommand? LocateCli()
    {
        var record = InstallRecord.Read(TrayPaths.InstallRecordFile);
        var found = CliLocator.Find(new CliEnvironment(
            AppContext.BaseDirectory,
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            Environment.GetEnvironmentVariable("PATH"),
            File.Exists,
            record?.Python));
        var source = found is null ? "none" : found.Source + ": " + found.FileName;
        if (source != _cliSource)
        {
            _cliSource = source;
            Log.Information("dos-win-mcp command: {Source}", source);
        }
        return found;
    }

    private bool WindowVisible => _window is { IsVisible: true } w && w.WindowState != WindowState.Minimized;

    private async void OnTick(object? sender, EventArgs e)
    {
        if (_quitting || _model is null || _timer is null) return;
        _timer.Stop();
        var visible = WindowVisible;
        try
        {
            await _model.TickAsync(visible, wantActivity: visible && _page == TrayPage.Activity);
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "poll failed");
        }
        finally
        {
            if (!_quitting)
            {
                _timer.Interval = PollPlanner.TickInterval(WindowVisible);
                _timer.Start();
            }
        }
    }

    /// <summary>The model changed: the icon, its tooltip and the window follow.</summary>
    private void OnModelChanged()
    {
        if (_quitting || _model is null) return;
        var state = _model.State;
        var icon = StatusRules.IconOf(state);
        if (_icon is not null && icon != _shownIcon)
        {
            _icon.SetIcon(TrayAssets.NotificationIcon(icon));
            Log.Information("icon: {Icon} ({State})", icon, state);
            _shownIcon = icon;
        }
        var tooltip = StatusRules.Tooltip(state);
        if (_icon is not null && tooltip != _shownTooltip)
        {
            _icon.SetTooltip(tooltip);
            _shownTooltip = tooltip;
        }
        _window?.ViewModel.Refresh();
    }

    /// <summary>
    /// Adds the icon; when the shell refuses (Explorer busy at sign-in), retries on one-shot timers for about two
    /// minutes, then leaves it to TaskbarCreated.
    /// </summary>
    private void ShowIcon()
    {
        if (_quitting || _icon is null) return;
        if (_icon.Show())
        {
            Log.Information(_iconFailures == 0 ? "tray icon shown" : "tray icon shown after {Retries} retries", _iconFailures);
            _iconFailures = 0;
            if (_pendingAnnounce is { } pending) Announce(pending); // a notification that waited for the icon
            if (_resultNoticePending) AnnounceResult();
            return;
        }
        if (_iconFailures >= IconRetries.Length)
        {
            Log.Warning("tray icon: not added after {Attempts} attempts; it is added when Explorer next starts", _iconFailures);
            return;
        }
        var delay = IconRetries[_iconFailures++];
        Log.Information("tray icon: retrying in {Seconds} s", delay.TotalSeconds);
        _iconRetry?.Stop();
        _iconRetry = new DispatcherTimer(delay, DispatcherPriority.Background, (_, _) =>
        {
            _iconRetry?.Stop();
            _iconRetry = null;
            ShowIcon();
        }, _dispatcher);
    }

    // ----- the window -----

    /// <summary>
    /// An explicit start or a second launch: the window. The first time ever, in a user-mode install, it opens on Agents
    /// when no agent app is set up yet (contract "Tray app"). After an update, it opens on Settings, where the updater's
    /// result shows.
    /// </summary>
    private void OpenLaunchWindow()
    {
        // The updater's launch of the new tray may only signal a tray that setup restarted before the result was written.
        _updates?.RefreshResult();
        if (_updates is { HasUnpresentedResult: true } updates)
        {
            OpenWindow(TrayPage.Settings);
            updates.MarkResultPresented();
            return;
        }
        OpenWindow(null);
        if (_settings.FirstRunDone || _agents is null) return;
        var updated = _settings with { FirstRunDone = true };
        if (updated.Write(TrayPaths.SettingsFile, m => Log.Warning("{Message}", m))) _settings = updated;
        _ = FirstRunAsync();
    }

    private async Task FirstRunAsync()
    {
        try
        {
            await _agents!.RefreshAsync();
            var mode = InstallRecord.Read(TrayPaths.InstallRecordFile)?.Mode;
            if (string.IsNullOrEmpty(mode)) mode = _model?.Snapshot.Service?.InstallMode;
            var agents = AgentRules.OpenOnAgents(firstRun: true, mode, _agents.Clients);
            Log.Information("first run: install mode {Mode}, {Count} agent apps, open on Agents: {Agents}",
                mode ?? "unknown", _agents.Clients?.Count ?? -1, agents);
            if (agents && _window is { } window) window.ViewModel.Page = TrayPage.Agents;
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "first run check failed");
        }
    }

    /// <summary>Opens on the target, or on the page last shown; an untargeted activation keeps a shown window's page.</summary>
    public void OpenWindow(TrayPage? page)
    {
        if (_quitting || _model is null) return;
        if (page is { } target) _page = target;
        if (_window is null)
        {
            var built = new TrayWindow(new TrayViewModel(this, _page));
            _window = built;
            built.ViewModel.PageShown += (_, shown) =>
            {
                if (!ReferenceEquals(_window, built)) return;
                _page = shown;
                OnPageShown(shown);
            };
            built.Closed += (_, _) =>
            {
                if (ReferenceEquals(_window, built)) _window = null;
            };
            built.Show();
            Log.Information("window opened ({Page}, {Theme})", _page, AppTheme.Current);
            OnPageShown(_page);
        }
        else
        {
            _window.ViewModel.Page = _page;
            if (_window.WindowState == WindowState.Minimized) _window.WindowState = WindowState.Normal;
            _window.Show();
        }
        _window.Activate();
        // Fresh data at once rather than at the next hidden-pace tick.
        if (_timer is { } timer)
        {
            timer.Stop();
            timer.Interval = TimeSpan.FromMilliseconds(50);
            timer.Start();
        }
    }

    private void OnPageShown(TrayPage page)
    {
        if (page == TrayPage.Agents && _agents is { IsStale: true, IsLoading: false })
            _ = _agents.RefreshAsync();
        if (page == TrayPage.Activity) _window?.ViewModel.Activity.Refresh();
        if (page == TrayPage.Settings) _trayAtSignIn = null;
    }

    private void ReapplyTheme(bool force)
    {
        var before = AppTheme.Current;
        ApplyTheme();
        if ((!force && before == AppTheme.Current) || _window is not { } old) return;

        var bounds = old.WindowState == WindowState.Normal ? new Rect(old.Left, old.Top, old.Width, old.Height) : old.RestoreBounds;
        var maximized = old.WindowState == WindowState.Maximized;
        _window = null;
        old.Close();
        OpenWindow(_page);
        if (_window is { } rebuilt && !bounds.IsEmpty)
        {
            rebuilt.WindowStartupLocation = WindowStartupLocation.Manual;
            rebuilt.Left = bounds.Left;
            rebuilt.Top = bounds.Top;
            rebuilt.Width = bounds.Width;
            rebuilt.Height = bounds.Height;
            if (maximized) rebuilt.WindowState = WindowState.Maximized;
        }
        Log.Information("window re-themed ({Theme})", AppTheme.Current);
    }

    private void ApplyTheme() =>
        AppTheme.Apply(TrayTheme.Resolve(_settings.Theme, WindowsState.AppsUseLightTheme(), WindowsState.HighContrast));

    // ----- the menu -----

    private void OpenMenu(Point screenPixels)
    {
        if (_quitting || _icon is null) return;
        TrayMenu.Open(MenuActions(), screenPixels, _icon.Source);
    }

    internal TrayMenuActions MenuActions()
    {
        var snapshot = _model?.Snapshot ?? TraySnapshot.Initial;
        var entries = TrayMenuModel.Entries(_model?.State ?? snapshot.State, live: snapshot.Live is not null, paused: snapshot.Live?.Paused == true,
            callInProgress: snapshot.Live?.Current is not null, busy: _model?.IsBusy == true);
        return new TrayMenuActions(
            entries,
            Open: () => OpenWindow(null),
            CheckForUpdates: () => _dispatcher.BeginInvoke(() =>
            {
                OpenWindow(TrayPage.Settings);
                _ = CheckForUpdatesAsync();
            }),
            StartService: () => RunFromMenu(m => m.StartAsync()),
            StopService: () => RunFromMenu(m => m.StopAsync()),
            PauseAgents: () => RunFromMenu(m => m.PauseAsync()),
            ResumeAgents: () => RunFromMenu(m => m.ResumeAsync()),
            StopCurrentAction: () => RunFromMenu(m => m.CancelCurrentAsync()),
            Quit: () => _dispatcher.BeginInvoke(() => _ = QuitFromMenuAsync()));
    }

    /// <summary>
    /// A menu action: run it; a failure, or a note ("Nothing was running..."), is shown on the Status page if the window
    /// is open, else as a notification.
    /// </summary>
    private void RunFromMenu(Func<TrayModel, Task<ActionOutcome>> action) => _dispatcher.BeginInvoke(async () =>
    {
        if (_model is null) return;
        try
        {
            var outcome = await action(_model);
            if (outcome.Ok && outcome.Message.Length == 0) return;
            if (WindowVisible) _window!.ViewModel.Status.ShowOutcome(outcome);
            else
            {
                _notificationPage = TrayPage.Status;
                _icon?.ShowNotification(TrayStrings.Notice_Title, outcome.Message);
            }
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "menu action failed");
        }
    });

    /// <summary>Quit from the menu: when the service runs, ask whether to stop it too (Cancel keeps the tray).</summary>
    private async Task QuitFromMenuAsync()
    {
        if (_quitting) return;
        if (_model is { } model && StatusRules.IsUp(model.State))
        {
            var dialogs = new DialogService(_window);
            var choice = dialogs.Choose(TrayStrings.Notice_Title, TrayStrings.Quit_Heading, TrayStrings.Quit_Message,
                TrayStrings.Quit_StopAndQuit, TrayStrings.Quit_KeepRunning, QuitDialogId);
            Log.Information("quit: {Choice}", choice switch
            {
                DialogChoice.Primary => "stop the service and quit",
                DialogChoice.Secondary => "quit, keep the service running",
                _ => "cancelled",
            });
            if (choice == DialogChoice.Cancel) return;
            if (choice == DialogChoice.Primary)
            {
                var outcome = await model.StopAsync();
                if (!outcome.Ok) dialogs.ShowMessage(TrayStrings.Notice_Title, TrayStrings.Quit_StopFailed + " " + outcome.Message);
            }
        }
        Quit("menu");
    }

    // ----- quitting -----

    /// <summary>
    /// Ends the tray from the dispatcher, never inside the hidden window's own message handler: an open tray menu is
    /// closed first, and the quit runs once its loop has returned.
    /// </summary>
    public void Quit(string reason, int exitCode = 0) => _dispatcher.BeginInvoke(() => QuitNow(reason, exitCode: exitCode));

    private void QuitNow(string reason, bool insideWindowMessage = false, int exitCode = 0)
    {
        if (_quitting) return;
        if (insideWindowMessage) TrayMenu.Close();
        else if (TrayMenu.Close(() => QuitNow(reason, exitCode: exitCode))) return;
        _quitting = true;
        _iconRetry?.Stop();
        _timer?.Stop();
        _cleanUp?.Stop();
        _updates?.Dispose();
        ExitReason = reason;
        Log.Information("quitting ({Reason})", reason);
        try
        {
            _icon?.Hide();
            foreach (var window in Application.Current?.Windows.OfType<Window>().ToList() ?? [])
                window.Close();
            if (!insideWindowMessage)
            {
                _icon?.Dispose();
                _icon = null;
            }
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "closing windows on quit");
        }
        Application.Current?.Shutdown(exitCode);
    }

    /// <summary>WPF ends the dispatcher after this returns; the icon goes now, the hidden window at Dispose.</summary>
    private void OnSessionEnding(string reason)
    {
        if (_quitting) return;
        TrayMenu.Close();
        _quitting = true;
        _timer?.Stop();
        ExitReason = "session ending (" + reason + ")";
        Log.Information("Windows asked the tray to close: {Reason}", ExitReason);
        try
        {
            _icon?.Hide();
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "removing the icon at session end");
        }
    }

    public void Dispose()
    {
        _timer?.Stop();
        _icon?.Dispose();
        _icon = null;
        _updates?.Dispose();
        _http?.Dispose();
        _backend?.Dispose();
    }

    /// <summary>The tray's version: its informational version (the package version build.sh passes).</summary>
    private static string CurrentVersion()
    {
        var info = typeof(TrayHost).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion;
        if (string.IsNullOrEmpty(info)) return typeof(TrayHost).Assembly.GetName().Version?.ToString() ?? "";
        var plus = info.IndexOf('+');
        return plus > 0 ? info[..plus] : info;
    }
}
