// dos-win-mcp's own (the panel follows rst-c's Updates page, reduced to one product): the Settings page's Updates
// panel and the Status page's "a new version is available" line, over UpdateService's snapshot. Reads no file: every
// value comes from the snapshot, the setting the tray read at start, and the service's sessions.

using DosWinMcp.Tray.Mvvm;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Updates;

namespace DosWinMcp.Tray.Windows;

internal sealed class UpdatesViewModel : ObservableObject
{
    private readonly ITrayHost _host;
    private string? _saveError;

    public UpdatesViewModel(ITrayHost host)
    {
        _host = host;
        CheckNowCommand = new AsyncRelayCommand(host.CheckForUpdatesAsync, () => Snapshot is { Checking: false });
        UpdateCommand = new RelayCommand(host.Update, () => Snapshot is { CanUpdate: true });
        OpenReleasePageCommand = new RelayCommand(host.OpenReleasePage);
        SeeUpdateCommand = new RelayCommand(() => SeeUpdateRequested?.Invoke(this, EventArgs.Empty));
    }

    /// <summary>The Status page's link: the window shows the Settings page.</summary>
    public event EventHandler? SeeUpdateRequested;

    public AsyncRelayCommand CheckNowCommand { get; }

    public RelayCommand UpdateCommand { get; }

    public RelayCommand OpenReleasePageCommand { get; }

    public RelayCommand SeeUpdateCommand { get; }

    private UpdateSnapshot? Snapshot => _host.Updates;

    /// <summary>The update checks started (false: the panel says only the version).</summary>
    public bool IsAvailable => Snapshot is not null;

    public string InstalledText => Snapshot?.Installed?.ToString() ?? TrayStrings.Updates_DevBuild(_host.AppVersion);

    public string LatestText => Snapshot?.Latest?.ToString() ?? TrayStrings.Updates_NotKnown;

    public string LastCheckedText => UpdateText.When(Snapshot?.LastCheckedUtc, DateTimeOffset.Now);

    private UpdateStatus Status => Snapshot?.StatusAt(DateTimeOffset.UtcNow) ?? UpdateStatus.DevBuild;

    public string StatusText => UpdateText.Status(Status);

    public bool IsPillSuccess => Status == UpdateStatus.UpToDate;

    public bool IsPillInfo => Status == UpdateStatus.Available;

    public bool IsPillWarning => Status is UpdateStatus.CouldNotCheck or UpdateStatus.NotCheckedRecently;

    public bool IsPillNeutral => Status is UpdateStatus.NotChecked or UpdateStatus.DevBuild;

    public bool Checking => Snapshot?.Checking == true;

    public string? FailureText => Snapshot?.Failure is { } failure ? TrayStrings.Updates_CheckFailed(UpdateText.Net(failure.Failure, failure.Status)) : null;

    public bool HasFailure => FailureText is not null && !Checking;

    public bool ChecksOff => Snapshot is { AutomaticChecks: false };

    public bool AutomaticChecks
    {
        get => Snapshot?.AutomaticChecks ?? _host.CheckForUpdatesSetting;
        set
        {
            if (value == AutomaticChecks) return;
            SaveError = _host.SetCheckForUpdates(value) ? null : TrayStrings.Settings_SaveFailed;
            Refresh();
        }
    }

    public bool ShowUpdate => Snapshot is { CanUpdate: true };

    public string UpdateButtonText => TrayStrings.Updates_Update(Snapshot?.Latest?.ToString() ?? "");

    /// <summary>A newer release, and this copy does not update itself: a link to the release page.</summary>
    public bool ShowReleasePage => Snapshot is { UpdateAvailable: true, Method: UpdateMethod.ReleasePage };

    /// <summary>The agents to quit before Update (not OpenCode, not direct callers).</summary>
    public string? AgentsWarning
    {
        get
        {
            if (!ShowUpdate) return null;
            var agents = _host.AgentsToQuit;
            return agents.Count == 0 ? null : TrayStrings.Updates_QuitAgents(string.Join(", ", agents));
        }
    }

    public bool HasAgentsWarning => AgentsWarning is not null;

    public string? InstallText => Snapshot is { } s ? UpdateText.Install(s.Install) : null;

    public bool InstallBusy => Snapshot?.Install.IsBusy == true;

    public bool HasInstallNote => InstallText is not null && InstallBusy;

    public bool HasInstallError => InstallText is not null && !InstallBusy;

    public string? ResultText => Snapshot?.Result is { } result ? UpdateText.Result(result) : null;

    public bool HasResultSuccess => Snapshot?.Result is { Outcome: UpdateOutcome.Installed };

    public bool HasResultWarning => Snapshot?.Result is { } r && r.Outcome != UpdateOutcome.Installed;

    /// <summary>The Status page's line: a newer version is known.</summary>
    public string? BannerText => Snapshot is { UpdateAvailable: true, Latest: { } latest } ? TrayStrings.Updates_Banner(latest.ToString()) : null;

    public bool ShowBanner => BannerText is not null;

    public string? SaveError
    {
        get => _saveError;
        private set
        {
            if (SetField(ref _saveError, value)) OnPropertyChanged(nameof(HasSaveError));
        }
    }

    public bool HasSaveError => !string.IsNullOrEmpty(_saveError);

    public void Refresh()
    {
        foreach (var name in Names) OnPropertyChanged(name);
        System.Windows.Input.CommandManager.InvalidateRequerySuggested();
    }

    private static readonly string[] Names =
    [
        nameof(IsAvailable), nameof(InstalledText), nameof(LatestText), nameof(LastCheckedText), nameof(StatusText),
        nameof(IsPillSuccess), nameof(IsPillInfo), nameof(IsPillWarning), nameof(IsPillNeutral), nameof(Checking),
        nameof(FailureText), nameof(HasFailure), nameof(ChecksOff), nameof(AutomaticChecks), nameof(ShowUpdate),
        nameof(UpdateButtonText), nameof(ShowReleasePage), nameof(AgentsWarning), nameof(HasAgentsWarning),
        nameof(InstallText), nameof(InstallBusy), nameof(HasInstallNote), nameof(HasInstallError), nameof(ResultText),
        nameof(HasResultSuccess), nameof(HasResultWarning), nameof(BannerText), nameof(ShowBanner),
    ];
}
