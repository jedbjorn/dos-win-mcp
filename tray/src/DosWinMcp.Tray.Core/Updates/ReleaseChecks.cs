// Adapted from rst-c src/RST.Core/Updates/InstallChecks.cs, same owner.
// Changes: one asset, dos-win-mcp-setup.exe, so no catalog, asset pattern or MSI Property table; check 3 is the
// installer's Authenticode signature instead (SignaturePolicy): RST read an MSI's UpgradeCode, dos-win-mcp's Inno Setup
// installer has none to read. The problems that only MSIs had are gone; the signature problems are new.
//
// The checks the setup must pass before the tray hands it to the updater. Pure, so the tests prove every refusal:
//
//   1. the URL is BUILT (UpdateSource): <github>/jedbjorn/dos-win-mcp/releases/download/<tag>/dos-win-mcp-setup.exe,
//      where the tag is a full release (v<a>.<b>.<c>);
//   2. the file's SHA256 equals its line in that release's SHA256SUMS.txt AND the asset's `digest` from one
//      api.github.com/repos/jedbjorn/dos-win-mcp/releases/tags/<tag> call (FindDigest);
//   3. its Authenticode signature (SignaturePolicy): a signed tray takes only a valid signature by AnJ Arch-Tech LLC;
//      an unsigned tray (a development or pull-request build) also takes an unsigned setup, never a bad signature;
//   4. the version is newer than the running tray's: no downgrades, no reinstall of the same version.
//
// Each refusal is an InstallProblem plus a detail for the log; the window shows only a plain phrase for the problem.

using System.Text.Json;
using System.Text.RegularExpressions;

namespace DosWinMcp.Tray.Updates;

/// <summary>Why the tray did not update, or why an update did not finish.</summary>
public enum InstallProblem
{
    None,

    /// <summary>Not newer than the running tray (a downgrade or the same version), or the tray's version is unknown.</summary>
    NotNewer,

    /// <summary>GitHub could not be asked (see <see cref="NetFailure"/>).</summary>
    Network,

    /// <summary>A redirect led off the release-asset host allowlist.</summary>
    RedirectNotAllowed,

    /// <summary>The release has no SHA256SUMS.txt.</summary>
    SumsMissing,

    /// <summary>The release's SHA256SUMS.txt is not in the expected form.</summary>
    SumsUnreadable,

    /// <summary>SHA256SUMS.txt has no line for the setup.</summary>
    NotInSums,

    /// <summary>The GitHub API has no such full release (missing, a draft, a pre-release, another tag).</summary>
    ReleaseNotFound,

    /// <summary>The GitHub API lists no asset of that name, or no digest for it.</summary>
    DigestMissing,

    /// <summary>SHA256SUMS.txt and GitHub's digest disagree.</summary>
    DigestMismatch,

    /// <summary>The downloaded file's SHA256 is not the one both sources vouch for, or it changed since.</summary>
    HashMismatch,

    /// <summary>A download was larger than the tray accepts.</summary>
    TooLarge,

    /// <summary>The setup is unsigned, and this tray is signed.</summary>
    Unsigned,

    /// <summary>The setup's signature is not valid (a changed file, an untrusted or broken signature).</summary>
    BadSignature,

    /// <summary>The setup is validly signed, but not by AnJ Arch-Tech LLC.</summary>
    WrongSigner,

    /// <summary>The download could not be saved (disk full, a locked file).</summary>
    DiskError,

    /// <summary>This tray is not a setup install in user mode: it offers the release page, not Update.</summary>
    NotOffered,

    /// <summary>The updater copy could not be prepared or started.</summary>
    UpdaterFailed,

    /// <summary>The tray was closing, or the user cancelled.</summary>
    Cancelled,
}

/// <summary>A refusal: the problem (for the window) and a detail (for the log only).</summary>
public readonly record struct CheckResult(InstallProblem Problem, string Detail)
{
    public static CheckResult Pass { get; } = new(InstallProblem.None, "");

    public bool Passed => Problem == InstallProblem.None;
}

public static class ReleaseChecks
{
    /// <summary>The release asset the tray installs.</summary>
    public const string SetupAsset = "dos-win-mcp-setup.exe";

    /// <summary>The release's checksums.</summary>
    public const string SumsFileName = "SHA256SUMS.txt";

    private static readonly Regex Hex64 = new(@"^[0-9a-f]{64}\z", RegexOptions.CultureInvariant);
    private static readonly Regex Digest = new(@"^sha256:([0-9a-f]{64})\z", RegexOptions.CultureInvariant);

    /// <summary>Check 4: <paramref name="version"/> is newer than the running tray's <paramref name="installed"/>.</summary>
    public static CheckResult Newer(ReleaseVersion version, ReleaseVersion? installed) => installed switch
    {
        null => new CheckResult(InstallProblem.NotNewer, $"this tray's version is not a release version, so {version} is not installed over it"),
        { } current when version <= current => new CheckResult(InstallProblem.NotNewer, $"{version} is not newer than the running {current}"),
        _ => CheckResult.Pass,
    };

