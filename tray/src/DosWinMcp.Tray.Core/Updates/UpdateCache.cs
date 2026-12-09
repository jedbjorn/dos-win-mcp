// Adapted from rst-c src/RST.Core/Updates/InstallCache.cs, same owner.
// Changes: one product, so one cache folder per version and no state.json (no "Reinstall previous version": Inno Setup
// leaves the previous install in place when an upgrade fails); UpdatePaths names the folders; CleanUp replaces RST's
// prune after install; the atomic write is a temporary file and a rename, as TraySettings does.
//
// Everything an update keeps lives under %LOCALAPPDATA%\dos-win-mcp\updates\ (the data folder, never the install
// folder, which setup replaces), and uninstall removes the whole folder:
//
//   updates\cache\<version>\dos-win-mcp-setup.exe   the downloaded setup
//   updates\cache\<version>\verified.json           written only once every check passed: its sha256 and version
//   updates\updater\                                the updater copy (dos-win-mcp-updater.exe and the tray's files)
//   updates\logs\setup-<version>-<time>.log         setup's log of each update the updater ran
//   updates\result.json                             the updater's result, shown once by the next tray
//
// Every read is fail-safe (a damaged file is "nothing recorded").

using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace DosWinMcp.Tray.Updates;

/// <summary>The folders and files of updates, under <paramref name="UpdatesDir"/> (<c>%LOCALAPPDATA%\dos-win-mcp\updates</c>).</summary>
public sealed record UpdatePaths(string UpdatesDir)
{
    public string CacheRoot => Path.Combine(UpdatesDir, "cache");

    public string UpdaterDir => Path.Combine(UpdatesDir, "updater");

    public string LogsDir => Path.Combine(UpdatesDir, "logs");

    public string ResultFile => Path.Combine(UpdatesDir, "result.json");

    /// <summary><c>logs\setup-&lt;version&gt;-&lt;yyyyMMdd-HHmmss&gt;.log</c>; a second run in the same second gets <c>-2</c>.</summary>
    public string SetupLogFor(ReleaseVersion version, DateTimeOffset at)
    {
        var stem = string.Create(CultureInfo.InvariantCulture, $"setup-{version}-{at.ToLocalTime():yyyyMMdd-HHmmss}");
        var path = Path.Combine(LogsDir, stem + ".log");
        for (var n = 2; File.Exists(path) && n < 100; n++)
            path = Path.Combine(LogsDir, string.Create(CultureInfo.InvariantCulture, $"{stem}-{n}.log"));
        return path;
    }
}

/// <summary>A setup that passed every check, as recorded beside it in <c>verified.json</c>.</summary>
public sealed record VerifiedRecord(
    [property: JsonPropertyName("version")] string Version,
    [property: JsonPropertyName("asset")] string Asset,
    [property: JsonPropertyName("sha256")] string Sha256,
    [property: JsonPropertyName("verifiedUtc")] DateTimeOffset VerifiedUtc);

public static class UpdateCache
{
    public const string VerifiedFileName = "verified.json";

    /// <summary>How many of setup's logs (updates\logs\setup-*.log) clean-up keeps: the newest.</summary>
    public const int KeepSetupLogs = 5;

    private static readonly JsonSerializerOptions Json = new() { WriteIndented = true };

    /// <summary><c>cache\&lt;version&gt;</c>.</summary>
    public static string VersionDir(string cacheRoot, ReleaseVersion version) => Path.Combine(cacheRoot, version.ToString());

