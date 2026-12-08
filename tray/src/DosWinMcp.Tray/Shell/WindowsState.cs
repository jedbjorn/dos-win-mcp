// Adapted from rst-c src/RST.Tray/Shell/WindowsState.cs, same owner.
// Changes: namespace; RST's update-check presets dropped; the Run value ("Show the tray icon when I sign in") added.
// Every read is best effort; the decisions live in DosWinMcp.Tray.Core (TrayTheme, TrayPaths.RunValueStarts).

using System.IO;
using System.Windows;
using DosWinMcp.Tray.Settings;
using Microsoft.Win32;

namespace DosWinMcp.Tray.Shell;

internal static class WindowsState
{
    private const string PersonalizeKey = @"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize";

    /// <summary>HKCU …\Themes\Personalize\AppsUseLightTheme: true light, false dark, null when unset or unreadable.</summary>
    public static bool? AppsUseLightTheme()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(PersonalizeKey);
            return key?.GetValue("AppsUseLightTheme") is int value ? value != 0 : null;
        }
        catch (Exception)
        {
            return null;
        }
    }

    public static bool HighContrast => SystemParameters.HighContrast;

    /// <summary>The tray's own path (the Run value starts this exe).</summary>
    public static string ExePath => Environment.ProcessPath ?? Path.Combine(AppContext.BaseDirectory, "dos-win-mcp-tray.exe");

    /// <summary>The Run value <c>dos-win-mcp</c> exists (any data: the installer may have written another path to this exe).</summary>
    public static bool? TrayAtSignIn()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(TrayPaths.RunKey);
            return key?.GetValue(TrayPaths.RunValueName) is string data && data.Trim().Length > 0;
        }
        catch (Exception)
        {
            return null;
        }
    }

    /// <summary>Writes or removes the Run value. False (logged) when the registry refused.</summary>
    public static bool SetTrayAtSignIn(bool on)
    {
        try
        {
            using var key = Registry.CurrentUser.CreateSubKey(TrayPaths.RunKey, writable: true);
            if (on) key.SetValue(TrayPaths.RunValueName, TrayPaths.RunValueData(ExePath), RegistryValueKind.String);
            else key.DeleteValue(TrayPaths.RunValueName, throwOnMissingValue: false);
            Log.Information("tray icon at sign-in: {On} ({Data})", on ? "on" : "off", on ? TrayPaths.RunValueData(ExePath) : "removed");
            return true;
        }
        catch (Exception ex)
        {
            Log.Warning(ex, "could not change the Run value {Name}", TrayPaths.RunValueName);
            return false;
        }
    }
}
