// dos-win-mcp's own: the Activity, Agents and Settings pages' view-models (Settings follows rst-c's TrayViewModel:
// the theme pills write the choice at once and the window is rebuilt in the new theme).

using System.Collections.ObjectModel;
using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Mvvm;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Windows;

/// <summary>One recent call.</summary>
internal sealed record ActivityRow(long Seq, string Time, string Agent, string Tool, string Summary, string Took, bool Failed);

internal sealed class ActivityViewModel : ObservableObject
{
    private readonly ITrayHost _host;
    private long _shownLatest = -1;
    private int _shownCount = -1;
    private bool _isEmpty = true, _notRunning;

    public ActivityViewModel(ITrayHost host)
    {
        _host = host;
        Refresh();
    }

    /// <summary>Newest first.</summary>
    public ObservableCollection<ActivityRow> Rows { get; } = [];

    public bool IsEmpty { get => _isEmpty; private set => SetField(ref _isEmpty, value); }

    public bool NotRunning { get => _notRunning; private set => SetField(ref _notRunning, value); }

    public void Refresh()
    {
        var events = _host.Model.Activity;
        NotRunning = _host.Model.Snapshot.Live is null && events.Count == 0;
        IsEmpty = !NotRunning && events.Count == 0;
        var latest = events.Count > 0 ? events[^1].Seq : 0;
        if (latest == _shownLatest && events.Count == _shownCount) return;
        _shownLatest = latest;
        _shownCount = events.Count;
        Rows.Clear();
        for (var i = events.Count - 1; i >= 0; i--)
        {
            var e = events[i];
            Rows.Add(new ActivityRow(
                e.Seq,
                TimeText.Clock(TimeText.FromUnix(e.Time), TimeZoneInfo.Local),
                AgentRules.ClientDisplayName(e.Client),
                e.Tool,
                e.Summary,
                e.DurationMs is { } ms ? TimeText.Duration(TimeSpan.FromMilliseconds(ms)) : "",
                !e.Ok));
        }
    }
}

/// <summary>One agent app on the Agents page.</summary>
internal sealed class AgentRowViewModel : ObservableObject
{
    private readonly AgentsViewModel _page;
    private ClientInfo _client;
    private AgentNote? _note;
    private bool _working;
    private string _copied = "";

    public AgentRowViewModel(AgentsViewModel page, ClientInfo client)
    {
        _page = page;
        _client = client;
    }

    public string Id => _client.Id;
    public string Name => _client.Name;
    public AgentState State => AgentRules.StateOf(_client);
    public string StateText => AgentRules.StateText(State);
    public bool IsConnected => State == AgentState.Connected;
    public bool IsSetUp => State is AgentState.ConnectsAfterRestart or AgentState.ConnectsWhenOpen;
    public bool IsNeutral => State is AgentState.NotInstalled or AgentState.NotConnected or AgentState.Manual;
    public string Hint => AgentRules.Hint(_client);
    public string Detail => _client.Detail;
    public bool HasDetail => _client.Detail.Length > 0;
    public bool CanConnect => AgentRules.CanConnect(_client) && !_working;
    public bool CanDisconnect => AgentRules.CanDisconnect(_client) && !_working;
    public bool ShowConnect => AgentRules.CanConnect(_client);
    public bool ShowDisconnect => AgentRules.CanDisconnect(_client);
    public bool CanCopySettings => AgentRules.CanCopySettings(_client);
    public string Snippet => _client.ManualSnippet;
    public bool IsManual => State == AgentState.Manual;
    public bool ShowComputerUse => AgentRules.ShowsComputerUse(_client);
    public string ComputerUseText => TrayStrings.ComputerUse_Label + ": " + AgentRules.ComputerUseText(_client.ComputerUse);
    public string ComputerUseButtonText => AgentRules.ComputerUseButtonText(_client.ComputerUse);
    public bool CanComputerUse => !_working;
    public bool IsWorking => _working;

