// Adapted from rst-c src/RST.UI/Theming/RstTheme.cs, same owner.
// Changes: named AppTheme; the tray resolves the theme itself (TrayTheme.Resolve) and applies it here.

namespace DosWinMcp.Tray.Theming;

/// <summary>
/// Which palette the tray's windows use. It is read when a window loads Theme.xaml (each load builds a new
/// <see cref="ThemePalette"/>), so a window keeps the theme it opened with; the tray rebuilds its window when it changes.
/// </summary>
public static class AppTheme
{
    /// <summary>The theme of the next window to open (and its dialogs). Light until the first <see cref="Apply"/>.</summary>
    public static UiTheme Current { get; private set; } = UiTheme.Light;

    public static bool IsDark => Current == UiTheme.Dark;

    /// <summary>Sets the theme for the windows opened from now on. UI thread only.</summary>
    public static void Apply(UiTheme theme) => Current = theme;
}
