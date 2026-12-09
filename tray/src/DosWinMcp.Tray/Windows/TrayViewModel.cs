// dos-win-mcp's own (the page and theme handling follows rst-c src/RST.Tray/Windows/TrayViewModel.cs): the window's
// view-model: the four pages (Status, Activity, Agents, Settings) over the UI-free TrayModel and AgentsModel, and the
// Settings page's Updates panel over UpdateService.

using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.State;
using DosWinMcp.Tray.Mvvm;
using DosWinMcp.Tray.Updates;

namespace DosWinMcp.Tray.Windows;

/// <summary>The window's pages, in tab order.</summary>
public enum TrayPage
{
    Status,
    Activity,
    Agents,
    Settings,
}

/// <summary>What the window's view-models need from the tray.</summary>
internal interface ITrayHost
{
    TrayModel Model { get; }

    AgentsModel Agents { get; }

    TrayThemeChoice ThemeChoice { get; }

    /// <summary>Saves the theme; the window is rebuilt in it. False when it could not be saved.</summary>
    bool SetTheme(TrayThemeChoice choice);

    /// <summary>The Run value exists (null: unreadable).</summary>
    bool? TrayAtSignIn { get; }

    bool SetTrayAtSignIn(bool on);

    string AppVersion { get; }

    /// <summary>The service's log folder when it said where its log is, else the state folder.</summary>
    string LogFolder { get; }

    void OpenLogFolder();

    bool CopyToClipboard(string text);

    /// <summary>The update checks' state now (null: they did not start).</summary>
    UpdateSnapshot? Updates { get; }

    /// <summary>"Check for updates automatically", as saved.</summary>
    bool CheckForUpdatesSetting { get; }

    /// <summary>Saves "Check for updates automatically". False when it could not be saved.</summary>
    bool SetCheckForUpdates(bool on);

    /// <summary>Check now (whatever the setting).</summary>
    Task CheckForUpdatesAsync();

    /// <summary>Update: asks about open agents first, then downloads, checks and hands over to the updater.</summary>
    void Update();

    /// <summary>Opens the latest release's page on GitHub in the browser.</summary>
    void OpenReleasePage();

    /// <summary>The connected agent apps to quit before an update (not OpenCode, not direct callers).</summary>
    IReadOnlyList<string> AgentsToQuit { get; }
}

internal sealed class TrayViewModel : ObservableObject
{
    private readonly ITrayHost _host;
    private TrayPage _page;

    public TrayViewModel(ITrayHost host, TrayPage page)
    {
        _host = host ?? throw new ArgumentNullException(nameof(host));
        _page = page;
        Status = new StatusViewModel(host);
        Activity = new ActivityViewModel(host);
        Agents = new AgentsViewModel(host);
        Settings = new SettingsViewModel(host);
        Updates = new UpdatesViewModel(host);
        Updates.SeeUpdateRequested += (_, _) => Page = TrayPage.Settings;
        CloseCommand = new RelayCommand(() => RequestClose?.Invoke(this, EventArgs.Empty));
    }

    public event EventHandler? RequestClose;

    public StatusViewModel Status { get; }

    public ActivityViewModel Activity { get; }

    public AgentsViewModel Agents { get; }

    public SettingsViewModel Settings { get; }

    /// <summary>The Settings page's Updates panel, and the Status page's "a new version is available" line.</summary>
    public UpdatesViewModel Updates { get; }

    public RelayCommand CloseCommand { get; }

    public TrayPage Page
    {
        get => _page;
        set
        {
            if (!SetField(ref _page, value)) return;
            OnPropertyChanged(nameof(PageIndex));
            OnPropertyChanged(nameof(IsStatusPage));
            OnPropertyChanged(nameof(IsActivityPage));
            OnPropertyChanged(nameof(IsAgentsPage));
            OnPropertyChanged(nameof(IsSettingsPage));
            PageShown?.Invoke(this, value);
        }
    }

    /// <summary>The tab control's selected index.</summary>
    public int PageIndex
    {
        get => (int)_page;
        set
        {
            if (value >= 0 && value <= (int)TrayPage.Settings) Page = (TrayPage)value;
        }
    }

    /// <summary>A page was selected (the host reads the agent apps when Agents is shown).</summary>
    public event EventHandler<TrayPage>? PageShown;

    public bool IsStatusPage => _page == TrayPage.Status;

    public bool IsActivityPage => _page == TrayPage.Activity;

    public bool IsAgentsPage => _page == TrayPage.Agents;

    public bool IsSettingsPage => _page == TrayPage.Settings;

    /// <summary>The models changed: every page reads them again (only changed values notify).</summary>
    public void Refresh()
    {
        Status.Refresh();
        if (IsActivityPage) Activity.Refresh();
        Agents.Refresh();
        Settings.Refresh();
        Updates.Refresh();
    }
}
