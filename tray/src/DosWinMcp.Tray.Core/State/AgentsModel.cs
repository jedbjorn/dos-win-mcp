// dos-win-mcp's own: the Agents page's data and commands, with no UI: the list of agent apps (clients list), connect,
// disconnect and built-in computer use, one command at a time per app.

using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.State;

/// <summary>What happened to one app's last command, for the line under its row.</summary>
/// <param name="ManualSteps">Steps the user must do by hand (computer use that needs administrator rights).</param>
public sealed record AgentNote(bool Ok, string Message, IReadOnlyList<string> ManualSteps)
{
    public static AgentNote Info(string message) => new(true, message, []);

    public static AgentNote Problem(string message) => new(false, message, []);
}

public sealed class AgentsModel
{
    /// <summary>A list older than this is read again when the page is shown.</summary>
    public static readonly TimeSpan Stale = TimeSpan.FromSeconds(15);

    private readonly IBackend _backend;
    private readonly TimeProvider _clock;
    private readonly Action<string> _log;
    private readonly HashSet<string> _working = new(StringComparer.Ordinal);
    private readonly Dictionary<string, AgentNote> _notes = new(StringComparer.Ordinal);
    private bool _loading;

    public AgentsModel(IBackend backend, TimeProvider? clock = null, Action<string>? log = null)
    {
        _backend = backend ?? throw new ArgumentNullException(nameof(backend));
        _clock = clock ?? TimeProvider.System;
        _log = log ?? (_ => { });
    }

    public event EventHandler? Changed;

    /// <summary>The apps, <c>other</c> last; null until the first read worked.</summary>
    public IReadOnlyList<ClientInfo>? Clients { get; private set; }

    /// <summary>Why the last read failed (null when it worked).</summary>
    public BackendError? Error { get; private set; }

    public DateTimeOffset? LoadedAt { get; private set; }

    public bool IsLoading => _loading;

    public bool IsWorking(string id) => _working.Contains(id);

    public AgentNote? NoteFor(string id) => _notes.GetValueOrDefault(id);

    public bool IsStale => LoadedAt is not { } at || _clock.GetUtcNow() - at >= Stale;

    public async Task RefreshAsync(CancellationToken cancellationToken = default)
    {
        if (_loading) return;
        _loading = true;
        Changed?.Invoke(this, EventArgs.Empty);
        try
        {
            var result = await _backend.ListClientsAsync(cancellationToken);
            if (result.Error?.Kind == BackendErrorKind.Cancelled) return;
            LoadedAt = _clock.GetUtcNow();
            if (result.Ok)
            {
                Clients = AgentRules.Ordered(result.Value!);
                Error = null;
            }
            else
            {
                if (Error?.Code != result.Error!.Code) _log("clients list: " + result.Error.Message + " " + result.Error.Detail);
                Error = result.Error;
            }
        }
        finally
        {
            _loading = false;
            Changed?.Invoke(this, EventArgs.Empty);
        }
    }

    /// <summary>Connect or Disconnect. The row's line says what happened, and the list is read again.</summary>
    public async Task<AgentNote> ConnectAsync(string id, bool connect, CancellationToken cancellationToken = default)
    {
        if (!_working.Add(id)) return AgentNote.Problem(TrayStrings.Busy_AlreadyWorking);
        _notes.Remove(id);
        Changed?.Invoke(this, EventArgs.Empty);
        AgentNote note;
        try
        {
            _log($"clients {(connect ? "connect" : "disconnect")} {id} (asked by the user)");
            var result = await _backend.ClientAsync(id, connect, cancellationToken);
            if (result.Ok)
            {
                var value = result.Value!;
                if (value.Client is { } client) Replace(client);
                var name = value.Client?.Name ?? NameOf(id);
                var message = value.Message.Length > 0
                    ? value.Message
                    : connect ? TrayStrings.Agent_ConnectedMessage(name) : TrayStrings.Agent_DisconnectedMessage(name);
                if (value.RestartNeeded && value.Client?.RestartHint is { Length: > 0 } hint && !message.Contains(hint, StringComparison.Ordinal))
                    message += " " + hint;
                note = AgentNote.Info(message);
            }
            else
            {
                _log($"clients {(connect ? "connect" : "disconnect")} {id}: {result.Error!.Message} {result.Error.Detail}");
                note = AgentNote.Problem(result.Error!.Message);
            }
        }
        finally
        {
            _working.Remove(id);
        }
        _notes[id] = note;
        Changed?.Invoke(this, EventArgs.Empty);
        await RefreshAsync(cancellationToken);
        return note;
    }

    /// <summary>Built-in computer use: check, turn off or turn on. Steps the backend could not do are shown, never done silently.</summary>
    public async Task<AgentNote> ComputerUseAsync(string id, ComputerUseAction action, CancellationToken cancellationToken = default)
    {
        if (!_working.Add(id)) return AgentNote.Problem(TrayStrings.Busy_AlreadyWorking);
        _notes.Remove(id);
        Changed?.Invoke(this, EventArgs.Empty);
        AgentNote note;
        try
        {
            _log($"clients computer-use {id} {action.ToString().ToLowerInvariant()} (asked by the user)");
            var result = await _backend.ComputerUseAsync(id, action, cancellationToken);
            if (result.Ok)
            {
                var value = result.Value!;
                if (Clients?.FirstOrDefault(c => c.Id == id) is { } client) Replace(client with { ComputerUse = value.State });
                var steps = value.ManualSteps;
                string message;
                if (value.NeedsAdmin) message = TrayStrings.ComputerUse_NeedsAdmin;
                else if (steps.Count > 0) message = TrayStrings.ComputerUse_ManualSteps;
                else if (value.Message.Length > 0) message = value.Message;
                else message = TrayStrings.ComputerUse_Now(AgentRules.ComputerUseText(value.State));
                // needs_admin or manual steps: the backend changed nothing (contract); the row lists the steps.
                note = new AgentNote(!value.NeedsAdmin && steps.Count == 0, message, steps);
            }
            else
            {
                _log($"clients computer-use {id}: {result.Error!.Message} {result.Error.Detail}");
                note = AgentNote.Problem(result.Error!.Message);
            }
        }
        finally
        {
            _working.Remove(id);
        }
        _notes[id] = note;
        Changed?.Invoke(this, EventArgs.Empty);
        return note;
    }

    private void Replace(ClientInfo client)
    {
        if (Clients is null) return;
        Clients = AgentRules.Ordered(Clients.Select(c => c.Id == client.Id ? client : c).ToList());
    }

    private string NameOf(string id) => Clients?.FirstOrDefault(c => c.Id == id)?.Name ?? id;
}
