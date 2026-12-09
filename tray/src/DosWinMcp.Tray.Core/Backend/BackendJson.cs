// dos-win-mcp's own: reads the contract's JSON objects tolerantly. A missing field, a null or a field of another type
// gives that field's default; only a reply that is not a JSON object at all is refused.

using System.Globalization;
using System.Text.Json;

namespace DosWinMcp.Tray.Backend;

public static class BackendJson
{
    public const int DefaultPort = 8765;

    /// <summary>
    /// The one JSON object in a CLI's stdout. The contract says stdout holds exactly that; to survive a stray line
    /// (a warning printed by Python itself), the last line that parses as an object is taken when the whole does not.
    /// </summary>
    public static JsonElement? ParseObject(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return null;
        if (TryObject(text.Trim()) is { } whole) return whole;
        var lines = text.Split('\n', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries);
        for (var i = lines.Length - 1; i >= 0; i--)
            if (lines[i].StartsWith('{') && TryObject(lines[i]) is { } line) return line;
        return null;
    }

    private static JsonElement? TryObject(string text)
    {
        try
        {
            using var doc = JsonDocument.Parse(text);
            return doc.RootElement.ValueKind == JsonValueKind.Object ? doc.RootElement.Clone() : null;
        }
        catch (JsonException)
        {
            return null;
        }
    }

    /// <summary><c>ok</c>: true only when present and true. A reply without <c>ok</c> counts as ok when it is not an error shape.</summary>
    public static bool IsOk(JsonElement o) =>
        o.TryGetProperty("ok", out var ok) ? ok.ValueKind == JsonValueKind.True : !o.TryGetProperty("error", out _);

    public static (string Code, string Message) ErrorOf(JsonElement o) => (Str(o, "error"), Str(o, "message"));

    public static ServiceStatus ServiceStatus(JsonElement o) => new(
        State: Str(o, "state").ToLowerInvariant() switch
        {
            "running" => ServiceState.Running,
            "stopped" => ServiceState.Stopped,
            "starting" => ServiceState.Starting,
            _ => ServiceState.Unknown,
        },
        Port: Int(o, "port") ?? DefaultPort,
        Pid: Int(o, "pid"),
        Version: Str(o, "version"),
        Autostart: Bool(o, "autostart"),
        Elevated: Bool(o, "elevated"),
        Task: Str(o, "task"),
        Log: Str(o, "log"),
        InstallMode: Str(o, "install_mode"),
        Paused: Bool(o, "paused"),
        Detail: Str(o, "detail"));

    /// <summary>A lifecycle reply: its status fields when it carries a <c>state</c>, and <c>autostart</c> on its own.</summary>
    public static ServiceActionResult ServiceAction(JsonElement o) => new(
        Status: o.TryGetProperty("state", out _) ? ServiceStatus(o) : null,
        Message: Str(o, "message"),
        Autostart: Bool(o, "autostart") ?? AutostartWord(o));

    private static bool? AutostartWord(JsonElement o) => Str(o, "autostart").ToLowerInvariant() switch
    {
        "on" => true,
        "off" => false,
        _ => null,
    };

    public static LiveStatus LiveStatus(JsonElement o) => new(
        Version: Str(o, "version"),
        Port: Int(o, "port") ?? DefaultPort,
        Pid: Int(o, "pid"),
        StartedAt: Num(o, "started_at") ?? 0,
        Paused: Bool(o, "paused") ?? false,
        Elevated: Bool(o, "elevated") ?? false,
        User: Str(o, "user"),
        Sessions: Array(o, "sessions").Select(s => new SessionInfo(
            Str(s, "client"), Str(s, "client_version"), Num(s, "connected_at") ?? 0, Num(s, "last_call_at") ?? 0,
            Num(s, "last_seen") ?? Math.Max(Num(s, "connected_at") ?? 0, Num(s, "last_call_at") ?? 0))).ToList(),
        Current: o.TryGetProperty("current", out var c) && c.ValueKind == JsonValueKind.Object
            ? new CurrentCall(Long(c, "seq") ?? 0, Str(c, "tool"), Str(c, "client"), Num(c, "started_at") ?? 0)
            : null,
        Recording: Bool(o, "recording") ?? false);

