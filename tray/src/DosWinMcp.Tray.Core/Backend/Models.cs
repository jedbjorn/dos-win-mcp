// dos-win-mcp's own: the backend's JSON shapes as the tray reads them (the --json output of `dos-win-mcp service`
// and `dos-win-mcp clients`, see docs/usage.md, and the control interface, see docs/control.md). Every field is optional on the wire: a missing or mistyped field gets
// the default below, so a backend a little older or newer than the tray never crashes it.

namespace DosWinMcp.Tray.Backend;

/// <summary>The service's lifecycle state as <c>service status</c> reports it.</summary>
public enum ServiceState
{
    Unknown,
    Stopped,
    Starting,
    Running,
}

/// <summary><c>dos-win-mcp service status --json</c>.</summary>
public sealed record ServiceStatus(
    ServiceState State,
    int Port,
    int? Pid = null,
    string Version = "",
    bool? Autostart = null,
    bool? Elevated = null,
    string Task = "",
    string Log = "",
    string InstallMode = "",
    bool? Paused = null,
    string Detail = "");

/// <summary>One MCP session the service holds (<c>status.sessions[]</c>).</summary>
public sealed record SessionInfo(string Client, string ClientVersion, double ConnectedAt, double LastCallAt, double LastSeen = 0);

/// <summary>The tool call in progress (<c>status.current</c>).</summary>
public sealed record CurrentCall(long Seq, string Tool, string Client, double StartedAt);

/// <summary><c>GET /control/v1/status</c>.</summary>
public sealed record LiveStatus(
    string Version,
    int Port,
    int? Pid,
    double StartedAt,
    bool Paused,
    bool Elevated,
    string User,
    IReadOnlyList<SessionInfo> Sessions,
    CurrentCall? Current,
    bool Recording);

/// <summary>One recent tool call (<c>activity.events[]</c>).</summary>
public sealed record ActivityEvent(long Seq, double Time, string Client, string Tool, string Summary, long? DurationMs, bool Ok);

/// <summary><c>GET /control/v1/activity</c>.</summary>
public sealed record ActivityPage(long Latest, IReadOnlyList<ActivityEvent> Events);

/// <summary>Built-in computer use of a client: <c>on</c>, <c>off</c> or <c>unknown</c>.</summary>
public enum ComputerUseState
{
    Unknown,
    On,
    Off,
}

/// <summary>One agent app (contract "Client").</summary>
public sealed record ClientInfo(
    string Id,
    string Name,
    bool Installed,
    bool Registered,
    bool Connected,
    string RestartHint,
    ComputerUseState ComputerUse,
    string ManualSnippet,
    string Detail,
    // Both were added to the row after 0.3.0; an older backend that sends neither reads as before.
    /// <summary>False for an app that loads the registration while it runs (OpenCode): nothing to restart.</summary>
    bool NeedsRestart = true,
    /// <summary>False when Connect cannot work, such as a version too old; <see cref="Detail"/> says why.</summary>
    bool CanConnect = true);

/// <summary><c>clients connect</c> / <c>clients disconnect</c>.</summary>
public sealed record ClientActionResult(ClientInfo? Client, string Message, bool RestartNeeded);

/// <summary><c>clients computer-use &lt;id&gt; off|on|status</c>.</summary>
public sealed record ComputerUseResult(ComputerUseState State, bool NeedsAdmin, IReadOnlyList<string> ManualSteps, string Message);

/// <summary>A lifecycle command's reply (<c>service start|stop|restart|autostart</c>): the status fields it carries, if any.</summary>
public sealed record ServiceActionResult(ServiceStatus? Status, string Message, bool? Autostart);
