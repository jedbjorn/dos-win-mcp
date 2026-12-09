// Adapted from rst-c src/RST.Core/Tray/TrayRules.cs (TrayTheme, TrayArguments) and TrayStartupToken.cs; same owner.
// Changes: namespaces; the theme choice and palette enum live here; TrayArguments keeps --startup and the updater's
// --apply and --wait-pid;
// the elevation rule refuses SYSTEM always and an elevated token for every start (RST refused only --startup), so the
// tray never runs the CLI with administrator rights by accident (the 0.2.0 elevated-task bug).

using DosWinMcp.Tray.Theming;

namespace DosWinMcp.Tray.Settings;

/// <summary>The user's theme choice in Settings.</summary>
public enum TrayThemeChoice
{
    System,
    Light,
    Dark,
}

/// <summary>Which palette the tray's window uses.</summary>
public static class TrayTheme
{
    /// <summary>
    /// <paramref name="choice"/> Light or Dark is used as set; System follows the Windows app theme
    /// (<c>AppsUseLightTheme</c> = 0 is dark; missing or unreadable is light, as Windows treats it). High
    /// contrast is always light: the palette is not a high-contrast theme.
    /// </summary>
    public static UiTheme Resolve(TrayThemeChoice choice, bool? appsUseLightTheme, bool highContrast)
    {
        if (highContrast) return UiTheme.Light;
        return choice switch
        {
            TrayThemeChoice.Light => UiTheme.Light,
            TrayThemeChoice.Dark => UiTheme.Dark,
            _ => appsUseLightTheme == false ? UiTheme.Dark : UiTheme.Light,
        };
    }
}

/// <summary>The tray's command line.</summary>
/// <param name="StartHidden"><c>--startup</c> (the Run value at sign-in): start in the notification area, no window.</param>
/// <param name="Unknown">Arguments the tray does not know (logged and ignored).</param>
/// <param name="ApplySetup">
/// <c>--apply &lt;setup&gt;</c>: this process is the updater copy, which runs that verified dos-win-mcp-setup.exe and
/// exits. Only honoured when the process runs as <see cref="TrayPaths.UpdaterExeName"/> from the updater folder.
/// </param>
/// <param name="WaitPid"><c>--wait-pid &lt;pid&gt;</c>: the tray the updater waits for before it runs setup.</param>
public sealed record TrayArguments(bool StartHidden, IReadOnlyList<string> Unknown, string? ApplySetup = null, int? WaitPid = null)
{
    public const string StartupArgument = "--startup";

    /// <summary>This process is the updater copy.</summary>
    public bool IsApply => ApplySetup is not null;

    public static TrayArguments Parse(IReadOnlyList<string> args)
    {
        ArgumentNullException.ThrowIfNull(args);
        var startHidden = false;
        string? apply = null;
        int? waitPid = null;
        var unknown = new List<string>();
        for (var i = 0; i < args.Count; i++)
        {
            var arg = args[i];
            if (string.Equals(arg, StartupArgument, StringComparison.OrdinalIgnoreCase)) startHidden = true;
            else if (string.Equals(arg, TrayPaths.ApplyArgument, StringComparison.OrdinalIgnoreCase) && i + 1 < args.Count
                     && !string.IsNullOrWhiteSpace(args[i + 1]))
                apply = args[++i];
            else if (string.Equals(arg, TrayPaths.WaitPidArgument, StringComparison.OrdinalIgnoreCase) && i + 1 < args.Count
                     && int.TryParse(args[i + 1], System.Globalization.NumberStyles.None, System.Globalization.CultureInfo.InvariantCulture, out var pid)
                     && pid > 0)
            {
                waitPid = pid;
                i++;
            }
            else if (!string.IsNullOrWhiteSpace(arg)) unknown.Add(arg);
        }
        return new TrayArguments(startHidden, unknown, apply, waitPid);
    }
}

/// <summary>Whether this process may run as the tray at all.</summary>
public enum StartRefusal
{
    None,

    /// <summary>Running as SYSTEM (a third-party installer or a service started it): exit quietly.</summary>
    System,

    /// <summary>Elevated through UAC: exit; an explicit start explains why, a hidden start stays quiet.</summary>
    Elevated,
}

public static class TrayStartupToken
{
    /// <summary>TokenElevationTypeFull: elevated through UAC.</summary>
    public const int ElevationTypeFull = 2;

    /// <summary>
    /// TokenElevationTypeFull (2) means elevated through UAC. Default (1) has no split token: even an administrator
    /// with UAC off must be allowed, since sign-in gives that account the same token.
    /// </summary>
    public static StartRefusal Check(int elevationType, bool isSystem) =>
        isSystem ? StartRefusal.System : elevationType == ElevationTypeFull ? StartRefusal.Elevated : StartRefusal.None;
}
