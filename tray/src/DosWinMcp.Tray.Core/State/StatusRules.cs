// dos-win-mcp's own: what the tray shows for what the backend said: the one state, the icon, the tooltip and the line
// that explains a problem. Pure functions over a snapshot, so the tests cover every combination.

using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.State;

/// <summary>What the window and the menu treat as the service's state.</summary>
public enum DisplayState
{
    /// <summary>Nothing heard yet (the first check is running).</summary>
    Checking,

    /// <summary>No dos-win-mcp command on this computer and no service answering.</summary>
    NotInstalled,

    /// <summary>The CLI failed (timeout, bad reply) and no service answers: state unknown.</summary>
    Unknown,

    Stopped,
    Starting,
    Running,

    /// <summary>Running, and an agent's tool call is in progress (or just ended).</summary>
    Active,

    /// <summary>Running, and the user paused agents.</summary>
    Paused,
}

/// <summary>The four notification-area icons.</summary>
public enum IconState
{
    Stopped,
    Running,
    Active,
    Paused,
}

/// <summary>Everything the tray knows about the backend at one moment.</summary>
/// <param name="Service">The last <c>service status</c> that worked.</param>
/// <param name="ServiceError">Why the last <c>service status</c> failed (null when it worked).</param>
/// <param name="Live">The last control <c>status</c>, null when the last call failed.</param>
/// <param name="LiveError">Why the last control call failed.</param>
/// <param name="RecentlyActive">A tool call was in progress within the last moments (smooths the icon).</param>
public sealed record TraySnapshot(
    ServiceStatus? Service = null,
    BackendError? ServiceError = null,
    DateTimeOffset? ServiceCheckedAt = null,
    LiveStatus? Live = null,
    BackendError? LiveError = null,
    DateTimeOffset? LiveCheckedAt = null,
    bool RecentlyActive = false)
{
    public static TraySnapshot Initial { get; } = new();

    public DisplayState State => StatusRules.StateOf(this);
}

public static class StatusRules
{
    /// <summary>How long the icon stays "agent active" after a call ends, so quick calls do not make it flicker.</summary>
    public static readonly TimeSpan ActiveHold = TimeSpan.FromSeconds(2);

    public static DisplayState StateOf(TraySnapshot s)
    {
        ArgumentNullException.ThrowIfNull(s);
        if (s.Live is { } live)
        {
            if (live.Paused) return DisplayState.Paused;
            return live.Current is not null || s.RecentlyActive ? DisplayState.Active : DisplayState.Running;
        }
        if (s.Service is { } service)
        {
            return service.State switch
            {
                // Paused from the CLI: the control interface could not be asked, but service status says so.
                ServiceState.Running => service.Paused == true ? DisplayState.Paused : DisplayState.Running,
                ServiceState.Starting => DisplayState.Starting,
                ServiceState.Stopped => DisplayState.Stopped,
                _ => s.LiveError?.Kind == BackendErrorKind.Unreachable ? DisplayState.Stopped : DisplayState.Unknown,
            };
        }
        if (s.ServiceError is { } error)
            return error.Kind == BackendErrorKind.NotInstalled ? DisplayState.NotInstalled : DisplayState.Unknown;
        return DisplayState.Checking;
    }

    public static IconState IconOf(DisplayState state) => state switch
    {
        DisplayState.Running => IconState.Running,
        DisplayState.Active => IconState.Active,
        DisplayState.Paused => IconState.Paused,
        _ => IconState.Stopped,
    };

    /// <summary>The service answers on its control interface, so pause, resume and cancel can work.</summary>
    public static bool IsLive(TraySnapshot s) => s.Live is not null;

    /// <summary>Running in any form: Stop is offered, and Quit asks whether to stop it too.</summary>
    public static bool IsUp(DisplayState state) =>
        state is DisplayState.Running or DisplayState.Active or DisplayState.Paused or DisplayState.Starting;

    /// <summary>Start is offered: the CLI said stopped, or nothing answers and the CLI could not say.</summary>
    public static bool CanStart(DisplayState state) => state is DisplayState.Stopped or DisplayState.Unknown;

    /// <summary>The state in a few words: the Status page's headline.</summary>
    public static string Headline(DisplayState state) => state switch
    {
        DisplayState.Checking => TrayStrings.State_Checking,
        DisplayState.NotInstalled => TrayStrings.State_NotInstalled,
        DisplayState.Unknown => TrayStrings.State_Unknown,
        DisplayState.Stopped => TrayStrings.State_Stopped,
        DisplayState.Starting => TrayStrings.State_Starting,
        DisplayState.Running => TrayStrings.State_Running,
        DisplayState.Active => TrayStrings.State_Active,
        DisplayState.Paused => TrayStrings.State_Paused,
        _ => TrayStrings.State_Unknown,
    };

    /// <summary>One sentence under the headline: what the state means for the user.</summary>
    public static string Explanation(DisplayState state) => state switch
    {
        DisplayState.Checking => TrayStrings.Explain_Checking,
        DisplayState.NotInstalled => TrayStrings.Explain_NotInstalled,
        DisplayState.Unknown => TrayStrings.Explain_Unknown,
        DisplayState.Stopped => TrayStrings.Explain_Stopped,
        DisplayState.Starting => TrayStrings.Explain_Starting,
        DisplayState.Running => TrayStrings.Explain_Running,
        DisplayState.Active => TrayStrings.Explain_Active,
        DisplayState.Paused => TrayStrings.Explain_Paused,
        _ => "",
    };

    /// <summary>The icon's tooltip (at most 127 characters are shown).</summary>
    public static string Tooltip(DisplayState state) => TrayStrings.Tooltip(Headline(state));

    /// <summary>
    /// A problem worth a banner, or null: the CLI's own failure when nothing else answers, or why the live state is missing
    /// while the CLI says the service runs (most often an access key the tray cannot read).
    /// </summary>
    public static string? Problem(TraySnapshot s, int port)
    {
        ArgumentNullException.ThrowIfNull(s);
        // The CLI's own sentence comes first: a service older than 0.3.0, another program on the port, a stale task.
        if (s.Service is { Detail.Length: > 0 } detailed && s.ServiceError is null) return detailed.Detail;
        if (s.Live is not null) return null;
        if (s.Service is { State: ServiceState.Running } && s.LiveError is { } live)
        {
            return live.Kind switch
            {
                BackendErrorKind.TokenUnreadable => TrayStrings.Problem_TokenUnreadable,
                BackendErrorKind.Unauthorized => TrayStrings.Problem_TokenRefused,
                BackendErrorKind.Timeout => TrayStrings.Problem_Slow,
                BackendErrorKind.Unreachable => TrayStrings.Problem_NotAnswering(port),
                BackendErrorKind.Cancelled => null,
                _ => live.Message,
            };
        }
        if (s.ServiceError is { } error && error.Kind is not (BackendErrorKind.NotInstalled or BackendErrorKind.Cancelled))
            return error.Message;
        return null;
    }
}
