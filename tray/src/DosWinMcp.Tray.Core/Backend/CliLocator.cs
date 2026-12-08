// dos-win-mcp's own: where the dos-win-mcp command is (contract "Python CLI": from the install record or beside the
// exe, falling back to dos-win-mcp on PATH). Resolved at every call from what is on disk now, so an install, repair or
// uninstall while the tray runs is picked up; no version of Python is written into any path.

namespace DosWinMcp.Tray.Backend;

/// <summary>How to run the CLI: a program and the arguments that come before the command's own.</summary>
/// <param name="Source">Where it was found, for the log and the About text.</param>
public sealed record CliCommand(string FileName, IReadOnlyList<string> PrefixArgs, string Source);

/// <summary>What the locator may look at (Windows paths; injectable so the tests run anywhere).</summary>
/// <param name="AppDirectory">The tray exe's folder (<c>{app}\tray</c> in an installed copy).</param>
/// <param name="LocalAppData"><c>%LOCALAPPDATA%</c>.</param>
/// <param name="PathVariable"><c>%PATH%</c>.</param>
/// <param name="FileExists">Whether a file exists.</param>
/// <param name="InstallRecordPython">The Python named by the install record, when it names one.</param>
public sealed record CliEnvironment(
    string AppDirectory,
    string LocalAppData,
    string? PathVariable,
    Func<string, bool> FileExists,
    string? InstallRecordPython = null);

public static class CliLocator
{
    /// <summary>The arguments that run the package with the private Python: isolated, no bytecode written.</summary>
    public static readonly IReadOnlyList<string> ModuleArgs = ["-I", "-B", "-m", "dos_win_mcp"];

    /// <summary>
    /// In order: the private Python the install record names; <c>..\python\python.exe</c> beside the tray (the installed
    /// layout); the default install folder's private Python; <c>dos-win-mcp.exe</c> or <c>.cmd</c> on PATH; the 0.2.0
    /// pip install's <c>venv\Scripts\dos-win-mcp.exe</c>. Null when none exists. python.exe, not pythonw.exe: the tray
    /// starts it with no console window and reads its stdout.
    /// </summary>
    public static CliCommand? Find(CliEnvironment env)
    {
        ArgumentNullException.ThrowIfNull(env);

        if (!string.IsNullOrWhiteSpace(env.InstallRecordPython) && env.FileExists(env.InstallRecordPython))
            return new CliCommand(env.InstallRecordPython, ModuleArgs, "install record");

        var besideTray = Join(Parent(env.AppDirectory), "python", "python.exe");
        if (env.FileExists(besideTray)) return new CliCommand(besideTray, ModuleArgs, "beside the app");

        if (!string.IsNullOrWhiteSpace(env.LocalAppData))
        {
            var installed = Join(env.LocalAppData, "Programs", "dos-win-mcp", "python", "python.exe");
            if (env.FileExists(installed)) return new CliCommand(installed, ModuleArgs, "install folder");
        }

        foreach (var dir in (env.PathVariable ?? "").Split(';', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries))
        {
            var folder = dir.Trim('"');
            if (folder.Length == 0) continue;
            var exe = Join(folder, "dos-win-mcp.exe");
            if (env.FileExists(exe)) return new CliCommand(exe, [], "PATH");
            var cmd = Join(folder, "dos-win-mcp.cmd");
            // A .cmd runs through cmd.exe; /d skips AutoRun. Only the path is quoted, so cmd /c keeps the quotes.
            if (env.FileExists(cmd)) return new CliCommand("cmd.exe", ["/d", "/c", cmd], "PATH");
        }

        if (!string.IsNullOrWhiteSpace(env.LocalAppData))
        {
            var venv = Join(env.LocalAppData, "dos-win-mcp", "venv", "Scripts", "dos-win-mcp.exe");
            if (env.FileExists(venv)) return new CliCommand(venv, [], "pip install");
        }
        return null;
    }

    /// <summary>A Windows path's parent folder (without the trailing backslash), or the path itself at a root.</summary>
    internal static string Parent(string path)
    {
        var trimmed = path.TrimEnd('\\', '/');
        var cut = trimmed.LastIndexOfAny(['\\', '/']);
        return cut <= 0 ? trimmed : trimmed[..cut];
    }

    internal static string Join(string first, params string[] rest)
    {
        var result = first.TrimEnd('\\', '/');
        foreach (var part in rest) result += "\\" + part.Trim('\\', '/');
        return result;
    }
}
