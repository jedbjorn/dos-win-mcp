// dos-win-mcp's own: a fake backend for the tests (and for trying the models without a service): it answers in the
// contract's shapes from fields a test sets, records every call, and can fail any call the way the real one does.

using DosWinMcp.Tray.Backend;

namespace DosWinMcp.Tray.Tests;

public sealed class FakeBackend : IBackend
{
    public List<string> Calls { get; } = [];

    // ----- what the fake service looks like -----

    public bool CliInstalled { get; set; } = true;
    public ServiceState State { get; set; } = ServiceState.Stopped;
    public int Port { get; set; } = 8765;
    public bool? Autostart { get; set; } = false;
    public bool Paused { get; set; }
    public CurrentCall? Current { get; set; }
    public List<SessionInfo> Sessions { get; } = [];
    public List<ActivityEvent> Events { get; } = [];
    public List<ClientInfo> Clients { get; } = [];

    /// <summary>The control interface's answer while running: null answers normally; set it to fail every control call.</summary>
    public BackendError? ControlFailure { get; set; }

    /// <summary>Fails the next CLI call (once).</summary>
    public BackendError? NextCliFailure { get; set; }

    /// <summary>Per client: what <c>computer-use</c> answers.</summary>
    public Dictionary<string, ComputerUseResult> ComputerUseAnswers { get; } = [];

    /// <summary>Per client: how <c>computer-use</c> fails (the real CLI's <c>{"ok": false, ...}</c>, kept in <see cref="BackendError.Reply"/>).</summary>
    public Dictionary<string, BackendError> ComputerUseFailures { get; } = [];

    /// <summary>Per client: how <c>connect</c> / <c>disconnect</c> fail.</summary>
    public Dictionary<string, BackendError> ClientFailures { get; } = [];

    /// <summary>A CLI failure as the real backend gives it: the code, the message, and the whole reply.</summary>
    public static BackendError CliFailure(string json)
    {
        var reply = BackendJson.ParseObject(json) ?? throw new ArgumentException("not a JSON object", nameof(json));
        var (code, message) = BackendJson.ErrorOf(reply);
        return new BackendError(BackendErrorKind.Failed, code, message, "", reply);
    }

    /// <summary>What Connect and Disconnect say; empty for the tray's own sentence.</summary>
    public string ClientMessage { get; set; } = "";

    public static ClientInfo Client(string id, string name, bool installed = true, bool registered = false, bool connected = false,
                                    ComputerUseState computerUse = ComputerUseState.Unknown, string snippet = "", string hint = "",
                                    string detail = "", bool needsRestart = true, bool canConnect = true) =>
        new(id, name, installed, registered, connected, hint, computerUse, snippet, detail, needsRestart, canConnect);

    // ----- CLI -----

    private BackendResult<T>? CliProblem<T>(string call)
    {
        Calls.Add(call);
        if (!CliInstalled) return BackendResult<T>.Fail(BackendErrorKind.NotInstalled, "not_installed", "not installed");
        if (NextCliFailure is { } failure)
        {
            NextCliFailure = null;
            return BackendResult<T>.Fail(failure);
        }
        return null;
    }

    private ServiceStatus Status() => new(State, Port, State == ServiceState.Running ? 4242 : null, "0.3.0", Autostart, false, "task", @"C:\log\desktop-8765.log", "user");

    public Task<BackendResult<ServiceStatus>> ServiceStatusAsync(CancellationToken cancellationToken = default) =>
        Task.FromResult(CliProblem<ServiceStatus>("service status") ?? BackendResult<ServiceStatus>.Success(Status()));

    /// <summary>When set, service start/stop/restart wait for it (to look at the model while a start runs).</summary>
    public TaskCompletionSource? ServiceGate { get; set; }

    public async Task<BackendResult<ServiceActionResult>> ServiceAsync(ServiceVerb verb, CancellationToken cancellationToken = default)
    {
        if (ServiceGate is { } gate) await gate.Task;
        return await ServiceNowAsync(verb);
    }

    private Task<BackendResult<ServiceActionResult>> ServiceNowAsync(ServiceVerb verb)
    {
        if (CliProblem<ServiceActionResult>("service " + verb.ToString().ToLowerInvariant()) is { } problem) return Task.FromResult(problem);
        State = verb == ServiceVerb.Stop ? ServiceState.Stopped : ServiceState.Running;
        if (verb == ServiceVerb.Stop) Paused = false;
        return Task.FromResult(BackendResult<ServiceActionResult>.Success(new ServiceActionResult(Status(), "", Autostart)));
    }

