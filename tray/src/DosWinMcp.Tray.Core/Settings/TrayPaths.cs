// Adapted from rst-c src/RST.Core/Tray/TrayPaths.cs (MutexName, ShowEventName and the SID check); same owner.
// Changes: dos-win-mcp's state folder (%LOCALAPPDATA%\dos-win-mcp, contract "Names and locations") replaces RST's
// folders; no updater, cache or preset paths.

namespace DosWinMcp.Tray.Settings;

public static class TrayPaths
{
    /// <summary>The Run value (contract): <c>HKCU\Software\Microsoft\Windows\CurrentVersion\Run</c>, value <c>dos-win-mcp</c>.</summary>
    public const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";

    public const string RunValueName = "dos-win-mcp";

    /// <summary>The hidden window's title, so the installer or a support person can find the tray.</summary>
    public const string WindowName = "dos-win-mcp tray";

    /// <summary><c>%LOCALAPPDATA%\dos-win-mcp</c>: logs, token, settings, the install record.</summary>
    public static string StateDir => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "dos-win-mcp");

    /// <summary>The tray's own settings (theme, first run).</summary>
    public static string SettingsFile => Path.Combine(StateDir, "tray.json");

    /// <summary>The install record the installer writes (<c>{"mode": "quiet"|"user", "version": "..."}</c>).</summary>
    public static string InstallRecordFile => Path.Combine(StateDir, "install.json");

    /// <summary>The tray's log: <c>tray.log</c>, rolled to <c>tray.log.1</c> at 1 MB.</summary>
    public static string LogFile => Path.Combine(StateDir, "tray.log");

    /// <summary>The single-instance mutex: <c>Local\dos-win-mcp.Tray.&lt;UserSid&gt;</c>.</summary>
    public static string MutexName(string userSid) => @"Local\dos-win-mcp.Tray." + RequireSid(userSid);

    /// <summary>The event a second launch sets so the running tray shows its window.</summary>
    public static string ShowEventName(string userSid) => @"Local\dos-win-mcp.Tray.Show." + RequireSid(userSid);

    /// <summary>The Run value's data: the exe, quoted, then <c>--startup</c>.</summary>
    public static string RunValueData(string exePath) => "\"" + exePath + "\" " + TrayArguments.StartupArgument;

    /// <summary>Whether a Run value's data starts this exe (quoted or not; case-insensitive, as Windows paths are).</summary>
    public static bool RunValueStarts(string? data, string exePath)
    {
        if (string.IsNullOrWhiteSpace(data)) return false;
        var text = data.Trim();
        string target;
        if (text.StartsWith('"'))
        {
            var end = text.IndexOf('"', 1);
            target = end > 0 ? text[1..end] : text[1..];
        }
        else
        {
            var exe = text.IndexOf(".exe", StringComparison.OrdinalIgnoreCase);
            target = exe > 0 ? text[..(exe + 4)] : text;
        }
        return string.Equals(target, exePath, StringComparison.OrdinalIgnoreCase);
    }

    private static string RequireSid(string userSid)
    {
        if (string.IsNullOrWhiteSpace(userSid)) throw new ArgumentException("A user SID is required.", nameof(userSid));
        // A SID is S-1-5-21-…: letters, digits and dashes. Anything else (a backslash would open another namespace) is refused.
        foreach (var c in userSid)
            if (!(char.IsAsciiLetterOrDigit(c) || c == '-'))
                throw new ArgumentException("Not a SID: " + userSid, nameof(userSid));
        return userSid;
    }
}
