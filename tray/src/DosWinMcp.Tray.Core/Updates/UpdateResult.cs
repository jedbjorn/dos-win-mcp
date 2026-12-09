// Adapted from rst-c src/RST.Core/Updates/InstallCoordinator.cs (SelfUpdateResult, MsiExit and ReadSelfUpdateResult),
// same owner.
// Changes: the result is what dos-win-mcp-setup.exe's exit code means (SetupExit: 0, 9, 7, other) rather than
// msiexec's; it carries its outcome by name for a person reading the file; the reading rules (damaged, more than a day
// old, more than five minutes in the future: ignored) are a pure function, Accept.
//
// The updater's result, updates\result.json, written by the updater copy and read ONCE by the next tray, which deletes
// it and shows it on the Settings page's Updates panel:
//
//   { "version": "0.4.1", "outcome": "Installed", "exitCode": 0,
//     "log": "C:\\Users\\me\\AppData\\Local\\dos-win-mcp\\updates\\logs\\setup-0.4.1-20261209-091402.log",
//     "problem": null, "atUtc": "2026-12-09T09:14:40+00:00" }
//
//   outcome   Installed (setup exit 0), Partial (9: installed, a service or agent step failed; see the log),
//             FilesInUse (7: dos-win-mcp's files were in use, by an agent or by OpenCode; nothing changed), Failed
//             (any other exit code), Refused (the updater would not run the setup: see problem), UpdaterFailed (the
//             updater itself failed), TimedOut (setup ran longer than SelfUpdateApply.SetupTimeout)
//   exitCode  setup's exit code; null when setup did not run or did not finish
//   log       setup's log (/LOG), when setup ran
//   problem   for Refused: the InstallProblem name (HashMismatch, Unsigned, BadSignature, WrongSigner, ...)

using System.Text.Json;
using System.Text.Json.Serialization;

namespace DosWinMcp.Tray.Updates;

/// <summary>How an update the updater ran ended.</summary>
public enum UpdateOutcome
{
    /// <summary>Setup exited 0.</summary>
    Installed,

    /// <summary>Setup exited 9: installed, but a service or agent step failed. Its log says which.</summary>
    Partial,

    /// <summary>
    /// Setup exited 7: files in the install folder were in use, so nothing changed. Usually an agent (or OpenCode, which
    /// setup could not make let go) still had dos-win-mcp's Python open. Setup's log names what held them.
    /// </summary>
    FilesInUse,

    /// <summary>Setup exited with another code.</summary>
    Failed,

    /// <summary>The updater did not run the setup: it changed since it was verified, or its signature was refused.</summary>
    Refused,

    /// <summary>The updater failed before or around setup.</summary>
    UpdaterFailed,

    /// <summary>Setup did not finish in time; the updater stopped waiting.</summary>
    TimedOut,
}

/// <summary>dos-win-mcp-setup.exe's exit codes (docs/install.md) and the silent command line the updater runs.</summary>
public static class SetupExit
{
    public const int Ok = 0;

    /// <summary>Inno Setup's "PrepareToInstall failed": dos-win-mcp's setup stops here when its files are in use.</summary>
    public const int FilesInUse = 7;

    /// <summary>dos-win-mcp's own: installed, but a service or agent step failed.</summary>
    public const int Partial = 9;

    public static UpdateOutcome OutcomeOf(int code) => code switch
    {
        Ok => UpdateOutcome.Installed,
        Partial => UpdateOutcome.Partial,
        FilesInUse => UpdateOutcome.FilesInUse,
        _ => UpdateOutcome.Failed,
    };

    /// <summary>
    /// The setup's arguments: silent, no message boxes, no restart, logged to <paramref name="logPath"/>. Setup keeps
    /// the install's mode, options and port. Built as one string because Inno Setup reads <c>/LOG="&lt;path&gt;"</c>
    /// with the quotes after the equals sign; a Windows path holds no quote.
    /// </summary>
    public static string Arguments(string logPath)
    {
        if (string.IsNullOrWhiteSpace(logPath) || logPath.Contains('"', StringComparison.Ordinal))
            throw new ArgumentException("Not a log path: " + logPath, nameof(logPath));
        return "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=\"" + logPath + "\"";
    }
}

/// <summary>What the updater did, for the next tray to show once (updates\result.json).</summary>
public sealed record UpdateResult(
    [property: JsonPropertyName("version")] string Version,
    [property: JsonPropertyName("outcome")] UpdateOutcome Outcome,
    [property: JsonPropertyName("exitCode")] int? ExitCode,
    [property: JsonPropertyName("log")] string? Log,
    [property: JsonPropertyName("problem")] InstallProblem? Problem,
    [property: JsonPropertyName("atUtc")] DateTimeOffset AtUtc)
{
    /// <summary>A result older than this is not shown: it is from an update long gone.</summary>
    public static readonly TimeSpan MaxAge = TimeSpan.FromDays(1);

    /// <summary>A result further in the future than this is not shown: the clock moved, or the file was made.</summary>
    public static readonly TimeSpan MaxFuture = TimeSpan.FromMinutes(5);

    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true, Converters = { new JsonStringEnumConverter() } };

    /// <summary>The setup ran and dos-win-mcp is the new version now (with or without a failed step).</summary>
    public bool IsInstalled => Outcome is UpdateOutcome.Installed or UpdateOutcome.Partial;

    public string ToJson() => JsonSerializer.Serialize(this, Json);

    /// <summary>The result in <paramref name="text"/>, or null when it is not one.</summary>
    public static UpdateResult? TryParse(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        try
        {
            return JsonSerializer.Deserialize<UpdateResult>(text, Json);
        }
        catch (Exception ex) when (ex is JsonException or NotSupportedException or ArgumentException)
        {
            return null;
        }
    }

    /// <summary>
    /// The result to show, read from the file's <paramref name="text"/> at <paramref name="now"/>: null (logged) when it
    /// is damaged, names no release version, is more than <see cref="MaxAge"/> old, or more than <see cref="MaxFuture"/>
    /// in the future.
    /// </summary>
    public static UpdateResult? Accept(string? text, DateTimeOffset now, Action<string>? log = null)
    {
        var result = TryParse(text);
        if (result is null || ReleaseVersion.TryParseTag("v" + result.Version) is null || !Enum.IsDefined(result.Outcome))
        {
            log?.Invoke("update: the updater's result is damaged; ignored");
            return null;
        }
        var age = now - result.AtUtc;
        if (age > MaxAge || age < -MaxFuture)
        {
            log?.Invoke($"update: the updater's result from {result.AtUtc:u} is {(age > MaxAge ? "too old" : "in the future")}; ignored");
            return null;
        }
        return result;
    }
}
