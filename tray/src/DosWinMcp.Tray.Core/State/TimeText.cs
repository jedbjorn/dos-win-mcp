// dos-win-mcp's own: short time texts for the Status and Activity pages ("12 s ago", "198 ms", "1 min 4 s").

using System.Globalization;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.State;

public static class TimeText
{
    /// <summary>The service's times are Unix seconds (floating point).</summary>
    public static DateTimeOffset FromUnix(double seconds) =>
        DateTimeOffset.FromUnixTimeMilliseconds((long)Math.Round(seconds * 1000));

    /// <summary>"just now", "12 s ago", "4 min ago", "2 h ago".</summary>
    public static string Ago(DateTimeOffset then, DateTimeOffset now)
    {
        var age = now - then;
        if (age < TimeSpan.FromSeconds(5)) return TrayStrings.Time_JustNow;
        if (age < TimeSpan.FromMinutes(1)) return TrayStrings.Time_SecondsAgo((int)age.TotalSeconds);
        if (age < TimeSpan.FromHours(1)) return TrayStrings.Time_MinutesAgo((int)age.TotalMinutes);
        return TrayStrings.Time_HoursAgo((int)age.TotalHours);
    }

    /// <summary>"198 ms", "1.2 s", "1 min 4 s".</summary>
    public static string Duration(TimeSpan span)
    {
        if (span < TimeSpan.Zero) span = TimeSpan.Zero;
        if (span < TimeSpan.FromSeconds(1)) return TrayStrings.Time_Ms((int)span.TotalMilliseconds);
        if (span < TimeSpan.FromSeconds(10)) return TrayStrings.Time_Seconds(span.TotalSeconds.ToString("0.0", CultureInfo.InvariantCulture));
        if (span < TimeSpan.FromMinutes(1)) return TrayStrings.Time_Seconds((int)span.TotalSeconds);
        return TrayStrings.Time_Minutes((int)span.TotalMinutes, span.Seconds);
    }

    /// <summary>A local clock time for the Activity list: "14:03:27".</summary>
    public static string Clock(DateTimeOffset time, TimeZoneInfo zone) =>
        TimeZoneInfo.ConvertTime(time, zone).ToString("HH:mm:ss", CultureInfo.InvariantCulture);
}
