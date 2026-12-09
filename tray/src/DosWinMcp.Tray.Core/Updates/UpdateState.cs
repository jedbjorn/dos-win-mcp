// Adapted from rst-c src/RST.Core/Updates/UpdateState.cs, same owner.
// Changes: one product, so one latest and one notified version, and no per-product map, no-release flag or sister-app
// offer; written through UpdateFiles.WriteAtomic.
//
// What the tray remembers between checks, %LOCALAPPDATA%\dos-win-mcp\tray-updates.json, beside tray.json (user data,
// kept across upgrades):
//
//   { "lastCheckedUtc": "2026-12-09T09:14:02+00:00", "latest": "v0.4.1", "notified": "v0.4.1",
//     "lastFailedUtc": "2026-12-10T09:20:11+00:00", "lastFailure": "Offline", "lastFailureStatus": null }
//
//   lastCheckedUtc  the last SUCCESSFUL check; a failed check never moves it
//   lastFailed...   the last FAILED check and why: when it is later than lastCheckedUtc, the most recent check failed,
//                   and a tray started since says "Couldn't check", not "Up to date"
//   latest          the latest full release the last good check found, so the window shows it before the next check
//   notified        the newest version a notification was SHOWN for: each version is announced ONCE, not every day
//
// A missing or damaged file is an empty state (the worst case is one repeated notification).

using System.Text.Json;
using System.Text.Json.Serialization;

namespace DosWinMcp.Tray.Updates;

public sealed class UpdateState
{
    private static readonly JsonSerializerOptions JsonOptions = new() { WriteIndented = true };

    /// <summary>When the last successful check finished. A failed check leaves it alone.</summary>
    public DateTimeOffset? LastCheckedUtc { get; set; }

    /// <summary>The last known latest full release (null: none known, or the repo has none).</summary>
    public ReleaseVersion? Latest { get; set; }

    /// <summary>The newest version a notification was shown for.</summary>
    public ReleaseVersion? Notified { get; set; }

    /// <summary>When the last failed check finished.</summary>
    public DateTimeOffset? LastFailedUtc { get; set; }

    /// <summary>Why the last failed check failed.</summary>
    public NetFailure LastFailure { get; set; } = NetFailure.Unexpected;

    /// <summary>The HTTP status of the last failed check, when it was one.</summary>
    public int? LastFailureStatus { get; set; }

    /// <summary>The most recent check failed: a failure later than the last success (or with no success at all).</summary>
    public bool LastCheckFailed => LastFailedUtc is { } failed && (LastCheckedUtc is not { } ok || failed > ok);

    /// <summary>
    /// Whether to announce <see cref="Latest"/> now: it is newer than the running <paramref name="installed"/>, and no
    /// notification was shown yet for it or a newer one. A tray whose own version is unknown announces nothing.
    /// </summary>
    public bool ShouldAnnounce(ReleaseVersion? installed) =>
        Latest is { } latest && installed is { } current && latest > current && !(Notified is { } shown && shown >= latest);

    /// <summary>Reads <paramref name="path"/>; an empty state when it is missing or damaged (logged). Never throws.</summary>
    public static UpdateState Read(string path, Action<string>? log = null)
    {
        string text;
        try
        {
            if (!File.Exists(path)) return new UpdateState();
            text = File.ReadAllText(path);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            log?.Invoke("update state unreadable, starting empty: " + ex.Message);
            return new UpdateState();
        }

        try
        {
            var dto = JsonSerializer.Deserialize<StateDto>(text);
            if (dto is null) return new UpdateState();
            return new UpdateState
            {
                LastCheckedUtc = dto.LastCheckedUtc,
                Latest = ReleaseVersion.TryParseTag(dto.Latest),
                Notified = ReleaseVersion.TryParseTag(dto.Notified),
                LastFailedUtc = dto.LastFailedUtc,
                LastFailure = Enum.TryParse<NetFailure>(dto.LastFailure, out var failure) && Enum.IsDefined(failure) ? failure : NetFailure.Unexpected,
                LastFailureStatus = dto.LastFailureStatus,
            };
        }
        catch (JsonException ex)
        {
            log?.Invoke("update state damaged, starting empty: " + ex.Message);
            return new UpdateState();
        }
    }

    /// <summary>Writes the state atomically. False (logged) when it could not be written.</summary>
    public bool Write(string path, Action<string>? log = null)
    {
        try
        {
            UpdateFiles.WriteAtomic(path, ToJson());
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            log?.Invoke("update state not saved: " + ex.Message);
            return false;
        }
    }

    public string ToJson() => JsonSerializer.Serialize(new StateDto
    {
        LastCheckedUtc = LastCheckedUtc,
        Latest = Latest?.Tag,
        Notified = Notified?.Tag,
        LastFailedUtc = LastFailedUtc,
        LastFailure = LastFailedUtc is null ? null : LastFailure.ToString(),
        LastFailureStatus = LastFailedUtc is null ? null : LastFailureStatus,
    }, JsonOptions);

    private sealed class StateDto
    {
        [JsonPropertyName("lastCheckedUtc")]
        public DateTimeOffset? LastCheckedUtc { get; set; }

        [JsonPropertyName("latest")]
        public string? Latest { get; set; }

        [JsonPropertyName("notified")]
        public string? Notified { get; set; }

        [JsonPropertyName("lastFailedUtc")]
        public DateTimeOffset? LastFailedUtc { get; set; }

        [JsonPropertyName("lastFailure")]
        public string? LastFailure { get; set; }

        [JsonPropertyName("lastFailureStatus")]
        public int? LastFailureStatus { get; set; }
    }
}
