// dos-win-mcp's own: when the tray asks the backend what (contract: the control interface about once a second while
// the window is open and every few seconds otherwise). The control interface is a local HTTP call and cheap; the CLI
// starts Python, so it runs only when the live state cannot answer the question: at start, after the user changed
// something, while the service does not answer (to see it come up), and now and then to refresh what only the CLI
// knows (autostart, version, log path).

namespace DosWinMcp.Tray.State;

/// <param name="WindowVisible">The window is open and not minimised.</param>
/// <param name="Now">The current time.</param>
/// <param name="LastServiceCheck">When <c>service status</c> last ran (null: never).</param>
/// <param name="ServiceCheckFailed">The last <c>service status</c> failed (no CLI, timeout, bad reply).</param>
/// <param name="LiveAnswering">The last control status call worked.</param>
/// <param name="ServiceCheckRequested">Something asked for a fresh <c>service status</c> (a user action, the live state lost).</param>
/// <param name="WantActivity">The window shows recent calls.</param>
public sealed record PollInputs(
    bool WindowVisible,
    DateTimeOffset Now,
    DateTimeOffset? LastServiceCheck,
    bool ServiceCheckFailed,
    bool LiveAnswering,
    bool ServiceCheckRequested,
    bool WantActivity);

/// <summary>What one tick does.</summary>
public sealed record PollPlan(bool CheckService, bool CheckLive, bool FetchActivity);

public static class PollPlanner
{
    public static readonly TimeSpan VisibleTick = TimeSpan.FromSeconds(1);
    public static readonly TimeSpan HiddenTick = TimeSpan.FromSeconds(5);

    /// <summary>The time between ticks.</summary>
    public static TimeSpan TickInterval(bool windowVisible) => windowVisible ? VisibleTick : HiddenTick;

    /// <summary>How old a <c>service status</c> may get before the next tick runs it again.</summary>
    public static TimeSpan ServiceCheckEvery(bool windowVisible, bool liveAnswering, bool lastFailed) => (windowVisible, liveAnswering, lastFailed) switch
    {
        // The CLI itself is missing or broken: try now and then (it may be installed or repaired meanwhile).
        (true, _, true) => TimeSpan.FromSeconds(30),
        (false, _, true) => TimeSpan.FromMinutes(2),
        // The service answers: the live state says everything that changes quickly.
        (true, true, false) => TimeSpan.FromSeconds(60),
        (false, true, false) => TimeSpan.FromMinutes(5),
        // Nothing answers: watch for the service coming up (sign-in autostart, another app's attach).
        (true, false, false) => TimeSpan.FromSeconds(5),
        (false, false, false) => TimeSpan.FromSeconds(30),
    };

    public static PollPlan Plan(PollInputs input)
    {
        ArgumentNullException.ThrowIfNull(input);
        var checkService = input.ServiceCheckRequested
            || input.LastServiceCheck is null
            || input.Now - input.LastServiceCheck.Value >= ServiceCheckEvery(input.WindowVisible, input.LiveAnswering, input.ServiceCheckFailed);
        return new PollPlan(
            CheckService: checkService,
            CheckLive: true,
            // Only while the window shows the calls; the model skips it when this tick's live call failed.
            FetchActivity: input.WindowVisible && input.WantActivity);
    }
}
