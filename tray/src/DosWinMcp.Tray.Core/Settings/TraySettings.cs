// dos-win-mcp's own (the shape follows rst-c's TraySettings: read tolerant, written whole through a temporary file):
// the tray's settings file, %LOCALAPPDATA%\dos-win-mcp\tray.json, and the installer's install record.
// tray.json: {"theme": "system", "first_run_done": true, "check_for_updates": true, "port": 8765}; a missing
// check_for_updates is on (the default), so only an explicit false turns the automatic checks off.

using System.Text.Json;
using System.Text.Json.Nodes;
using DosWinMcp.Tray.Backend;

namespace DosWinMcp.Tray.Settings;

public sealed record TraySettings
{
    /// <summary>System, Light or Dark.</summary>
    public TrayThemeChoice Theme { get; init; } = TrayThemeChoice.System;

    /// <summary>The window has opened once (the first-run Agents rule has been applied).</summary>
    public bool FirstRunDone { get; init; }

    /// <summary>"Check for updates automatically": on by default. Off, the tray contacts nothing unless the user asks.</summary>
    public bool CheckForUpdates { get; init; } = true;

    /// <summary>
    /// The service's port for a pip install on another port (no UI sets it). An installed copy uses the install record's
    /// port instead (<see cref="InstallRecord.ResolvePort"/>).
    /// </summary>
    public int? Port { get; init; }

    public int EffectivePort => Port is > 0 and < 65536 ? Port.Value : BackendJson.DefaultPort;

    /// <summary>Reads <paramref name="path"/>; defaults for a missing, unreadable or malformed file (logged).</summary>
    public static TraySettings Read(string path, Action<string>? log = null)
    {
        try
        {
            if (!File.Exists(path)) return new TraySettings();
            return Parse(File.ReadAllText(path));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            log?.Invoke("tray settings: could not read " + path + ": " + ex.Message);
            return new TraySettings();
        }
    }

    public static TraySettings Parse(string text)
    {
        var o = BackendJson.ParseObject(text);
        if (o is not { } json) return new TraySettings();
        return new TraySettings
        {
            Theme = BackendJson.Str(json, "theme").ToLowerInvariant() switch
            {
                "light" => TrayThemeChoice.Light,
                "dark" => TrayThemeChoice.Dark,
                _ => TrayThemeChoice.System,
            },
            FirstRunDone = BackendJson.Bool(json, "first_run_done") ?? false,
            CheckForUpdates = BackendJson.Bool(json, "check_for_updates") ?? true,
            Port = BackendJson.Int(json, "port"),
        };
    }

    public string ToJson()
    {
        var o = new JsonObject
        {
            ["theme"] = Theme.ToString().ToLowerInvariant(),
            ["first_run_done"] = FirstRunDone,
            ["check_for_updates"] = CheckForUpdates,
        };
        if (Port is { } port) o["port"] = port;
        return o.ToJsonString(new JsonSerializerOptions { WriteIndented = true });
    }

    /// <summary>Writes the file through a temporary file and a replace; false (logged) when it could not.</summary>
    public bool Write(string path, Action<string>? log = null)
    {
        var temp = path + ".tmp";
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(temp, ToJson());
            File.Move(temp, path, overwrite: true);
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            log?.Invoke("tray settings: could not write " + path + ": " + ex.Message);
            try { File.Delete(temp); } catch (Exception) { }
            return false;
        }
    }
}

/// <summary>
/// <c>%LOCALAPPDATA%\dos-win-mcp\install.json</c>, written by the installer:
/// <c>{"mode": "quiet"|"user", "version": "...", "app": "&lt;install folder&gt;", "port": 8765}</c>. Absent for a pip
/// install. <see cref="Python"/> is <c>&lt;app&gt;\python\python.exe</c>; <see cref="Port"/> is the installed service's port;
/// <see cref="App"/> is the install folder (the updates decide from it whether this tray is the installed one).
/// </summary>
public sealed record InstallRecord(string Mode, string Version, string? Python, int? Port = null, string? App = null)
{
    /// <summary>
    /// The service's port: the install record's, else (a pip install) tray.json's <c>port</c>, else 8765. The tray and
    /// the CLI it runs use the same port.
    /// </summary>
    public static int ResolvePort(InstallRecord? record, TraySettings settings)
    {
        if (record?.Port is > 0 and < 65536) return record.Port.Value;
        return settings.EffectivePort;
    }

    public static InstallRecord? Read(string path)
    {
        try
        {
            return File.Exists(path) ? Parse(File.ReadAllText(path)) : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    public static InstallRecord? Parse(string text)
    {
        if (BackendJson.ParseObject(text) is not { } o) return null;
        var app = BackendJson.Str(o, "app");
        var python = app.Length > 0 ? CliLocator.Join(app, "python", "python.exe") : null;
        return new InstallRecord(BackendJson.Str(o, "mode"), BackendJson.Str(o, "version"), python, BackendJson.Int(o, "port"),
            app.Length > 0 ? app : null);
    }
}