    public static ActivityPage ActivityPage(JsonElement o) => new(
        Latest: Long(o, "latest") ?? 0,
        Events: Array(o, "events").Select(e => new ActivityEvent(
            Seq: Long(e, "seq") ?? 0,
            Time: Num(e, "time") ?? 0,
            Client: Str(e, "client"),
            Tool: Str(e, "tool"),
            Summary: Str(e, "summary"),
            DurationMs: Long(e, "duration_ms"),
            Ok: Bool(e, "ok") ?? true)).OrderBy(e => e.Seq).ToList());

    public static ClientInfo Client(JsonElement o) => new(
        Id: Str(o, "id"),
        Name: Str(o, "name") is { Length: > 0 } name ? name : Str(o, "id"),
        Installed: Bool(o, "installed") ?? false,
        Registered: Bool(o, "registered") ?? false,
        Connected: Bool(o, "connected") ?? false,
        RestartHint: Str(o, "restart_hint"),
        ComputerUse: ComputerUse(Str(o, "computer_use")),
        ManualSnippet: Str(o, "manual_snippet"),
        Detail: Str(o, "detail"),
        NeedsRestart: Bool(o, "needs_restart") ?? true,
        CanConnect: Bool(o, "can_connect") ?? true);

    public static IReadOnlyList<ClientInfo> ClientList(JsonElement o) =>
        Array(o, "clients").Select(Client).Where(c => c.Id.Length > 0).ToList();

    public static ClientActionResult ClientAction(JsonElement o) => new(
        Client: o.TryGetProperty("client", out var c) && c.ValueKind == JsonValueKind.Object ? Client(c) : null,
        Message: Str(o, "message"),
        RestartNeeded: Bool(o, "restart_needed") ?? false);

    public static ComputerUseResult ComputerUseResult(JsonElement o) => new(
        State: ComputerUse(Str(o, "state")),
        NeedsAdmin: Bool(o, "needs_admin") ?? false,
        ManualSteps: Array(o, "manual_steps").Where(s => s.ValueKind == JsonValueKind.String)
            .Select(s => s.GetString() ?? "").Where(s => s.Length > 0).ToList(),
        Message: Str(o, "message"));

    public static ComputerUseState ComputerUse(string text) => text.ToLowerInvariant() switch
    {
        "on" => ComputerUseState.On,
        "off" => ComputerUseState.Off,
        _ => ComputerUseState.Unknown,
    };

    internal static string Str(JsonElement o, string name) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String
            ? v.GetString() ?? ""
            : "";

    internal static bool? Bool(JsonElement o, string name) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(name, out var v)
            ? v.ValueKind switch
            {
                JsonValueKind.True => true,
                JsonValueKind.False => false,
                _ => null,
            }
            : null;

    internal static double? Num(JsonElement o, string name) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number
            && v.TryGetDouble(out var d) ? d : null;

    internal static long? Long(JsonElement o, string name)
    {
        if (Num(o, name) is not { } d || double.IsNaN(d) || double.IsInfinity(d)) return null;
        return d is >= long.MinValue and <= long.MaxValue ? (long)d : null;
    }

    internal static int? Int(JsonElement o, string name) =>
        Long(o, name) is { } l && l is >= int.MinValue and <= int.MaxValue ? (int)l : null;

    internal static IEnumerable<JsonElement> Array(JsonElement o, string name) =>
        o.ValueKind == JsonValueKind.Object && o.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Array
            ? v.EnumerateArray().ToList()
            : [];

    internal static string Invariant(FormattableString s) => s.ToString(CultureInfo.InvariantCulture);
}
