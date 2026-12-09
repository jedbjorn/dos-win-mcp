// Adapted from rst-c src/RST.Core/Updates/ReleaseVersion.cs, same owner.
// Changes: namespace; the second input is the tray's own version (its informational version, the package version
// tray/build.sh passes), not a Windows Installer version string; a release candidate's tray (0.5.0-rc.1) is older than
// its release.
//
// A release's a.b.c version. Two inputs, two rules:
//
//   - a release TAG offered by the feed must be exactly v<major>.<minor>.<patch> (written with ASCII [0-9], since
//     .NET's \d also matches other scripts' digits, and \z, since .NET's $ also matches before a final newline).
//     Anything else is refused, a pre-release such as v0.5.0-rc.1 included, so a pre-release is never offered;
//   - the RUNNING tray's version is a.b.c (a.b.c.d is read as a.b.c), or a.b.c-rc.N for a tray built from a release
//     candidate's tag (packaging/windows/build.py stamps the suffix). A development build's 0.0.0-dev, or anything
//     else, is no version: such a tray is never told it is up to date or out of date.
//
// Comparison is numeric, field by field; a release candidate comes before the release with the same numbers, so a
// 0.5.0-rc.1 tray is offered 0.5.0 and nothing below it.

using System.Globalization;
using System.Text.RegularExpressions;

namespace DosWinMcp.Tray.Updates;

/// <param name="Candidate">The release candidate's number (rc.N) of a running tray; null for a release.</param>
public readonly record struct ReleaseVersion(int Major, int Minor, int Patch, int? Candidate = null) : IComparable<ReleaseVersion>
{
    // At most nine digits a field, so a field always fits an int.
    private static readonly Regex TagPattern = new(@"^v([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})\z",
        RegexOptions.CultureInvariant);

    private static readonly Regex InstalledPattern = new(@"^([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})(?:\.[0-9]{1,9}|-rc\.([0-9]{1,9}))?\z",
        RegexOptions.CultureInvariant);

    /// <summary>A full-release tag (<c>v0.4.1</c>), or null: a pre-release, a draft name or anything else.</summary>
    public static ReleaseVersion? TryParseTag(string? tag) => Match(TagPattern, tag);

    /// <summary>
    /// The running tray's version (<c>0.4.0</c>, <c>0.4.0.0</c> or <c>0.5.0-rc.1</c>), or null (<c>0.0.0-dev</c>,
    /// anything else).
    /// </summary>
    public static ReleaseVersion? TryParseInstalled(string? version) => Match(InstalledPattern, version?.Trim());

    /// <summary>The tag that names this version: <c>v0.4.1</c>.</summary>
    public string Tag => "v" + ToString();

    public int CompareTo(ReleaseVersion other)
    {
        var c = Major.CompareTo(other.Major);
        if (c != 0) return c;
        c = Minor.CompareTo(other.Minor);
        if (c != 0) return c;
        c = Patch.CompareTo(other.Patch);
        if (c != 0) return c;
        // A release candidate comes before its release.
        return (Candidate, other.Candidate) switch
        {
            (null, null) => 0,
            (null, _) => 1,
            (_, null) => -1,
            ({ } a, { } b) => a.CompareTo(b),
        };
    }

    public static bool operator <(ReleaseVersion a, ReleaseVersion b) => a.CompareTo(b) < 0;

    public static bool operator >(ReleaseVersion a, ReleaseVersion b) => a.CompareTo(b) > 0;

    public static bool operator <=(ReleaseVersion a, ReleaseVersion b) => a.CompareTo(b) <= 0;

    public static bool operator >=(ReleaseVersion a, ReleaseVersion b) => a.CompareTo(b) >= 0;

    /// <summary><c>0.4.1</c>.</summary>
    public override string ToString() => Candidate is { } rc
        ? string.Create(CultureInfo.InvariantCulture, $"{Major}.{Minor}.{Patch}-rc.{rc}")
        : string.Create(CultureInfo.InvariantCulture, $"{Major}.{Minor}.{Patch}");

    private static ReleaseVersion? Match(Regex pattern, string? text)
    {
        if (string.IsNullOrEmpty(text)) return null;
        var m = pattern.Match(text);
        if (!m.Success) return null;
        return new ReleaseVersion(
            int.Parse(m.Groups[1].Value, NumberStyles.None, CultureInfo.InvariantCulture),
            int.Parse(m.Groups[2].Value, NumberStyles.None, CultureInfo.InvariantCulture),
            int.Parse(m.Groups[3].Value, NumberStyles.None, CultureInfo.InvariantCulture),
            m.Groups.Count > 4 && m.Groups[4].Success ? int.Parse(m.Groups[4].Value, NumberStyles.None, CultureInfo.InvariantCulture) : null);
    }
}