    public Task<BackendResult<ServiceActionResult>> SetAutostartAsync(bool on, CancellationToken cancellationToken = default)
    {
        if (CliProblem<ServiceActionResult>("service autostart " + (on ? "on" : "off")) is { } problem) return Task.FromResult(problem);
        Autostart = on;
        return Task.FromResult(BackendResult<ServiceActionResult>.Success(new ServiceActionResult(null, "", on)));
    }

    public Task<BackendResult<IReadOnlyList<ClientInfo>>> ListClientsAsync(CancellationToken cancellationToken = default) =>
        Task.FromResult(CliProblem<IReadOnlyList<ClientInfo>>("clients list")
                        ?? BackendResult<IReadOnlyList<ClientInfo>>.Success(Clients.ToList()));

    public Task<BackendResult<ClientActionResult>> ClientAsync(string clientId, bool connect, CancellationToken cancellationToken = default)
    {
        if (CliProblem<ClientActionResult>("clients " + (connect ? "connect " : "disconnect ") + clientId) is { } problem) return Task.FromResult(problem);
        if (ClientFailures.TryGetValue(clientId, out var failure)) return Task.FromResult(BackendResult<ClientActionResult>.Fail(failure));
        var index = Clients.FindIndex(c => c.Id == clientId);
        if (index < 0) return Task.FromResult(BackendResult<ClientActionResult>.Fail(BackendErrorKind.Failed, "unknown_client", "No such app."));
        Clients[index] = Clients[index] with { Registered = connect, Connected = false };
        // As the CLI: a restart is asked for only by an app that needs one to load the change.
        return Task.FromResult(BackendResult<ClientActionResult>.Success(
            new ClientActionResult(Clients[index], ClientMessage, RestartNeeded: connect && Clients[index].NeedsRestart)));
    }

    public Task<BackendResult<ComputerUseResult>> ComputerUseAsync(string clientId, ComputerUseAction action, CancellationToken cancellationToken = default)
    {
        if (CliProblem<ComputerUseResult>("clients computer-use " + clientId + " " + action.ToString().ToLowerInvariant()) is { } problem)
            return Task.FromResult(problem);
        if (ComputerUseFailures.TryGetValue(clientId, out var failure)) return Task.FromResult(BackendResult<ComputerUseResult>.Fail(failure));
        return Task.FromResult(BackendResult<ComputerUseResult>.Success(
            ComputerUseAnswers.TryGetValue(clientId, out var answer) ? answer : new ComputerUseResult(ComputerUseState.Off, false, [], "")));
    }

    // ----- control interface -----

    private BackendResult<T>? ControlProblem<T>(string call, int port)
    {
        Calls.Add(call);
        if (State != ServiceState.Running || port != Port)
            return BackendResult<T>.Fail(BackendErrorKind.Unreachable, "unreachable", "not answering");
        return ControlFailure is { } failure ? BackendResult<T>.Fail(failure) : null;
    }

    public Task<BackendResult<LiveStatus>> LiveStatusAsync(int port, CancellationToken cancellationToken = default) =>
        Task.FromResult(ControlProblem<LiveStatus>("control status", port)
                        ?? BackendResult<LiveStatus>.Success(new LiveStatus("0.3.0", Port, 4242, 1796700000, Paused, false, @"PC\user",
                            Sessions.ToList(), Current, false)));

    public Task<BackendResult<ActivityPage>> ActivityAsync(int port, long after, int limit, CancellationToken cancellationToken = default)
    {
        if (ControlProblem<ActivityPage>("control activity after=" + after, port) is { } problem) return Task.FromResult(problem);
        var events = Events.Where(e => e.Seq > after).Take(limit).ToList();
        return Task.FromResult(BackendResult<ActivityPage>.Success(new ActivityPage(Events.Count == 0 ? 0 : Events.Max(e => e.Seq), events)));
    }

    public Task<BackendResult<bool>> ControlAsync(int port, ControlAction action, CancellationToken cancellationToken = default)
    {
        if (ControlProblem<bool>("control " + action.ToString().ToLowerInvariant(), port) is { } problem) return Task.FromResult(problem);
        var value = true;
        switch (action)
        {
            case ControlAction.Pause: Paused = true; break;
            case ControlAction.Resume: Paused = false; break;
            // {"ok": true, "cancelled": false} when nothing was running.
            case ControlAction.Cancel: value = Current is not null; Current = null; break;
            case ControlAction.Shutdown: State = ServiceState.Stopped; break;
        }
        return Task.FromResult(BackendResult<bool>.Success(value));
    }
}

/// <summary>A clock the tests move by hand.</summary>
public sealed class ManualClock(DateTimeOffset start) : TimeProvider
{
    private DateTimeOffset _now = start;

    public override DateTimeOffset GetUtcNow() => _now;

    public void Advance(TimeSpan by) => _now += by;
}
