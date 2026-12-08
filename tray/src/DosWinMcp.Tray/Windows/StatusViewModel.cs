// dos-win-mcp's own: the Status page: the service's state with Start/Stop/Restart and Pause/Resume, what is happening
// now with "Stop current action", the agents connected now, and the details (port, account, administrator rights).

using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Mvvm;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Windows;

/// <summary>How the state pill is drawn.</summary>
public enum PillKind
{
    Neutral,
    Success,
    Info,
    Warning,
    Error,
}

internal sealed class StatusViewModel : ObservableObject
{
    private readonly ITrayHost _host;
    private string _headline = "";
    private string _explanation = "";
    private PillKind _pill;
    private bool _canStart, _canStop, _canPause, _canResume, _canStopCurrent, _isBusy, _up;
    private string _busyText = "";
    private string? _problem;
    private string _actionMessage = "";
    private bool _actionFailed;
    private string _nowText = "";
    private IReadOnlyList<string> _sessions = [];
    private string _port = "", _account = "", _admin = "", _signIn = "", _version = "";
    private bool _adminHint, _recording, _isLive;

    public StatusViewModel(ITrayHost host)
    {
        _host = host;
        StartCommand = new AsyncRelayCommand(() => RunAsync(host.Model.StartAsync), () => CanStart);
        StopCommand = new AsyncRelayCommand(() => RunAsync(host.Model.StopAsync), () => CanStop);
        RestartCommand = new AsyncRelayCommand(() => RunAsync(host.Model.RestartAsync), () => CanStop);
        PauseCommand = new AsyncRelayCommand(() => RunAsync(host.Model.PauseAsync), () => CanPause);
        ResumeCommand = new AsyncRelayCommand(() => RunAsync(host.Model.ResumeAsync), () => CanResume);
        StopCurrentCommand = new AsyncRelayCommand(() => RunAsync(host.Model.CancelCurrentAsync), () => CanStopCurrent);
        Refresh();
    }

    public AsyncRelayCommand StartCommand { get; }
    public AsyncRelayCommand StopCommand { get; }
    public AsyncRelayCommand RestartCommand { get; }
    public AsyncRelayCommand PauseCommand { get; }
    public AsyncRelayCommand ResumeCommand { get; }
    public AsyncRelayCommand StopCurrentCommand { get; }

    public string Headline { get => _headline; private set => SetField(ref _headline, value); }
    public string Explanation { get => _explanation; private set => SetField(ref _explanation, value); }

    public PillKind Pill
    {
        get => _pill;
        private set
        {
            if (!SetField(ref _pill, value)) return;
            OnPropertyChanged(nameof(IsPillSuccess));
            OnPropertyChanged(nameof(IsPillInfo));
            OnPropertyChanged(nameof(IsPillWarning));
            OnPropertyChanged(nameof(IsPillError));
            OnPropertyChanged(nameof(IsPillNeutral));
        }
    }

    public bool IsPillSuccess => _pill == PillKind.Success;
    public bool IsPillInfo => _pill == PillKind.Info;
    public bool IsPillWarning => _pill == PillKind.Warning;
    public bool IsPillError => _pill == PillKind.Error;
    public bool IsPillNeutral => _pill == PillKind.Neutral;

    public bool CanStart { get => _canStart; private set => SetField(ref _canStart, value); }
    public bool CanStop { get => _canStop; private set => SetField(ref _canStop, value); }
    public bool CanPause { get => _canPause; private set => SetField(ref _canPause, value); }
    public bool CanResume { get => _canResume; private set => SetField(ref _canResume, value); }
    public bool CanStopCurrent { get => _canStopCurrent; private set => SetField(ref _canStopCurrent, value); }
    public bool IsBusy { get => _isBusy; private set => SetField(ref _isBusy, value); }
    public string BusyText { get => _busyText; private set => SetField(ref _busyText, value); }

    /// <summary>Start shows while the service is down, Stop and Restart while it is up.</summary>
    public bool ShowStart => !_up;

    public bool IsLive { get => _isLive; private set => SetField(ref _isLive, value); }

    public string? Problem
    {
        get => _problem;
        private set
        {
            if (SetField(ref _problem, value)) OnPropertyChanged(nameof(HasProblem));
        }
    }

    public bool HasProblem => !string.IsNullOrEmpty(_problem);

    /// <summary>The last action's outcome when it failed or said something (cleared by the next action).</summary>
    public string ActionMessage
    {
        get => _actionMessage;
        private set
        {
            if (!SetField(ref _actionMessage, value)) return;
            OnPropertyChanged(nameof(HasActionMessage));
            OnPropertyChanged(nameof(ShowActionError));
            OnPropertyChanged(nameof(ShowActionNote));
        }
    }

    public bool HasActionMessage => _actionMessage.Length > 0;

    public bool ActionFailed { get => _actionFailed; private set => SetField(ref _actionFailed, value); }

