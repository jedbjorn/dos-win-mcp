// dos-win-mcp's own: what a backend call gives the tray: a value, or a problem with a sentence the window can show.

namespace DosWinMcp.Tray.Backend;

/// <summary>Why a backend call gave no value.</summary>
public enum BackendErrorKind
{
    /// <summary>No dos-win-mcp command was found on this computer.</summary>
    NotInstalled,

    /// <summary>The call took longer than its limit (and was stopped).</summary>
    Timeout,

    /// <summary>The reply was not the JSON the contract describes (an older or broken backend).</summary>
    BadReply,

    /// <summary>The backend answered <c>{"ok": false, ...}</c> or exited with an error.</summary>
    Failed,

    /// <summary>The control interface did not answer: the service is not running on that port.</summary>
    Unreachable,

    /// <summary>The control token file is missing or cannot be read.</summary>
    TokenUnreadable,

    /// <summary>The control interface refused the token (401) or the request (403).</summary>
    Unauthorized,

    /// <summary>The caller cancelled (the tray is quitting).</summary>
    Cancelled,
}

/// <param name="Kind">The kind of problem.</param>
/// <param name="Code">The backend's error code when it gave one (<c>"error"</c>), else the kind in snake case.</param>
/// <param name="Message">One plain sentence for the window.</param>
/// <param name="Detail">Technical detail for the log (stderr, exception text); never shown as the main text.</param>
/// <param name="Reply">
/// The backend's whole <c>{"ok": false, ...}</c> object when it gave one: a failed <c>clients connect</c> still carries the
/// app's row (with the settings to paste), a failed <c>computer-use</c> its <c>manual_steps</c>.
/// </param>
public sealed record BackendError(BackendErrorKind Kind, string Code, string Message, string Detail = "", System.Text.Json.JsonElement? Reply = null);

public sealed record BackendResult<T>
{
    private BackendResult(T? value, BackendError? error)
    {
        Value = value;
        Error = error;
    }

    public T? Value { get; }

    public BackendError? Error { get; }

    public bool Ok => Error is null;

    public static BackendResult<T> Success(T value) => new(value, null);

    public static BackendResult<T> Fail(BackendError error) => new(default, error ?? throw new ArgumentNullException(nameof(error)));

    public static BackendResult<T> Fail(BackendErrorKind kind, string code, string message, string detail = "") =>
        Fail(new BackendError(kind, code, message, detail));

    /// <summary>The same problem as another result of another type.</summary>
    public BackendResult<TOther> As<TOther>() =>
        Error is null ? throw new InvalidOperationException("A successful result has no problem to pass on.") : BackendResult<TOther>.Fail(Error);
}