    /// <summary>The lower-case hex SHA256 of <paramref name="path"/>. Throws when it cannot be read.</summary>
    public static string Sha256Of(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 16, FileOptions.SequentialScan);
        return Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
    }

    /// <summary>
    /// Opens <paramref name="path"/> so nothing can write to it (others may still read and run it), and checks that its
    /// SHA256 is still <paramref name="expectedSha256"/>. The caller keeps the stream open until setup has finished.
    /// Null (logged) when it changed or cannot be opened.
    /// </summary>
    public static FileStream? HoldVerified(string path, string expectedSha256, Action<string>? log = null)
    {
        FileStream? stream = null;
        try
        {
            stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read, 1 << 16, FileOptions.SequentialScan);
            var actual = Convert.ToHexString(SHA256.HashData(stream)).ToLowerInvariant();
            if (!string.Equals(actual, expectedSha256, StringComparison.Ordinal))
            {
                log?.Invoke($"cache: {path} changed since it was verified (sha256 {actual}, expected {expectedSha256})");
                stream.Dispose();
                return null;
            }
            stream.Position = 0;
            return stream;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            log?.Invoke($"cache: {path} could not be held for the update: {ex.Message}");
            stream?.Dispose();
            return null;
        }
    }

    /// <summary>Writes <c>verified.json</c> beside <paramref name="setupPath"/>. Throws when it cannot.</summary>
    public static void WriteVerified(string setupPath, VerifiedRecord record) =>
        UpdateFiles.WriteAtomic(Path.Combine(Path.GetDirectoryName(setupPath)!, VerifiedFileName), JsonSerializer.Serialize(record, Json));

    /// <summary>
    /// The verification record beside <paramref name="setupPath"/>, when it is for that file and the file still has
    /// the recorded SHA256; null (logged) otherwise.
    /// </summary>
    public static VerifiedRecord? ReadVerified(string setupPath, Action<string>? log = null)
    {
        try
        {
            var file = Path.Combine(Path.GetDirectoryName(setupPath)!, VerifiedFileName);
            if (!File.Exists(file) || !File.Exists(setupPath)) return null;
            var record = JsonSerializer.Deserialize<VerifiedRecord>(File.ReadAllText(file));
            if (record is null || !string.Equals(record.Asset, Path.GetFileName(setupPath), StringComparison.OrdinalIgnoreCase)
                || string.IsNullOrEmpty(record.Sha256))
                return null;
            var actual = Sha256Of(setupPath);
            if (!string.Equals(actual, record.Sha256, StringComparison.Ordinal))
            {
                log?.Invoke($"cache: {setupPath} changed since it was verified (sha256 {actual}, recorded {record.Sha256})");
                return null;
            }
            return record;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or NotSupportedException or ArgumentException)
        {
            log?.Invoke($"cache: no usable verification record for {setupPath}: {ex.Message}");
            return null;
        }
    }

    /// <summary>
    /// After an update, or at any start: removes the updater copy, every cached version that is not newer than the
    /// running <paramref name="installed"/> (a newer one stays, so a failed update is not downloaded again), and all but
    /// the newest <see cref="KeepSetupLogs"/> of setup's logs. Best effort: a file or folder still in use stays until the
    /// next time. Returns what it removed, for the log.
    /// </summary>
    public static IReadOnlyList<string> CleanUp(UpdatePaths paths, ReleaseVersion? installed, Action<string>? log = null)
    {
        ArgumentNullException.ThrowIfNull(paths);
        var removed = new List<string>();
        TryDeleteDir(paths.UpdaterDir, removed, log);
        if (installed is { } current && Directory.Exists(paths.CacheRoot))
        {
            try
            {
                foreach (var dir in Directory.EnumerateDirectories(paths.CacheRoot))
                {
                    var version = ReleaseVersion.TryParseTag("v" + Path.GetFileName(dir));
                    if (version is null || version <= current) TryDeleteDir(dir, removed, log);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                log?.Invoke("cache: could not list " + paths.CacheRoot + ": " + ex.Message);
            }
        }
        try
        {
            if (Directory.Exists(paths.LogsDir))
            {
                var old = new DirectoryInfo(paths.LogsDir).EnumerateFiles("setup-*.log")
                    .OrderByDescending(f => f.LastWriteTimeUtc).ThenByDescending(f => f.Name, StringComparer.Ordinal)
                    .Skip(KeepSetupLogs);
                foreach (var file in old)
                {
                    try
                    {
                        file.Delete();
                        removed.Add(file.FullName);
                    }
                    catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                    {
                        log?.Invoke($"cache: {file.FullName} stays for now: {ex.Message}");
                    }
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            log?.Invoke("cache: could not list " + paths.LogsDir + ": " + ex.Message);
        }
        return removed;
    }

    private static void TryDeleteDir(string dir, List<string> removed, Action<string>? log)
    {
        try
        {
            if (!Directory.Exists(dir)) return;
            Directory.Delete(dir, recursive: true);
            removed.Add(dir);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            log?.Invoke($"cache: {dir} stays for now: {ex.Message}");
        }
    }
}

/// <summary>Small file helpers for the update files.</summary>
public static class UpdateFiles
{
    /// <summary>Writes <paramref name="text"/> through a temporary file in the same folder and a rename. Throws when it cannot.</summary>
    public static void WriteAtomic(string path, string text)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path))!);
        var temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            File.WriteAllText(temp, text, new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
            File.Move(temp, path, overwrite: true);
        }
        finally
        {
            try
            {
                if (File.Exists(temp)) File.Delete(temp);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // A leftover temporary file is harmless.
            }
        }
    }
}