    /// <summary>
    /// Check 2's second source: the asset's <c>digest</c> (<c>sha256:&lt;hex&gt;</c>) in the API's answer for the
    /// release. Refused unless the answer is for exactly <paramref name="version"/>'s tag, a full release (not a draft or
    /// pre-release), listing <paramref name="asset"/> once with a SHA-256 digest.
    /// </summary>
    public static string? FindDigest(string json, ReleaseVersion version, string asset, out CheckResult refusal)
    {
        refusal = CheckResult.Pass;
        try
        {
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            if (root.ValueKind != JsonValueKind.Object)
            {
                refusal = new CheckResult(InstallProblem.ReleaseNotFound, "the API answer is not a release");
                return null;
            }
            if (Text(root, "tag_name") != version.Tag)
            {
                refusal = new CheckResult(InstallProblem.ReleaseNotFound, $"the API answered for tag '{Text(root, "tag_name")}', not {version.Tag}");
                return null;
            }
            if (Bool(root, "draft") || Bool(root, "prerelease"))
            {
                refusal = new CheckResult(InstallProblem.ReleaseNotFound, $"{version.Tag} is a draft or a pre-release");
                return null;
            }
            if (!root.TryGetProperty("assets", out var assets) || assets.ValueKind != JsonValueKind.Array)
            {
                refusal = new CheckResult(InstallProblem.DigestMissing, "the API answer lists no assets");
                return null;
            }
            string? digest = null;
            var count = 0;
            foreach (var a in assets.EnumerateArray())
            {
                if (a.ValueKind != JsonValueKind.Object || Text(a, "name") != asset) continue;
                count++;
                digest = Text(a, "digest");
            }
            if (count != 1)
            {
                refusal = new CheckResult(InstallProblem.DigestMissing,
                    count == 0 ? $"the release has no asset {asset}" : $"the release lists {asset} {count} times");
                return null;
            }
            var m = digest is null ? null : Digest.Match(digest);
            if (m is not { Success: true })
            {
                refusal = new CheckResult(InstallProblem.DigestMissing, $"GitHub gives no sha256 digest for {asset} ('{digest}')");
                return null;
            }
            return m.Groups[1].Value;
        }
        catch (JsonException ex)
        {
            refusal = new CheckResult(InstallProblem.ReleaseNotFound, "the API answer is not JSON: " + ex.Message);
            return null;
        }
    }

    /// <summary>Check 2: SHA256SUMS.txt and GitHub's digest name the same SHA256.</summary>
    public static CheckResult SourcesAgree(string sumsHash, string digest, string asset) =>
        string.Equals(sumsHash, digest, StringComparison.Ordinal) && Hex64.IsMatch(sumsHash)
            ? CheckResult.Pass
            : new CheckResult(InstallProblem.DigestMismatch, $"{asset}: SHA256SUMS.txt says {sumsHash}, GitHub's digest is {digest}");

    /// <summary>Check 2: the downloaded file is what both sources vouch for.</summary>
    public static CheckResult HashMatches(string actual, string expected, string asset) =>
        string.Equals(actual, expected, StringComparison.Ordinal)
            ? CheckResult.Pass
            : new CheckResult(InstallProblem.HashMismatch, $"{asset}: downloaded sha256 {actual}, expected {expected}");

    private static string? Text(JsonElement o, string name) =>
        o.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() : null;

    private static bool Bool(JsonElement o, string name) =>
        o.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.True;
}

/// <summary>What WinVerifyTrust says about a file's Authenticode signature.</summary>
public enum SignatureStatus
{
    /// <summary>The file carries no signature.</summary>
    Unsigned,

    /// <summary>A signature that Windows trusts, on an unchanged file.</summary>
    Valid,

    /// <summary>A signature that is broken, untrusted or for other bytes; or the file could not be checked.</summary>
    Invalid,
}

/// <param name="Status">Unsigned, valid or invalid.</param>
/// <param name="Signer">The signing certificate's common name (CN), when there is a signature.</param>
/// <param name="Detail">WinVerifyTrust's result, for the log.</param>
public sealed record SignatureInfo(SignatureStatus Status, string? Signer = null, string Detail = "")
{
    public static SignatureInfo None { get; } = new(SignatureStatus.Unsigned);

    public override string ToString() => Status switch
    {
        SignatureStatus.Unsigned => "unsigned",
        SignatureStatus.Valid => $"signed by {Signer}",
        _ => $"invalid signature ({Detail}){(Signer is null ? "" : ", signer " + Signer)}",
    };
}

/// <summary>Reads a file's Authenticode signature (the tray: WinVerifyTrust; the tests fake it). Never throws.</summary>
public interface IAuthenticode
{
    SignatureInfo Inspect(string path);
}

public static class SignaturePolicy
{
    /// <summary>The one signer of dos-win-mcp's releases: the certificate's common name.</summary>
    public const string Signer = "AnJ Arch-Tech LLC";

    /// <summary>
    /// A tray counts as signed when its file carries any signature, even a broken one: only a tray with no signature
    /// at all (a development or pull-request build) is treated as unsigned.
    /// </summary>
    public static bool IsSigned(SignatureInfo tray) => tray.Status != SignatureStatus.Unsigned;

    /// <summary>
    /// Check 3: a signed tray takes only a setup validly signed by <see cref="Signer"/>; an unsigned tray takes that or
    /// an unsigned setup, but never a setup whose signature is broken or by anyone else.
    /// </summary>
    public static CheckResult Check(SignatureInfo tray, SignatureInfo setup)
    {
        ArgumentNullException.ThrowIfNull(tray);
        ArgumentNullException.ThrowIfNull(setup);
        switch (setup.Status)
        {
            case SignatureStatus.Unsigned:
                return IsSigned(tray)
                    ? new CheckResult(InstallProblem.Unsigned, $"the setup is unsigned and this tray is {tray}")
                    : CheckResult.Pass;
            case SignatureStatus.Valid when string.Equals(setup.Signer, Signer, StringComparison.Ordinal):
                return CheckResult.Pass;
            case SignatureStatus.Valid:
                return new CheckResult(InstallProblem.WrongSigner, $"the setup is signed by '{setup.Signer}', not {Signer}");
            default:
                return new CheckResult(InstallProblem.BadSignature, $"the setup's signature is not valid: {setup}");
        }
    }
}
