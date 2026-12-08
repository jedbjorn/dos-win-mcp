// dos-win-mcp's own (the shape follows rst-c's TraySettings: read tolerant, written whole through a temporary file):
// the tray's settings file, %LOCALAPPDATA%\dos-win-mcp\tray.json, and the installer's install record.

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

    /// <summary>The service's port, when not the default (no UI sets it; for a machine that runs it on another port).</summary>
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
            Port = BackendJson.Int(json, "port"),
        };
    }

    public string ToJson()
    {
        var o = new JsonObject
        {
            ["theme"] = Theme.ToString().ToLowerInvariant(),
            ["first_run_done"] = FirstRunDone,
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
/// <c>%LOCALAPPDATA%\dos-win-mcp\install.json</c>: <c>{"mode": "quiet"|"user", "version": "..."}</c>. Absent for a pip
/// install. An optional <c>"app"</c> (the install folder) or <c>"python"</c> (the private python.exe) is honoured when present.
/// </summary>
public sealed record InstallRecord(string Mode, string Version, string? Python)
{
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
        var python = BackendJson.Str(o, "python");
        var app = BackendJson.Str(o, "app");
        if (python.Length == 0 && app.Length > 0) python = CliLocator.Join(app, "python", "python.exe");
        return new InstallRecord(BackendJson.Str(o, "mode"), BackendJson.Str(o, "version"), python.Length > 0 ? python : null);
    }
}
