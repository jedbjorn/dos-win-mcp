// dos-win-mcp's own: the one seam between the tray and the backend. The real implementation (DosWinMcpBackend) runs
// the Python CLI for the lifecycle and the agent apps, and calls the control interface for live state; the tests use
// a fake. Every method returns a result rather than throwing (except for cancellation by the caller).

namespace DosWinMcp.Tray.Backend;

public enum ServiceVerb
{
    Start,
    Stop,
    Restart,
}

public enum ComputerUseAction
{
    Status,
    Off,
    On,
}

public enum ControlAction
{
    Pause,
    Resume,
    Cancel,
    Shutdown,
}

public interface IBackend
{
    /// <summary><c>dos-win-mcp service status --json</c>.</summary>
    Task<BackendResult<ServiceStatus>> ServiceStatusAsync(CancellationToken cancellationToken = default);

    /// <summary><c>dos-win-mcp service start|stop|restart --json</c>.</summary>
    Task<BackendResult<ServiceActionResult>> ServiceAsync(ServiceVerb verb, CancellationToken cancellationToken = default);

    /// <summary><c>dos-win-mcp service autostart on|off --json</c>.</summary>
    Task<BackendResult<ServiceActionResult>> SetAutostartAsync(bool on, CancellationToken cancellationToken = default);

    /// <summary><c>dos-win-mcp clients list --json</c>.</summary>
    Task<BackendResult<IReadOnlyList<ClientInfo>>> ListClientsAsync(CancellationToken cancellationToken = default);

    /// <summary><c>dos-win-mcp clients connect|disconnect &lt;id&gt; --json</c>.</summary>
    Task<BackendResult<ClientActionResult>> ClientAsync(string clientId, bool connect, CancellationToken cancellationToken = default);

    /// <summary><c>dos-win-mcp clients computer-use &lt;id&gt; off|on|status --json</c>.</summary>
    Task<BackendResult<ComputerUseResult>> ComputerUseAsync(string clientId, ComputerUseAction action, CancellationToken cancellationToken = default);

    /// <summary><c>GET /control/v1/status</c> on <paramref name="port"/>.</summary>
    Task<BackendResult<LiveStatus>> LiveStatusAsync(int port, CancellationToken cancellationToken = default);

    /// <summary><c>GET /control/v1/activity?after=&amp;limit=</c>.</summary>
    Task<BackendResult<ActivityPage>> ActivityAsync(int port, long after, int limit, CancellationToken cancellationToken = default);

    /// <summary><c>POST /control/v1/pause|resume|cancel|shutdown</c>.</summary>
    Task<BackendResult<bool>> ControlAsync(int port, ControlAction action, CancellationToken cancellationToken = default);
}