    public string NoteText => _note?.Message ?? "";
    /// <summary>A done action's note is left out when the line above already says it (the restart hint).</summary>
    public bool HasNote => _note is { Message.Length: > 0 } note && !(note.Ok && Hint.Contains(note.Message.Trim(), StringComparison.Ordinal));
    public bool NoteIsError => _note is { Ok: false };
    /// <summary>The steps to do by hand, numbered ("1. Open Registry Editor ...").</summary>
    public IReadOnlyList<string> ManualSteps => (_note?.ManualSteps ?? []).Select((step, i) => (i + 1).ToString(System.Globalization.CultureInfo.CurrentCulture) + ". " + step).ToList();
    public bool HasManualSteps => _note?.ManualSteps.Count > 0;

    public string CopiedText { get => _copied; set { if (SetField(ref _copied, value)) OnPropertyChanged(nameof(HasCopiedText)); } }
    public bool HasCopiedText => _copied.Length > 0;

    public ComputerUseAction ComputerUseAction => AgentRules.ComputerUseButton(_client.ComputerUse);

    public AgentsViewModel Page => _page;

    public void Update(ClientInfo client, AgentNote? note, bool working)
    {
        var changed = client != _client || note != _note || working != _working;
        _client = client;
        _note = note;
        _working = working;
        if (changed) OnPropertyChanged(string.Empty);
    }
}

internal sealed class AgentsViewModel : ObservableObject
{
    private readonly ITrayHost _host;
    private bool _isLoading;
    private string? _error;

    public AgentsViewModel(ITrayHost host)
    {
        _host = host;
        RefreshCommand = new AsyncRelayCommand(() => host.Agents.RefreshAsync(), () => !host.Agents.IsLoading);
        ConnectCommand = new AsyncRelayCommand<AgentRowViewModel>(row => host.Agents.ConnectAsync(row.Id, connect: true), row => row.CanConnect);
        DisconnectCommand = new AsyncRelayCommand<AgentRowViewModel>(row => host.Agents.ConnectAsync(row.Id, connect: false), row => row.CanDisconnect);
        ComputerUseCommand = new AsyncRelayCommand<AgentRowViewModel>(row => host.Agents.ComputerUseAsync(row.Id, row.ComputerUseAction), row => row.CanComputerUse);
        CopySettingsCommand = new RelayCommand<AgentRowViewModel>(row =>
            row.CopiedText = host.CopyToClipboard(row.Snippet) ? TrayStrings.Agents_Copied : TrayStrings.Agents_CopyFailed);
        Refresh();
    }

    public ObservableCollection<AgentRowViewModel> Rows { get; } = [];

    public AsyncRelayCommand RefreshCommand { get; }
    public AsyncRelayCommand<AgentRowViewModel> ConnectCommand { get; }
    public AsyncRelayCommand<AgentRowViewModel> DisconnectCommand { get; }
    public AsyncRelayCommand<AgentRowViewModel> ComputerUseCommand { get; }
    public RelayCommand<AgentRowViewModel> CopySettingsCommand { get; }

    /// <summary>The first read is running (later reads keep the rows on screen).</summary>
    public bool IsLoading { get => _isLoading; private set => SetField(ref _isLoading, value); }

    public string? Error
    {
        get => _error;
        private set
        {
            if (SetField(ref _error, value)) OnPropertyChanged(nameof(HasError));
        }
    }

    public bool HasError => !string.IsNullOrEmpty(_error);

    public void Refresh()
    {
        var agents = _host.Agents;
        IsLoading = agents.IsLoading && agents.Clients is null;
        Error = agents.Error?.Message;
        var clients = agents.Clients ?? [];
        if (Rows.Count != clients.Count || Rows.Select(r => r.Id).Where((id, i) => id != clients[i].Id).Any())
        {
            Rows.Clear();
            foreach (var c in clients) Rows.Add(new AgentRowViewModel(this, c));
        }
        for (var i = 0; i < clients.Count; i++)
            Rows[i].Update(clients[i], agents.NoteFor(clients[i].Id), agents.IsWorking(clients[i].Id));
        RelayCommand.Refresh();
    }
}

