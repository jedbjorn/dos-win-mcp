// dos-win-mcp's own: the real backend: the CLI for the lifecycle and the agent apps, the control interface for live
// state (contract decision 5: one code path, the Python CLI, owns the service's lifecycle).

using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.Backend;

public sealed class DosWinMcpBackend : IBackend, IDisposable
{
    private readonly CliBackend _cli;
    private readonly ControlClient _control;

    public DosWinMcpBackend(CliBackend cli, ControlClient control)
    {
        _cli = cli ?? throw new ArgumentNullException(nameof(cli));
        _control = control ?? throw new ArgumentNullException(nameof(control));
    }

    public Task<BackendResult<ServiceStatus>> ServiceStatusAsync(CancellationToken cancellationToken = default) =>
        _cli.RunAsync(_cli.Arguments("service", "status"), CliBackend.StatusTimeout, BackendJson.ServiceStatus, cancellationToken);

    public async Task<BackendResult<ServiceActionResult>> ServiceAsync(ServiceVerb verb, CancellationToken cancellationToken = default)
    {
        var result = await _cli.RunAsync(_cli.Arguments("service", verb.ToString().ToLowerInvariant()),
            verb == ServiceVerb.Stop ? CliBackend.ActionTimeout : CliBackend.StartTimeout, BackendJson.ServiceAction, cancellationToken)
            .ConfigureAwait(false);
        // A start or restart writes a new control token; a stop removes it.
        _control.ForgetTokens();
        return result;
    }

    public Task<BackendResult<ServiceActionResult>> SetAutostartAsync(bool on, CancellationToken cancellationToken = default) =>
        _cli.RunAsync(_cli.Arguments("service", "autostart", on ? "on" : "off"), CliBackend.ActionTimeout, BackendJson.ServiceAction,
            cancellationToken);

    public Task<BackendResult<IReadOnlyList<ClientInfo>>> ListClientsAsync(CancellationToken cancellationToken = default) =>
        _cli.RunAsync(_cli.Arguments("clients", "list"), CliBackend.ActionTimeout, BackendJson.ClientList, cancellationToken);

    public Task<BackendResult<ClientActionResult>> ClientAsync(string clientId, bool connect, CancellationToken cancellationToken = default)
    {
        if (!CliBackend.IsSafeId(clientId)) return Task.FromResult(BadId<ClientActionResult>(clientId));
        return _cli.RunAsync(_cli.Arguments("clients", connect ? "connect" : "disconnect", clientId), CliBackend.ActionTimeout,
            BackendJson.ClientAction, cancellationToken);
    }

    public Task<BackendResult<ComputerUseResult>> ComputerUseAsync(string clientId, ComputerUseAction action, CancellationToken cancellationToken = default)
    {
        if (!CliBackend.IsSafeId(clientId)) return Task.FromResult(BadId<ComputerUseResult>(clientId));
        return _cli.RunAsync(_cli.Arguments("clients", "computer-use", clientId, action.ToString().ToLowerInvariant()),
            CliBackend.ActionTimeout, BackendJson.ComputerUseResult, cancellationToken);
    }

    public Task<BackendResult<LiveStatus>> LiveStatusAsync(int port, CancellationToken cancellationToken = default) =>
        _control.StatusAsync(port, cancellationToken);

    public Task<BackendResult<ActivityPage>> ActivityAsync(int port, long after, int limit, CancellationToken cancellationToken = default) =>
        _control.ActivityAsync(port, after, limit, cancellationToken);

    public Task<BackendResult<bool>> ControlAsync(int port, ControlAction action, CancellationToken cancellationToken = default) =>
        _control.PostAsync(port, action, cancellationToken);

    private static BackendResult<T> BadId<T>(string id) =>
        BackendResult<T>.Fail(BackendErrorKind.BadReply, "bad_client_id", TrayStrings.Error_BadReply, "client id refused: " + id);

    public void Dispose() => _control.Dispose();
}
