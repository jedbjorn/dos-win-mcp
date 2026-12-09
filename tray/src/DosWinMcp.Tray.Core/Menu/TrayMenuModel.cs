// Adapted from rst-c src/RST.Core/Tray/TrayMenuModel.cs, same owner.
// Changes: dos-win-mcp's items (contract "Tray app": Open, Check for updates, Start/Stop service, Pause/Resume agents,
// Stop current action, Quit), whose texts and enabled state follow the service's state; Win32Text and Chosen are
// unchanged.

using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.State;

namespace DosWinMcp.Tray.Menu;

/// <summary>A tray menu command. The values are the Win32 menu item ids; 0 is "nothing chosen" (dismissed).</summary>
public enum TrayMenuCommand
{
    None = 0,
    Open = 1,
    StartService = 2,
    StopService = 3,
    PauseAgents = 4,
    ResumeAgents = 5,
    StopCurrentAction = 6,
    Quit = 7,
    CheckForUpdates = 8,
}

/// <summary>One line of the menu: an item, or a separator (<see cref="TrayMenuCommand.None"/>, no text).</summary>
public sealed record TrayMenuEntry(TrayMenuCommand Command, string Text, bool Enabled = true, bool IsDefault = false)
{
    public bool IsSeparator => Command == TrayMenuCommand.None;

    public static TrayMenuEntry Separator { get; } = new(TrayMenuCommand.None, "", Enabled: false);
}

public static class TrayMenuModel
{
    /// <summary>
    /// Open (the default item, bold); Check for updates (always: it checks whatever the setting); a separator; Start or Stop service; Pause or Resume agents; Stop current action; a
    /// separator; Quit. Start shows while the service is down, Stop while it is up; Pause and Resume need the service to
    /// answer; Stop current action needs a call in progress. Nothing is offered while a lifecycle action runs.
    /// </summary>
    public static IReadOnlyList<TrayMenuEntry> Entries(DisplayState state, bool live, bool paused, bool callInProgress, bool busy)
    {
        var up = StatusRules.IsUp(state);
        var service = up
            ? new TrayMenuEntry(TrayMenuCommand.StopService, TrayStrings.Menu_StopService, Enabled: !busy)
            : new TrayMenuEntry(TrayMenuCommand.StartService, TrayStrings.Menu_StartService, Enabled: !busy && StatusRules.CanStart(state));
        var agents = paused
            ? new TrayMenuEntry(TrayMenuCommand.ResumeAgents, TrayStrings.Menu_ResumeAgents, Enabled: live && !busy)
            : new TrayMenuEntry(TrayMenuCommand.PauseAgents, TrayStrings.Menu_PauseAgents, Enabled: live && !busy);
        return
        [
            new TrayMenuEntry(TrayMenuCommand.Open, TrayStrings.Menu_Open, IsDefault: true),
            new TrayMenuEntry(TrayMenuCommand.CheckForUpdates, TrayStrings.Menu_CheckForUpdates),
            TrayMenuEntry.Separator,
            service,
            agents,
            new TrayMenuEntry(TrayMenuCommand.StopCurrentAction, TrayStrings.Menu_StopCurrentAction, Enabled: live && callInProgress),
            TrayMenuEntry.Separator,
            new TrayMenuEntry(TrayMenuCommand.Quit, TrayStrings.Menu_Quit),
        ];
    }

    /// <summary>
    /// A WPF access-key text ("_Open dos-win-mcp") as a Win32 menu text ("&amp;Open dos-win-mcp"): the first single
    /// underscore marks the access key; "__" is a literal underscore, as is any later single one; a literal
    /// ampersand is doubled.
    /// </summary>
    public static string Win32Text(string text)
    {
        ArgumentNullException.ThrowIfNull(text);
        var sb = new System.Text.StringBuilder(text.Length + 2);
        var keyed = false;
        for (var i = 0; i < text.Length; i++)
        {
            var c = text[i];
            if (c == '&')
            {
                sb.Append("&&");
            }
            else if (c == '_' && i + 1 < text.Length && text[i + 1] == '_')
            {
                sb.Append('_');
                i++;
            }
            else if (c == '_' && !keyed && i + 1 < text.Length)
            {
                sb.Append('&');
                keyed = true;
            }
            else
            {
                sb.Append(c);
            }
        }
        return sb.ToString();
    }

    /// <summary>
    /// The command TrackPopupMenuEx returned (TPM_RETURNCMD): one of the enabled items in <paramref name="entries"/>,
    /// else <see cref="TrayMenuCommand.None"/> (dismissed, or an id the menu does not hold).
    /// </summary>
    public static TrayMenuCommand Chosen(IReadOnlyList<TrayMenuEntry> entries, int commandId)
    {
        ArgumentNullException.ThrowIfNull(entries);
        foreach (var entry in entries)
            if (!entry.IsSeparator && entry.Enabled && (int)entry.Command == commandId) return entry.Command;
        return TrayMenuCommand.None;
    }
}
