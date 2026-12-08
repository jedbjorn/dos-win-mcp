// Adapted from rst-c src/RST.Tray/Windows/TrayWindow.xaml.cs, same owner.
// Changes: no Health page; FirstFrame cloaking (RST attaches it to its other dark windows); the cap to the work area is
// RST's WindowPlacement.CapToWorkArea in short; the embedded icons are dos-win-mcp's.

using System.IO;
using System.Windows;
using System.Windows.Media.Imaging;
using DosWinMcp.Tray.Dialogs;
using DosWinMcp.Tray.State;
using DosWinMcp.Tray.Theming;

namespace DosWinMcp.Tray.Windows;

internal partial class TrayWindow : Window
{
    /// <summary>Build after <c>AppTheme.Apply</c>: Theme.xaml reads the theme when the window loads it.</summary>
    public TrayWindow(TrayViewModel viewModel)
    {
        ViewModel = viewModel ?? throw new ArgumentNullException(nameof(viewModel));
        InitializeComponent();
        DarkTitleBar.Attach(this);
        FirstFrame.Attach(this);
        Icon = WindowIcon();
        DataContext = viewModel;
        viewModel.RequestClose += OnRequestClose;
        Closed += (_, _) => viewModel.RequestClose -= OnRequestClose;
    }

    public TrayViewModel ViewModel { get; }

    protected override void OnSourceInitialized(EventArgs e)
    {
        base.OnSourceInitialized(e);
        // On a short screen the content scrolls and the title bar and buttons stay visible.
        var area = MonitorWorkArea.Of(this);
        if (area.Height > 0) MaxHeight = area.Height;
        if (area.Width > 0) MaxWidth = area.Width;
    }

    private void OnRequestClose(object? sender, EventArgs e) => Close();

    /// <summary>The app icon, embedded in the tray (null if it cannot be read: Windows' default icon then).</summary>
    internal static BitmapFrame? WindowIcon()
    {
        try
        {
            var bytes = TrayAssets.AppIcon();
            return bytes.Length == 0 ? null : BitmapFrame.Create(new MemoryStream(bytes), BitmapCreateOptions.None, BitmapCacheOption.OnLoad);
        }
        catch (Exception)
        {
            return null;
        }
    }
}

/// <summary>The tray's embedded icons.</summary>
internal static class TrayAssets
{
    public static byte[] AppIcon() => Read("DosWinMcp.Tray.app.ico");

    /// <summary>The notification-area icon for a state, with 16–48 px entries.</summary>
    public static byte[] NotificationIcon(IconState state) => Read(state switch
    {
        IconState.Running => "DosWinMcp.Tray.tray-running.ico",
        IconState.Active => "DosWinMcp.Tray.tray-active.ico",
        IconState.Paused => "DosWinMcp.Tray.tray-paused.ico",
        _ => "DosWinMcp.Tray.tray-stopped.ico",
    });

    private static byte[] Read(string name)
    {
        using var stream = typeof(TrayAssets).Assembly.GetManifestResourceStream(name);
        if (stream is null) return [];
        using var copy = new MemoryStream();
        stream.CopyTo(copy);
        return copy.ToArray();
    }
}
