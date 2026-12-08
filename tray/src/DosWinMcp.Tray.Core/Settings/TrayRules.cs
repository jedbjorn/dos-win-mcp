// Adapted from rst-c src/RST.Core/Tray/TrayRules.cs (TrayTheme, TrayArguments) and TrayStartupToken.cs; same owner.
// Changes: namespaces; the theme choice and palette enum live here; TrayArguments keeps only --startup (no updater);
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

/// <summary>The command line: <c>--startup</c> starts hidden in the notification area (the Run value).</summary>
public sealed record TrayArguments(bool StartHidden, IReadOnlyList<string> Unknown)
{
    public const string StartupArgument = "--startup";

    public static TrayArguments Parse(IReadOnlyList<string> args)
    {
        ArgumentNullException.ThrowIfNull(args);
        var startHidden = false;
        var unknown = new List<string>();
        foreach (var arg in args)
        {
            if (string.Equals(arg, StartupArgument, StringComparison.OrdinalIgnoreCase)) startHidden = true;
            else if (!string.IsNullOrWhiteSpace(arg)) unknown.Add(arg);
        }
        return new TrayArguments(startHidden, unknown);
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
