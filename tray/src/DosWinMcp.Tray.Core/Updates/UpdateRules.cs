// dos-win-mcp's own: the rules the Updates panel and the Update button follow. RST decided the same questions per
// product in ProductDetection (how it was installed) and ProductStatus (what the page says); dos-win-mcp has one product
// and one way to update it.
//
//   - Update is offered only to a tray that setup installed in user mode: install.json says mode "user", and this tray's
//     own exe is in that install's tray folder. A development build, a pip install or a tray copied elsewhere gets a link
//     to the release page instead, because the setup would not update the copy that is running.
//   - "Up to date" needs the most recent check to have succeeded, recently: a failed check, or a last success more than
//     a day ago, never says so. A newer version an earlier check found is still shown as available.
//   - The agents to quit before an update: those connected now, except OpenCode (setup takes it out of OpenCode's
//     settings itself) and direct HTTP callers (they hold no dos-win-mcp process open).

using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Updates;

/// <summary>How this tray can be updated.</summary>
public enum UpdateMethod
{
    /// <summary>Not by itself: the window links to the release page.</summary>
    ReleasePage,

    /// <summary>Download the release's setup and run it (a setup install in user mode).</summary>
    Setup,
}

/// <summary>What the Updates panel says about the version.</summary>
public enum UpdateStatus
{
    /// <summary>This tray's version is not a release version (a development build): nothing is compared.</summary>
    DevBuild,

    /// <summary>No check has succeeded yet (and the last one did not fail).</summary>
    NotChecked,

    /// <summary>A newer version is known.</summary>
    Available,

    /// <summary>The most recent check, made in the last day, found nothing newer.</summary>
    UpToDate,

    /// <summary>The most recent check failed, and no newer version is known.</summary>
    CouldNotCheck,

    /// <summary>The last successful check is more than a day old, and found nothing newer then.</summary>
    NotCheckedRecently,
}

public static class UpdateRules
{
    /// <summary>"Up to date" is said only for a successful check younger than this (a daily check, with slack).</summary>
    public static readonly TimeSpan FreshFor = TimeSpan.FromHours(25);

    /// <summary>
    /// <see cref="UpdateMethod.Setup"/> when <paramref name="record"/> is a user-mode install and
    /// <paramref name="trayExePath"/> is its <c>tray\dos-win-mcp-tray.exe</c> folder's; otherwise the release page.
    /// Paths compare as Windows does: case-insensitively, either slash.
    /// </summary>
    public static UpdateMethod MethodFor(InstallRecord? record, string? trayExePath)
    {
        if (record is null || !string.Equals(record.Mode, "user", StringComparison.OrdinalIgnoreCase)) return UpdateMethod.ReleasePage;
        if (string.IsNullOrWhiteSpace(record.App) || string.IsNullOrWhiteSpace(trayExePath)) return UpdateMethod.ReleasePage;
        var tray = Normalize(record.App) + @"\tray\";
        var exe = Normalize(trayExePath);
        if (exe.Contains(@"\..\", StringComparison.Ordinal) || exe.Contains(@"\.\", StringComparison.Ordinal)) return UpdateMethod.ReleasePage;
        return exe.StartsWith(tray, StringComparison.OrdinalIgnoreCase)
               && exe.IndexOf('\\', tray.Length) < 0
               && exe.Length > tray.Length
            ? UpdateMethod.Setup
            : UpdateMethod.ReleasePage;
    }

    /// <summary>What the panel says about the version, at <paramref name="now"/>.</summary>
    public static UpdateStatus StatusOf(ReleaseVersion? installed, ReleaseVersion? latest, DateTimeOffset? lastCheckedUtc,
                                        bool lastCheckFailed, DateTimeOffset now)
    {
        if (installed is not { } current) return UpdateStatus.DevBuild;
        if (latest is { } newest && newest > current) return UpdateStatus.Available;
        if (lastCheckFailed) return UpdateStatus.CouldNotCheck;
        // A successful check with no latest found the repository has no full release: nothing is newer.
        if (lastCheckedUtc is not { } at) return UpdateStatus.NotChecked;
        var age = now - at;
        return age > FreshFor || age < -UpdateResult.MaxFuture ? UpdateStatus.NotCheckedRecently : UpdateStatus.UpToDate;
    }

    /// <summary>
    /// The agent apps to quit before an update (their display names, once each): every connected app except OpenCode
    /// and direct HTTP callers. Empty when <paramref name="sessions"/> is null (the service is not running).
    /// </summary>
    public static IReadOnlyList<string> AgentsToQuit(IReadOnlyList<SessionInfo>? sessions)
    {
        if (sessions is null) return [];
        return AgentRules.ConnectedApps(sessions)
            .Select(a => a.Name)
            .Where(n => n != "OpenCode" && n != TrayStrings.Client_Direct)
            .ToList();
    }

    private static string Normalize(string path) => path.Trim().Replace('/', '\\').TrimEnd('\\');
}
