// dos-win-mcp's own: the tray's log, %LOCALAPPDATA%\dos-win-mcp\tray.log, rolled once to tray.log.1 at 1 MB. RST logs
// through its in-house logger (rst-c src/RST.Core/Logging); this is the small part of it the tray needs, with the same
// call shape (Log.Information("text {Name}", value)) so the code copied from RST.Tray reads unchanged. Placeholders
// are filled in order. Never throws: a log that cannot be written is dropped.

using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using DosWinMcp.Tray.Settings;

namespace DosWinMcp.Tray.Shell;

internal static partial class Log
{
    private const long RollAtBytes = 1024 * 1024;
    private static readonly object Gate = new();
    private static string? _path;

    /// <summary>Opens the log (creating the folder). Without it, lines go to the debugger only.</summary>
    public static void Configure(string? path = null)
    {
        try
        {
            _path = path ?? TrayPaths.LogFile;
            Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
        }
        catch (Exception)
        {
            _path = null;
        }
    }

    public static void Debug(string template, params object?[] args) => Write("DBG", null, template, args);

    public static void Information(string template, params object?[] args) => Write("INF", null, template, args);

    public static void Warning(string template, params object?[] args) => Write("WRN", null, template, args);

    public static void Warning(Exception ex, string template, params object?[] args) => Write("WRN", ex, template, args);

    public static void Error(Exception ex, string template, params object?[] args) => Write("ERR", ex, template, args);

    public static void Fatal(Exception ex, string template, params object?[] args) => Write("FTL", ex, template, args);

    public static void CloseAndFlush()
    {
        // Every line is written through at once; nothing is buffered.
    }

    /// <summary>"text {Name} more {Other}" with args filled in order ({Name:u3} formats are ignored).</summary>
    internal static string Render(string template, object?[] args)
    {
        var i = 0;
        return Placeholder().Replace(template, m =>
        {
            if (i >= args.Length) return m.Value;
            var value = args[i++];
            return value switch
            {
                null => "null",
                IFormattable f => f.ToString(null, CultureInfo.InvariantCulture),
                _ => value.ToString() ?? "",
            };
        });
    }

    [GeneratedRegex(@"\{[A-Za-z_][A-Za-z0-9_]*(:[^}]*)?\}")]
    private static partial Regex Placeholder();

    private static void Write(string level, Exception? ex, string template, object?[] args)
    {
        try
        {
            var line = new StringBuilder()
                .Append(DateTimeOffset.Now.ToString("yyyy-MM-dd HH:mm:ss.fff", CultureInfo.InvariantCulture))
                .Append(' ').Append(level)
                .Append(" [").Append(Environment.ProcessId.ToString(CultureInfo.InvariantCulture)).Append("] ")
                .Append(Render(template, args));
            if (ex is not null) line.AppendLine().Append(ex);
            line.AppendLine();
            var text = line.ToString();
            System.Diagnostics.Debug.Write(text);
            if (_path is null) return;
            lock (Gate)
            {
                var info = new FileInfo(_path);
                if (info.Exists && info.Length > RollAtBytes) File.Move(_path, _path + ".1", overwrite: true);
                using var stream = new FileStream(_path, FileMode.Append, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete);
                var bytes = Encoding.UTF8.GetBytes(text);
                stream.Write(bytes, 0, bytes.Length);
            }
        }
        catch (Exception)
        {
            // The log is best effort.
        }
    }
}