    public string NowText { get => _nowText; private set => SetField(ref _nowText, value); }
    public bool Recording { get => _recording; private set => SetField(ref _recording, value); }

    public IReadOnlyList<string> Sessions
    {
        get => _sessions;
        private set
        {
            if (_sessions.SequenceEqual(value)) return;
            _sessions = value;
            OnPropertyChanged();
            OnPropertyChanged(nameof(HasSessions));
        }
    }

    public bool HasSessions => _sessions.Count > 0;

    public string PortText { get => _port; private set => SetField(ref _port, value); }
    public string AccountText { get => _account; private set => SetField(ref _account, value); }
    public string AdminText { get => _admin; private set => SetField(ref _admin, value); }
    public bool ShowAdminHint { get => _adminHint; private set => SetField(ref _adminHint, value); }
    public string SignInText { get => _signIn; private set => SetField(ref _signIn, value); }
    public string VersionText { get => _version; private set => SetField(ref _version, value); }

    public void Refresh()
    {
        var model = _host.Model;
        var snapshot = model.Snapshot;
        var state = snapshot.State;
        var now = DateTimeOffset.UtcNow;

        Headline = StatusRules.Headline(state);
        Explanation = StatusRules.Explanation(state);
        Pill = state switch
        {
            DisplayState.Running => PillKind.Success,
            DisplayState.Active => PillKind.Info,
            DisplayState.Paused => PillKind.Warning,
            DisplayState.NotInstalled or DisplayState.Unknown => PillKind.Error,
            _ => PillKind.Neutral,
        };

        var live = snapshot.Live;
        IsBusy = model.IsBusy;
        BusyText = model.BusyText;
        _up = StatusRules.IsUp(state);
        CanStop = !model.IsBusy && _up;
        OnPropertyChanged(nameof(ShowStart));
        CanStart = !model.IsBusy && StatusRules.CanStart(state);
        IsLive = live is not null;
        CanPause = live is { Paused: false } && !model.IsBusy;
        CanResume = live is { Paused: true } && !model.IsBusy;
        CanStopCurrent = live?.Current is not null;
        Problem = StatusRules.Problem(snapshot, model.Port);

        if (live is null) NowText = TrayStrings.Status_NotLive;
        else if (live.Current is { } call)
            NowText = TrayStrings.Status_Now(AgentRules.ClientDisplayName(call.Client), call.Tool,
                TimeText.Duration(now - TimeText.FromUnix(call.StartedAt)));
        else NowText = TrayStrings.Status_Idle;
        Recording = live?.Recording == true;

        Sessions = live is null
            ? []
            : AgentRules.ConnectedApps(live.Sessions).Select(a => a.LastCallAt > 0
                    ? TrayStrings.Status_SessionLine(Name(a), TimeText.Ago(TimeText.FromUnix(a.LastCallAt), now))
                    : TrayStrings.Status_SessionNoCalls(Name(a)))
                .ToList();

        var service = snapshot.Service;
        PortText = model.Port.ToString(System.Globalization.CultureInfo.InvariantCulture);
        AccountText = live?.User is { Length: > 0 } user ? user : TrayStrings.Status_NotKnown;
        var elevated = live?.Elevated ?? service?.Elevated;
        AdminText = elevated switch
        {
            true => TrayStrings.Status_Yes,
            false => TrayStrings.Status_No,
            _ => TrayStrings.Status_NotKnown,
        };
        ShowAdminHint = elevated == true;
        SignInText = service?.Autostart switch
        {
            true => TrayStrings.Status_Yes,
            false => TrayStrings.Status_No,
            _ => TrayStrings.Status_NotKnown,
        };
        VersionText = live?.Version is { Length: > 0 } v ? v : service?.Version is { Length: > 0 } sv ? sv : TrayStrings.Status_NotKnown;
        RelayCommand.Refresh();
    }

    private static string Name(ConnectedApp a) => a.Version.Length > 0 ? a.Name + " " + a.Version : a.Name;

    /// <summary>Shows an action's outcome (a menu action's failure while the window is open).</summary>
    public void ShowOutcome(ActionOutcome outcome)
    {
        ActionFailed = !outcome.Ok;
        ActionMessage = outcome.Message;
        OnPropertyChanged(nameof(ShowActionError));
        OnPropertyChanged(nameof(ShowActionNote));
        Refresh();
    }

    /// <summary>A failed action's sentence, in the error banner.</summary>
    public bool ShowActionError => HasActionMessage && ActionFailed;

    /// <summary>A done action that has something to say ("Nothing was running..."), in the info banner.</summary>
    public bool ShowActionNote => HasActionMessage && !ActionFailed;

    private async Task RunAsync(Func<CancellationToken, Task<ActionOutcome>> action)
    {
        ActionMessage = "";
        ShowOutcome(await action(CancellationToken.None));
    }
}