internal sealed class SettingsViewModel : ObservableObject
{
    private readonly ITrayHost _host;
    private string? _saveError;
    private bool _changingService;
    private bool? _trayAtSignIn;

    public SettingsViewModel(ITrayHost host)
    {
        _host = host;
        _trayAtSignIn = host.TrayAtSignIn;
        OpenLogFolderCommand = new RelayCommand(host.OpenLogFolder);
        Refresh();
    }

    public RelayCommand OpenLogFolderCommand { get; }

    public bool ThemeSystem
    {
        get => _host.ThemeChoice == TrayThemeChoice.System;
        set { if (value) SetTheme(TrayThemeChoice.System); }
    }

    public bool ThemeLight
    {
        get => _host.ThemeChoice == TrayThemeChoice.Light;
        set { if (value) SetTheme(TrayThemeChoice.Light); }
    }

    public bool ThemeDark
    {
        get => _host.ThemeChoice == TrayThemeChoice.Dark;
        set { if (value) SetTheme(TrayThemeChoice.Dark); }
    }

    /// <summary>"Start the service when I sign in": what the CLI said; null until it answered.</summary>
    public bool ServiceAtSignIn
    {
        get => _host.Model.Snapshot.Service?.Autostart == true;
        set
        {
            if (_changingService || _host.Model.Snapshot.Service?.Autostart is null || value == ServiceAtSignIn) return;
            _ = SetServiceAtSignInAsync(value);
        }
    }

    public bool CanChangeServiceAtSignIn => !_changingService && _host.Model.Snapshot.Service?.Autostart is not null;

    public bool ServiceAtSignInUnknown => _host.Model.Snapshot.Service?.Autostart is null;

    public bool TrayAtSignIn
    {
        get => _trayAtSignIn == true;
        set
        {
            if (value == TrayAtSignIn) return;
            if (_host.SetTrayAtSignIn(value))
            {
                _trayAtSignIn = value;
                SaveError = null;
            }
            else
            {
                SaveError = TrayStrings.Settings_SaveFailed;
            }
            OnPropertyChanged();
        }
    }

    public string? SaveError
    {
        get => _saveError;
        private set
        {
            if (SetField(ref _saveError, value)) OnPropertyChanged(nameof(HasSaveError));
        }
    }

    public bool HasSaveError => !string.IsNullOrEmpty(_saveError);

    public string AppVersionText => TrayStrings.Settings_AppVersionFormat(_host.AppVersion);

    public string ServiceVersionText
    {
        get
        {
            var version = _host.Model.Snapshot.Live?.Version is { Length: > 0 } v ? v : _host.Model.Snapshot.Service?.Version ?? "";
            return TrayStrings.Settings_ServiceVersionFormat(version.Length > 0 ? version : TrayStrings.Status_NotKnown);
        }
    }

    public string LogFolder => _host.LogFolder;

    public void Refresh()
    {
        OnPropertyChanged(nameof(ServiceAtSignIn));
        OnPropertyChanged(nameof(CanChangeServiceAtSignIn));
        OnPropertyChanged(nameof(ServiceAtSignInUnknown));
        OnPropertyChanged(nameof(ServiceVersionText));
        OnPropertyChanged(nameof(LogFolder));
    }

    private void SetTheme(TrayThemeChoice choice)
    {
        if (_host.ThemeChoice == choice) return;
        SaveError = _host.SetTheme(choice) ? null : TrayStrings.Settings_SaveFailed;
        OnPropertyChanged(nameof(ThemeSystem));
        OnPropertyChanged(nameof(ThemeLight));
        OnPropertyChanged(nameof(ThemeDark));
    }

    private async Task SetServiceAtSignInAsync(bool on)
    {
        _changingService = true;
        Refresh();
        try
        {
            var outcome = await _host.Model.SetAutostartAsync(on);
            SaveError = outcome.Ok ? null : outcome.Message;
        }
        finally
        {
            _changingService = false;
            Refresh();
        }
    }
}
