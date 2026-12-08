// dos-win-mcp's own: how one agent app (contract "Client") reads on the Agents page: its state, which buttons it gets,
// and the lines under it. Pure functions; AgentsModel runs the commands.

using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.State;

/// <summary>The four states the contract names, plus the paste-it-yourself entry for other apps.</summary>
public enum AgentState
{
    NotInstalled,
    NotConnected,

    /// <summary>Set up (registered) but not seen yet: it connects once the app is restarted or next opened.</summary>
    ConnectsAfterRestart,

    Connected,

    /// <summary>The <c>other</c> entry: settings to copy into an app the tray does not know.</summary>
    Manual,
}

public static class AgentRules
{
    public const string OtherId = "other";

    /// <summary>The apps with a built-in computer-use feature the user may want off (the agent then uses dos-win-mcp).</summary>
    public static readonly IReadOnlySet<string> BuiltInComputerUse = new HashSet<string>(StringComparer.Ordinal) { "claude-desktop", "chatgpt-desktop" };

    public static AgentState StateOf(ClientInfo c)
    {
        ArgumentNullException.ThrowIfNull(c);
        if (c.Id == OtherId) return AgentState.Manual;
        if (c.Connected) return AgentState.Connected;
        if (c.Registered) return AgentState.ConnectsAfterRestart;
        return c.Installed ? AgentState.NotConnected : AgentState.NotInstalled;
    }

    public static string StateText(AgentState state) => state switch
    {
        AgentState.NotInstalled => TrayStrings.Agent_NotInstalled,
        AgentState.NotConnected => TrayStrings.Agent_NotConnected,
        AgentState.ConnectsAfterRestart => TrayStrings.Agent_ConnectsAfterRestart,
        AgentState.Connected => TrayStrings.Agent_Connected,
        AgentState.Manual => TrayStrings.Agent_Manual,
        _ => "",
    };

    /// <summary>Connect: the app is installed here and dos-win-mcp is not in its settings yet.</summary>
    public static bool CanConnect(ClientInfo c) => c.Id != OtherId && c.Installed && !c.Registered;

    /// <summary>Disconnect: dos-win-mcp is in its settings.</summary>
    public static bool CanDisconnect(ClientInfo c) => c.Id != OtherId && c.Registered;

    /// <summary>Copy settings: the backend gave text to paste (always for <c>other</c>; for an app whose settings it cannot write).</summary>
    public static bool CanCopySettings(ClientInfo c) => c.ManualSnippet.Length > 0;

    /// <summary>The line under the name: what to do next, in the user's words.</summary>
    public static string Hint(ClientInfo c) => StateOf(c) switch
    {
        AgentState.NotInstalled => TrayStrings.AgentHint_NotInstalled(c.Name),
        AgentState.NotConnected => TrayStrings.AgentHint_NotConnected(c.Name),
        AgentState.ConnectsAfterRestart => c.RestartHint.Length > 0
            ? TrayStrings.AgentHint_Restart(c.Name) + " " + c.RestartHint
            : TrayStrings.AgentHint_Restart(c.Name),
        AgentState.Connected => TrayStrings.AgentHint_Connected(c.Name),
        AgentState.Manual => TrayStrings.AgentHint_Manual,
        _ => "",
    };

    /// <summary>The computer-use line is shown: an installed app that has the feature, or one whose state the backend knows.</summary>
    public static bool ShowsComputerUse(ClientInfo c) =>
        c.Id != OtherId && c.Installed && (BuiltInComputerUse.Contains(c.Id) || c.ComputerUse != ComputerUseState.Unknown);

    public static string ComputerUseText(ComputerUseState state) => state switch
    {
        ComputerUseState.On => TrayStrings.ComputerUse_On,
        ComputerUseState.Off => TrayStrings.ComputerUse_Off,
        _ => TrayStrings.ComputerUse_Unknown,
    };

    /// <summary>The computer-use button: turn it off when on, on when off, check when unknown.</summary>
    public static ComputerUseAction ComputerUseButton(ComputerUseState state) => state switch
    {
        ComputerUseState.On => ComputerUseAction.Off,
        ComputerUseState.Off => ComputerUseAction.On,
        _ => ComputerUseAction.Status,
    };

    public static string ComputerUseButtonText(ComputerUseState state) => ComputerUseButton(state) switch
    {
        ComputerUseAction.Off => TrayStrings.ComputerUse_TurnOff,
        ComputerUseAction.On => TrayStrings.ComputerUse_TurnOn,
        _ => TrayStrings.ComputerUse_Check,
    };

    /// <summary>The apps in the order the page lists them: the backend's order, <c>other</c> last.</summary>
    public static IReadOnlyList<ClientInfo> Ordered(IReadOnlyList<ClientInfo> clients) =>
        clients.Where(c => c.Id != OtherId).Concat(clients.Where(c => c.Id == OtherId)).ToList();

    /// <summary>
    /// First run of a user-mode install opens on Agents when no app is set up yet (contract "Tray app"). Null clients
    /// (not read yet, or the read failed) never move the page.
    /// </summary>
    public static bool OpenOnAgents(bool firstRun, string? installMode, IReadOnlyList<ClientInfo>? clients) =>
        firstRun
        && string.Equals(installMode, "user", StringComparison.OrdinalIgnoreCase)
        && clients is not null
        && !clients.Any(c => c.Registered);

    /// <summary>
    /// A friendly name for an MCP client name the service reports (<c>sessions[].client</c>, <c>activity.client</c>):
    /// the known agent apps by name, anything else as reported.
    /// </summary>
    public static string ClientDisplayName(string client)
    {
        if (string.IsNullOrWhiteSpace(client)) return TrayStrings.Client_Unknown;
        var key = client.Trim().ToLowerInvariant();
        return key switch
        {
            "claude-ai" or "claude-desktop" or "claude desktop" => "Claude Desktop",
            "claude-code" or "claude code" => "Claude Code",
            "codex-mcp-client" or "codex" or "codex-cli" => "Codex",
            "chatgpt" or "chatgpt-desktop" or "openai-codex" => "ChatGPT",
            _ => client.Trim(),
        };
    }
}
