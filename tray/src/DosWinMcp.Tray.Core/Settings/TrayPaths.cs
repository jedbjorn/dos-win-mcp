// Adapted from rst-c src/RST.Core/Tray/TrayPaths.cs (MutexName, ShowEventName, the SID check, and the updater's names
// and arguments); same owner.
// Changes: dos-win-mcp's state folder (%LOCALAPPDATA%\dos-win-mcp, contract "Names and locations") replaces RST's
// folders; everything an update keeps is under one folder, updates\ (UpdatePaths), which uninstall removes; no preset
// paths.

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

    /// <summary>What the update checks remember: the last successful check, the latest version, the one announced.</summary>
    public static string UpdateStateFile => Path.Combine(StateDir, "tray-updates.json");

    /// <summary>
    /// The same, while DOS_WIN_MCP_UPDATE_BASE is set (honoured or not): what a test server announced never stands for
    /// GitHub's releases once the variable is gone.
    /// </summary>
    public static string UpdateTestStateFile => Path.Combine(StateDir, "tray-updates-test.json");

    /// <summary>The update state file for a tray that sees <paramref name="testBase"/> in DOS_WIN_MCP_UPDATE_BASE.</summary>
    public static string UpdateStateFileFor(string? testBase) =>
        string.IsNullOrWhiteSpace(testBase) ? UpdateStateFile : UpdateTestStateFile;

    /// <summary>
    /// <c>%LOCALAPPDATA%\dos-win-mcp\updates</c>: the download cache, the updater copy, setup's logs and the updater's
    /// result (UpdatePaths). Setup's uninstall removes it, also when the rest of the folder is kept.
    /// </summary>
    public static string UpdatesDir => Path.Combine(StateDir, "updates");

    /// <summary>The tray's exe, as setup installs it in <c>&lt;app&gt;\tray\</c>.</summary>
    public const string ExeName = "dos-win-mcp-tray.exe";

    /// <summary>
    /// The updater copy's exe: the tray's own exe under another name, so setup, which closes
    /// <c>dos-win-mcp-tray.exe</c>, never closes the updater that is running it.
    /// </summary>
    public const string UpdaterExeName = "dos-win-mcp-updater.exe";

    /// <summary><c>--apply &lt;setup&gt;</c>: honoured only by the updater copy.</summary>
    public const string ApplyArgument = "--apply";

    /// <summary><c>--wait-pid &lt;pid&gt;</c>: the tray the updater waits for.</summary>
    public const string WaitPidArgument = "--wait-pid";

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
