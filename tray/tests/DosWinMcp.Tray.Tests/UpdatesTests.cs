// The tray's update checks and self-update (DosWinMcp.Tray.Core/Updates): versions, SHA256SUMS.txt, the host allowlist
// and the test hook, the feed, the digest and signature checks, the schedule, what is announced, the updater's result,
// where Update is offered, the download and the updater with fakes for the network and Windows.

using System.Net;
using System.Security.Cryptography;
using System.Text;
using DosWinMcp.Tray.Backend;
using DosWinMcp.Tray.Menu;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.State;
using DosWinMcp.Tray.Updates;

namespace DosWinMcp.Tray.Tests;

internal static class U
{
    public static ReleaseVersion V(string s) => ReleaseVersion.TryParseInstalled(s)!.Value;

    public static string Sha(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes)).ToLowerInvariant();

    public static SignatureInfo Unsigned => new(SignatureStatus.Unsigned, null, "not signed");

    public static SignatureInfo Ours => new(SignatureStatus.Valid, SignaturePolicy.Signer, "valid");

    public static string TempDir()
    {
        var dir = Path.Combine(Path.GetTempPath(), "dwm-updates-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        return dir;
    }
}

/// <summary>Answers each request from a script and records what it was sent.</summary>
internal sealed class ScriptedHandler(Func<HttpRequestMessage, HttpResponseMessage> answer) : HttpMessageHandler
{
    private readonly object _gate = new();

    public List<(HttpMethod Method, Uri Uri, string? Accept)> Requests { get; } = [];

    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
    {
        lock (_gate) Requests.Add((request.Method, request.RequestUri!, request.Headers.Accept.ToString()));
        return Task.FromResult(answer(request));
    }

    public static HttpResponseMessage Redirect(string location, HttpStatusCode code = HttpStatusCode.Found)
    {
        var r = new HttpResponseMessage(code);
        r.Headers.Location = new Uri(location, UriKind.RelativeOrAbsolute);
        return r;
    }

    public static HttpResponseMessage Ok(byte[] body) => new(HttpStatusCode.OK) { Content = new ByteArrayContent(body) };

    public static HttpResponseMessage Ok(string body) => Ok(Encoding.UTF8.GetBytes(body));
}

/// <summary>A scripted release on GitHub: the feed, SHA256SUMS.txt, the API's digest and the setup.</summary>
internal sealed class FakeRelease
{
    public FakeRelease(string version, byte[]? setup = null)
    {
        Version = U.V(version);
        Setup = setup ?? Encoding.UTF8.GetBytes("setup " + version);
        SumsHash = U.Sha(Setup);
        DigestHash = SumsHash;
    }

    public ReleaseVersion Version { get; }

    public byte[] Setup { get; set; }

    public string SumsHash { get; set; }

    public string DigestHash { get; set; }

    /// <summary>Where the setup download redirects (null: answered by github.com itself).</summary>
    public string? SetupRedirect { get; set; } = "https://release-assets.githubusercontent.com/github-production-release-asset/1?sig=x";

    public string Sums => $"{SumsHash}  dos-win-mcp-setup.exe\n{new string('a', 64)}  dos_win_mcp-{Version}-py3-none-any.whl\n";

    public string Api => $$"""
        {"tag_name":"{{Version.Tag}}","draft":false,"prerelease":false,
         "assets":[{"name":"dos-win-mcp-setup.exe","digest":"sha256:{{DigestHash}}"},{"name":"SHA256SUMS.txt","digest":null}]}
        """;

    public HttpResponseMessage Answer(HttpRequestMessage request)
    {
        var uri = request.RequestUri!;
        var tag = Version.Tag;
        if (uri.AbsolutePath.EndsWith("/releases/latest", StringComparison.Ordinal))
            return ScriptedHandler.Redirect($"https://github.com/jedbjorn/dos-win-mcp/releases/tag/{tag}");
        if (uri.AbsolutePath.EndsWith($"/releases/download/{tag}/SHA256SUMS.txt", StringComparison.Ordinal))
            return ScriptedHandler.Ok(Sums);
        if (uri.AbsolutePath.EndsWith($"/releases/tags/{tag}", StringComparison.Ordinal)) return ScriptedHandler.Ok(Api);
        if (uri.AbsolutePath.EndsWith($"/releases/download/{tag}/dos-win-mcp-setup.exe", StringComparison.Ordinal))
            return SetupRedirect is { } to && uri.Host == "github.com" ? ScriptedHandler.Redirect(to) : ScriptedHandler.Ok(Setup);
        if (uri.Host == "release-assets.githubusercontent.com") return ScriptedHandler.Ok(Setup);
        return new HttpResponseMessage(HttpStatusCode.NotFound);
    }
}

internal sealed class FakeAuthenticode(SignatureInfo setup) : IAuthenticode
{
    public SignatureInfo Setup { get; set; } = setup;

    public int Calls { get; private set; }

    public SignatureInfo Inspect(string path)
    {
        Calls++;
        return Setup;
    }
}

public class ReleaseVersionTests
{
    [Fact]
    public void Only_full_release_tags_parse()
    {
        Assert.Equal(new ReleaseVersion(0, 4, 1), ReleaseVersion.TryParseTag("v0.4.1"));
        foreach (var tag in new[] { "0.4.1", "v0.4.1-rc1", "v0.4", "v0.4.1.2", "V0.4.1", "v0.4.1 ", "", null, "v1234567890.0.0" })
            Assert.Null(ReleaseVersion.TryParseTag(tag));
    }

    [Fact]
    public void The_tray_version_parses_but_a_development_build_does_not()
    {
        Assert.Equal(new ReleaseVersion(0, 4, 0), ReleaseVersion.TryParseInstalled("0.4.0"));
        Assert.Equal(new ReleaseVersion(0, 4, 0), ReleaseVersion.TryParseInstalled("0.4.0.0"));
        Assert.Null(ReleaseVersion.TryParseInstalled("0.0.0-dev"));
        Assert.Null(ReleaseVersion.TryParseInstalled("0.5.0rc1"));
    }

    [Fact]
    public void A_release_candidates_tray_is_older_than_its_release()
    {
        var rc = ReleaseVersion.TryParseInstalled("0.5.0-rc.2")!.Value;
        Assert.Equal("0.5.0-rc.2", rc.ToString());
        Assert.True(U.V("0.5.0") > rc);
        Assert.True(rc > U.V("0.4.9"));
        Assert.True(rc > ReleaseVersion.TryParseInstalled("0.5.0-rc.1")!.Value);
        Assert.Null(ReleaseVersion.TryParseTag("v0.5.0-rc.2"));
        Assert.True(new UpdateState { Latest = U.V("0.5.0") }.ShouldAnnounce(rc));
        Assert.False(new UpdateState { Latest = U.V("0.4.9") }.ShouldAnnounce(rc));
        Assert.True(ReleaseChecks.Newer(U.V("0.5.0"), rc).Passed);
    }

    [Fact]
    public void Versions_compare_by_number_not_text()
    {
        Assert.True(U.V("0.10.0") > U.V("0.9.9"));
        Assert.True(U.V("1.0.0") > U.V("0.99.99"));
        Assert.True(U.V("0.4.1") > U.V("0.4.0"));
        Assert.True(U.V("0.4.0") >= U.V("0.4.0"));
        Assert.Equal("v0.4.1", U.V("0.4.1").Tag);
    }
}

public class Sha256SumsTests
{
    private static readonly string H = new string('0', 63) + "1";

    [Fact]
    public void Reads_the_files_the_release_lists()
    {
        var sums = Sha256Sums.TryParse($"{H}  dos-win-mcp-setup.exe\r\n\n{new string('b', 64)}  dos_win_mcp-0.4.1-py3-none-any.whl\n", out var error);
        Assert.Null(error);
        Assert.Equal(H, sums!.HashOf("dos-win-mcp-setup.exe"));
        Assert.Null(sums.HashOf("DOS-WIN-MCP-SETUP.EXE"));
        Assert.Null(sums.HashOf("other.exe"));
    }

    [Theory]
    [InlineData("")]
    [InlineData("0000  dos-win-mcp-setup.exe")]
    [InlineData("ABCDEF0000000000000000000000000000000000000000000000000000000001  dos-win-mcp-setup.exe")]
    [InlineData("0000000000000000000000000000000000000000000000000000000000000001 *dos-win-mcp-setup.exe")]
    [InlineData("0000000000000000000000000000000000000000000000000000000000000001  dir/dos-win-mcp-setup.exe")]
    [InlineData("0000000000000000000000000000000000000000000000000000000000000001  a.exe\n0000000000000000000000000000000000000000000000000000000000000002  A.exe")]
    public void Anything_else_makes_the_whole_file_unreadable(string text) =>
        Assert.Null(Sha256Sums.TryParse(text, out _));
}

public class UpdateSourceTests
{
    private static readonly UpdateSource GitHub = UpdateSource.GitHubReleases;

    [Fact]
    public void GitHub_urls_name_the_one_repository()
    {
        Assert.Equal("https://github.com/jedbjorn/dos-win-mcp/releases/latest", GitHub.LatestUri.AbsoluteUri);
        Assert.Equal("https://github.com/jedbjorn/dos-win-mcp/releases/download/v0.4.1/SHA256SUMS.txt",
            GitHub.DownloadUri(U.V("0.4.1"), "SHA256SUMS.txt").AbsoluteUri);
        Assert.Equal("https://api.github.com/repos/jedbjorn/dos-win-mcp/releases/tags/v0.4.1", GitHub.ReleaseApiUri(U.V("0.4.1")).AbsoluteUri);
        Assert.Equal("https://github.com/jedbjorn/dos-win-mcp/releases/tag/v0.4.1", GitHub.ReleasePageUri(U.V("0.4.1")).AbsoluteUri);
        Assert.Throws<ArgumentException>(() => GitHub.DownloadUri(U.V("0.4.1"), "../x.exe"));
    }

    [Theory]
    [InlineData("https://github.com/x", UpdateHostUse.Feed, true)]
    [InlineData("https://api.github.com/x", UpdateHostUse.Feed, false)]
    [InlineData("https://api.github.com/x", UpdateHostUse.Api, true)]
    [InlineData("https://github.com/x", UpdateHostUse.Api, false)]
    [InlineData("https://github.com/x", UpdateHostUse.Download, true)]
    [InlineData("https://objects.githubusercontent.com/x", UpdateHostUse.Download, false)]
    [InlineData("https://objects.githubusercontent.com/x", UpdateHostUse.DownloadRedirect, true)]
    [InlineData("https://release-assets.githubusercontent.com/x", UpdateHostUse.DownloadRedirect, true)]
    [InlineData("https://github.com/x", UpdateHostUse.DownloadRedirect, false)]
    [InlineData("https://evil.example/x", UpdateHostUse.DownloadRedirect, false)]
    [InlineData("https://objects.githubusercontent.com.evil.example/x", UpdateHostUse.DownloadRedirect, false)]
    [InlineData("http://github.com/x", UpdateHostUse.Feed, false)]
    [InlineData("https://github.com:8443/x", UpdateHostUse.Feed, false)]
    [InlineData("https://user@github.com/x", UpdateHostUse.Feed, false)]
    public void The_allowlist_is_exact_hosts_over_https_per_use(string url, UpdateHostUse use, bool allowed) =>
        Assert.Equal(allowed, GitHub.IsAllowed(new Uri(url), use));

    [Fact]
    public void The_test_hook_is_honoured_only_by_an_unsigned_tray()
    {
        var log = new List<string>();
        var test = UpdateSourceRule.Choose("http://127.0.0.1:8080/qa", traySigned: false, log.Add);
        Assert.True(test.IsTest);
        Assert.Equal("http://127.0.0.1:8080/qa/jedbjorn/dos-win-mcp/releases/latest", test.LatestUri.AbsoluteUri);
        Assert.Equal("http://127.0.0.1:8080/qa/repos/jedbjorn/dos-win-mcp/releases/tags/v0.4.1", test.ReleaseApiUri(U.V("0.4.1")).AbsoluteUri);
        Assert.Equal("http://127.0.0.1:8080/qa/jedbjorn/dos-win-mcp/releases/download/v0.4.1/dos-win-mcp-setup.exe",
            test.DownloadUri(U.V("0.4.1"), "dos-win-mcp-setup.exe").AbsoluteUri);
        Assert.Contains("http://127.0.0.1:8080/qa", Assert.Single(log), StringComparison.Ordinal);
        log.Clear();

        var signed = UpdateSourceRule.Choose("http://127.0.0.1:8080/qa", traySigned: true, log.Add);
        Assert.Same(UpdateSource.GitHubReleases, signed);
        Assert.Contains(log, l => l.Contains("ignored", StringComparison.Ordinal) && l.Contains("signed", StringComparison.Ordinal));

        Assert.Same(UpdateSource.GitHubReleases, UpdateSourceRule.Choose(null, traySigned: false));
        Assert.Same(UpdateSource.GitHubReleases, UpdateSourceRule.Choose("ftp://x/", traySigned: false));
        Assert.Same(UpdateSource.GitHubReleases, UpdateSourceRule.Choose("http://x/?q=1", traySigned: false));
        Assert.Same(UpdateSource.GitHubReleases, UpdateSourceRule.Choose("http://u:p@x/", traySigned: false));
    }

    [Fact]
    public void The_test_hook_allows_only_its_own_origin_and_path()
    {
        var test = UpdateSource.TryTestBase("http://127.0.0.1:8080/qa", out _)!;
        Assert.True(test.IsAllowed(new Uri("http://127.0.0.1:8080/qa/x"), UpdateHostUse.DownloadRedirect));
        Assert.False(test.IsAllowed(new Uri("http://127.0.0.1:8080/other/x"), UpdateHostUse.Download));
        Assert.False(test.IsAllowed(new Uri("http://127.0.0.1:8081/qa/x"), UpdateHostUse.Download));
        Assert.False(test.IsAllowed(new Uri("https://127.0.0.1:8080/qa/x"), UpdateHostUse.Download));
        Assert.False(test.IsAllowed(new Uri("https://github.com/jedbjorn/dos-win-mcp/releases/latest"), UpdateHostUse.Feed));
    }
}

public class ReleaseFeedTests
{
    private static readonly UpdateSource GitHub = UpdateSource.GitHubReleases;

    private static FeedResult Parse(HttpStatusCode code, string? location) =>
        ReleaseFeed.ParseLatestRedirect(GitHub, code, location is null ? null : new Uri(location, UriKind.RelativeOrAbsolute), GitHub.LatestUri);

    [Fact]
    public void The_redirect_names_the_latest_full_release()
    {
        Assert.Equal(U.V("0.4.1"), Parse(HttpStatusCode.Found, "https://github.com/jedbjorn/dos-win-mcp/releases/tag/v0.4.1").Version);
        Assert.Equal(U.V("0.4.1"), Parse(HttpStatusCode.Found, "/jedbjorn/dos-win-mcp/releases/tag/v0.4.1").Version);
        Assert.Equal(FeedOutcome.NoRelease, Parse(HttpStatusCode.Found, "https://github.com/jedbjorn/dos-win-mcp/releases").Outcome);
    }

    [Theory]
    [InlineData(HttpStatusCode.Found, "https://github.com/jedbjorn/dos-win-mcp/releases/tag/v0.5.0-rc1")]
    [InlineData(HttpStatusCode.Found, "https://evil.example/jedbjorn/dos-win-mcp/releases/tag/v0.4.1")]
    [InlineData(HttpStatusCode.Found, "https://github.com/someone/else/releases/tag/v0.4.1")]
    [InlineData(HttpStatusCode.Found, "https://github.com/jedbjorn/dos-win-mcp/releases/tag/v0.4.1?x=1")]
    [InlineData(HttpStatusCode.Found, null)]
    [InlineData(HttpStatusCode.OK, null)]
    [InlineData(HttpStatusCode.TooManyRequests, null)]
    public void Anything_else_is_a_failed_check(HttpStatusCode code, string? location) =>
        Assert.Equal(FeedOutcome.Failed, Parse(code, location).Outcome);

    [Fact]
    public async Task The_check_is_one_HEAD_to_github()
    {
        var handler = new ScriptedHandler(new FakeRelease("0.4.1").Answer);
        using var client = new HttpClient(handler);
        var result = await ReleaseFeed.GetLatestAsync(client, GitHub, CancellationToken.None);
        Assert.Equal(U.V("0.4.1"), result.Version);
        var request = Assert.Single(handler.Requests);
        Assert.Equal(HttpMethod.Head, request.Method);
        Assert.Equal(GitHub.LatestUri, request.Uri);
    }

    [Fact]
    public async Task A_network_failure_never_throws()
    {
        using var client = new HttpClient(new ScriptedHandler(_ => throw new HttpRequestException("no route")));
        var result = await ReleaseFeed.GetLatestAsync(client, GitHub, CancellationToken.None);
        Assert.Equal(FeedOutcome.Failed, result.Outcome);
        Assert.Equal(NetFailure.Offline, result.Failure);
    }
}

public class ReleaseChecksTests
{
    private static readonly string H = new('c', 64);

    private static string Api(string tag = "v0.4.1", string digest = "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
                              bool prerelease = false, string asset = "dos-win-mcp-setup.exe") =>
        $$"""{"tag_name":"{{tag}}","draft":false,"prerelease":{{(prerelease ? "true" : "false")}},"assets":[{"name":"{{asset}}","digest":"{{digest}}"}]}""";

    [Fact]
    public void The_digest_is_read_for_exactly_the_tag_and_asset()
    {
        Assert.Equal(H, ReleaseChecks.FindDigest(Api(), U.V("0.4.1"), ReleaseChecks.SetupAsset, out var ok));
        Assert.True(ok.Passed);
    }

    [Theory]
    [InlineData("v0.4.2", "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc", false, "dos-win-mcp-setup.exe", InstallProblem.ReleaseNotFound)]
    [InlineData("v0.4.1", "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc", true, "dos-win-mcp-setup.exe", InstallProblem.ReleaseNotFound)]
    [InlineData("v0.4.1", "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc", false, "other.exe", InstallProblem.DigestMissing)]
    [InlineData("v0.4.1", "sha512:cccc", false, "dos-win-mcp-setup.exe", InstallProblem.DigestMissing)]
    public void Anything_else_is_refused(string tag, string digest, bool prerelease, string asset, InstallProblem problem)
    {
        Assert.Null(ReleaseChecks.FindDigest(Api(tag, digest, prerelease, asset), U.V("0.4.1"), ReleaseChecks.SetupAsset, out var refusal));
        Assert.Equal(problem, refusal.Problem);
    }

    [Fact]
    public void The_two_sources_must_agree_and_the_download_must_match()
    {
        Assert.True(ReleaseChecks.SourcesAgree(H, H, "a").Passed);
        Assert.Equal(InstallProblem.DigestMismatch, ReleaseChecks.SourcesAgree(H, new string('d', 64), "a").Problem);
        Assert.Equal(InstallProblem.HashMismatch, ReleaseChecks.HashMatches(new string('d', 64), H, "a").Problem);
        Assert.Equal(InstallProblem.NotNewer, ReleaseChecks.Newer(U.V("0.4.0"), U.V("0.4.0")).Problem);
        Assert.Equal(InstallProblem.NotNewer, ReleaseChecks.Newer(U.V("0.4.1"), null).Problem);
        Assert.True(ReleaseChecks.Newer(U.V("0.4.1"), U.V("0.4.0")).Passed);
    }

    [Fact]
    public void A_signed_tray_takes_only_a_setup_validly_signed_by_the_publisher()
    {
        var wrong = new SignatureInfo(SignatureStatus.Valid, "Someone Else", "valid");
        var broken = new SignatureInfo(SignatureStatus.Invalid, SignaturePolicy.Signer, "WinVerifyTrust 0x80096010");
        Assert.True(SignaturePolicy.Check(U.Ours, U.Ours).Passed);
        Assert.Equal(InstallProblem.Unsigned, SignaturePolicy.Check(U.Ours, U.Unsigned).Problem);
        Assert.Equal(InstallProblem.WrongSigner, SignaturePolicy.Check(U.Ours, wrong).Problem);
        Assert.Equal(InstallProblem.BadSignature, SignaturePolicy.Check(U.Ours, broken).Problem);
        // A tray with a broken signature counts as signed.
        Assert.Equal(InstallProblem.Unsigned, SignaturePolicy.Check(broken, U.Unsigned).Problem);
    }

    [Fact]
    public void An_unsigned_tray_also_takes_an_unsigned_setup_but_never_a_bad_or_foreign_signature()
    {
        Assert.True(SignaturePolicy.Check(U.Unsigned, U.Unsigned).Passed);
        Assert.True(SignaturePolicy.Check(U.Unsigned, U.Ours).Passed);
        Assert.Equal(InstallProblem.WrongSigner, SignaturePolicy.Check(U.Unsigned, new SignatureInfo(SignatureStatus.Valid, "Someone Else")).Problem);
        Assert.Equal(InstallProblem.BadSignature, SignaturePolicy.Check(U.Unsigned, new SignatureInfo(SignatureStatus.Invalid, null)).Problem);
    }
}

public class SignatureRulesTests
{
    /// <summary>A minimal PE32+ header whose security directory is (<paramref name="address"/>, <paramref name="size"/>).</summary>
    private static byte[] Pe(uint address, uint size, ushort magic = 0x20b, uint directories = 16)
    {
        var bytes = new byte[0x80 + 24 + 240];
        bytes[0] = (byte)'M';
        bytes[1] = (byte)'Z';
        BitConverter.GetBytes(0x80).CopyTo(bytes, 0x3C);
        "PE\0\0"u8.ToArray().CopyTo(bytes, 0x80);
        BitConverter.GetBytes((ushort)240).CopyTo(bytes, 0x80 + 20);
        var optional = 0x80 + 24;
        BitConverter.GetBytes(magic).CopyTo(bytes, optional);
        BitConverter.GetBytes(directories).CopyTo(bytes, optional + 108);
        BitConverter.GetBytes(address).CopyTo(bytes, optional + 112 + 4 * 8);
        BitConverter.GetBytes(size).CopyTo(bytes, optional + 112 + 4 * 8 + 4);
        return bytes;
    }

    private static bool Has(byte[] bytes) => SignatureRules.HasSecurityDirectory(new MemoryStream(bytes));

    [Fact]
    public void The_security_directory_says_whether_a_PE_file_carries_a_signature()
    {
        Assert.True(Has(Pe(0x1000, 0x2000)));
        Assert.False(Has(Pe(0, 0)));
        Assert.False(Has(Pe(0x1000, 0x2000, directories: 4)));
        Assert.False(Has(Pe(0x1000, 0x2000, magic: 0x999)));
        Assert.False(Has("not a PE file at all"u8.ToArray()));
        Assert.False(Has([]));
    }

    [Fact]
    public void Unsigned_needs_both_WinVerifyTrust_and_the_file_to_say_so()
    {
        const int none = SignatureRules.TrustENoSignature;
        Assert.Equal(SignatureStatus.Unsigned, SignatureRules.Classify(none, none, false, null).Status);
        Assert.Equal(SignatureStatus.Unsigned, SignatureRules.Classify(SignatureRules.TrustESubjectFormUnknown, 0, false, null).Status);
        Assert.Equal(SignatureStatus.Unsigned, SignatureRules.Classify(SignatureRules.TrustEProviderUnknown, 0, false, null).Status);
        // A signature WinVerifyTrust cannot use is Invalid: it counts as signed, and the strict rules apply.
        Assert.Equal(SignatureStatus.Invalid, SignatureRules.Classify(SignatureRules.TrustESubjectFormUnknown, 0, true, null).Status);
        Assert.Equal(SignatureStatus.Invalid, SignatureRules.Classify(none, none, false, SignaturePolicy.Signer).Status);
        Assert.True(SignaturePolicy.IsSigned(SignatureRules.Classify(SignatureRules.TrustEProviderUnknown, 0, true, null)));
        // TRUST_E_NOSIGNATURE with another last error: a signature is there but unreadable.
        Assert.Equal(SignatureStatus.Invalid, SignatureRules.Classify(none, 5, false, null).Status);
        Assert.Equal(SignatureStatus.Invalid, SignatureRules.Classify(unchecked((int)0x80096010), 0, true, "x").Status);
        Assert.Equal(new SignatureInfo(SignatureStatus.Valid, "AnJ Arch-Tech LLC", "valid"), SignatureRules.Classify(0, 0, true, "AnJ Arch-Tech LLC"));
    }
}

public sealed class UpdateCheckLoopTests
{
    private static readonly DateTimeOffset Start = new(2026, 12, 9, 8, 0, 0, TimeSpan.Zero);

    private static (ManualTimeProvider Time, UpdateCheckLoop Loop, List<(DateTimeOffset At, UpdateCheckTrigger Trigger)> Runs) Make(Func<bool> on)
    {
        var time = new ManualTimeProvider(Start);
        var runs = new List<(DateTimeOffset, UpdateCheckTrigger)>();
        var loop = new UpdateCheckLoop(time, on, (t, _) =>
        {
            lock (runs) runs.Add((time.GetUtcNow(), t));
            return Task.CompletedTask;
        }, () => TimeSpan.FromMinutes(7));
        return (time, loop, runs);
    }

    private static void Advance(ManualTimeProvider time, UpdateCheckLoop loop, TimeSpan by) =>
        time.Advance(by, () => loop.Running?.GetAwaiter().GetResult());

    [Fact]
    public void With_checks_on_it_runs_after_the_start_delay_then_every_24_hours()
    {
        var (time, loop, runs) = Make(() => true);
        loop.Start();
        Assert.Equal(Start.AddMinutes(7), loop.NextDueUtc);
        Advance(time, loop, TimeSpan.FromHours(48));
        Assert.Equal([Start.AddMinutes(7), Start.AddMinutes(7).AddHours(24)], runs.Select(r => r.At));
        Assert.All(runs, r => Assert.Equal(UpdateCheckTrigger.Automatic, r.Trigger));
        Assert.Equal(1, time.ArmedTimers);
    }

    [Fact]
    public async Task With_checks_off_nothing_runs_but_Check_now_still_does()
    {
        var asked = 0;
        var (time, loop, runs) = Make(() => { asked++; return false; });
        loop.Start();
        Advance(time, loop, TimeSpan.FromHours(48));
        Assert.Empty(runs);
        Assert.Equal(2, asked);
        await loop.CheckNowAsync();
        Assert.Equal(UpdateCheckTrigger.User, Assert.Single(runs).Trigger);
    }

    [Fact]
    public void The_start_delay_is_random_between_2_and_10_minutes()
    {
        for (var i = 0; i < 200; i++)
        {
            var d = UpdateCheckLoop.RandomFirstDelay();
            Assert.InRange(d, TimeSpan.FromMinutes(2), TimeSpan.FromMinutes(10));
        }
    }

    [Fact]
    public void A_slot_missed_in_sleep_runs_soon_after_waking()
    {
        var (time, loop, runs) = Make(() => true);
        loop.Start();
        Advance(time, loop, TimeSpan.FromMinutes(7));
        Assert.Single(runs);
        time.Sleep(TimeSpan.FromHours(30));
        loop.Resync();
        Assert.Equal(time.GetUtcNow().AddMinutes(7), loop.NextDueUtc);
        Advance(time, loop, TimeSpan.FromMinutes(7));
        Assert.Equal(2, runs.Count);
    }

    [Fact]
    public async Task Check_now_within_30_seconds_of_the_last_check_asks_nothing()
    {
        var time = new ManualTimeProvider(Start);
        var gate = new TaskCompletionSource();
        var runs = 0;
        using var loop = new UpdateCheckLoop(time, () => true, async (_, _) =>
        {
            Interlocked.Increment(ref runs);
            await gate.Task;
        });
        var first = loop.CheckNowAsync();
        Assert.Same(first, loop.CheckNowAsync());
        gate.SetResult();
        await first;
        await loop.CheckNowAsync();
        time.Advance(TimeSpan.FromSeconds(29));
        await loop.CheckNowAsync();
        Assert.Equal(1, runs);
        time.Advance(TimeSpan.FromSeconds(2));
        await loop.CheckNowAsync();
        Assert.Equal(2, runs);
    }
}

public sealed class UpdateStateTests : IDisposable
{
    private readonly string _dir = U.TempDir();

    public void Dispose() => Directory.Delete(_dir, recursive: true);

    [Fact]
    public void Each_new_version_is_announced_once_and_a_newer_one_again()
    {
        var state = new UpdateState { Latest = U.V("0.4.1") };
        Assert.True(state.ShouldAnnounce(U.V("0.4.0")));
        state.Notified = U.V("0.4.1");
        Assert.False(state.ShouldAnnounce(U.V("0.4.0")));
        state.Latest = U.V("0.4.2");
        Assert.True(state.ShouldAnnounce(U.V("0.4.0")));
        Assert.False(state.ShouldAnnounce(U.V("0.4.2")), "not newer than the tray");
        Assert.False(state.ShouldAnnounce(null), "a development build announces nothing");
    }

    [Fact]
    public void It_round_trips_and_a_damaged_file_is_an_empty_state()
    {
        var path = Path.Combine(_dir, "tray-updates.json");
        var at = new DateTimeOffset(2026, 12, 9, 9, 14, 2, TimeSpan.Zero);
        Assert.True(new UpdateState { LastCheckedUtc = at, Latest = U.V("0.4.1"), Notified = U.V("0.4.1") }.Write(path));
        var read = UpdateState.Read(path);
        Assert.Equal(at, read.LastCheckedUtc);
        Assert.Equal(U.V("0.4.1"), read.Latest);
        Assert.Equal(U.V("0.4.1"), read.Notified);
        Assert.Contains("\"v0.4.1\"", File.ReadAllText(path), StringComparison.Ordinal);

        File.WriteAllText(path, "{ not json");
        var log = new List<string>();
        var empty = UpdateState.Read(path, log.Add);
        Assert.Null(empty.Latest);
        Assert.Single(log);
    }
}

public class UpdateResultTests
{
    private static readonly DateTimeOffset Now = new(2026, 12, 9, 10, 0, 0, TimeSpan.Zero);

    private static string Json(string version = "0.4.1", string outcome = "Installed", DateTimeOffset? at = null) =>
        $$"""{"version":"{{version}}","outcome":"{{outcome}}","exitCode":0,"log":"C:\\x.log","problem":null,"atUtc":"{{(at ?? Now).ToString("O")}}"}""";

    [Fact]
    public void A_fresh_result_is_shown()
    {
        var result = UpdateResult.Accept(Json(), Now.AddMinutes(1));
        Assert.NotNull(result);
        Assert.Equal(UpdateOutcome.Installed, result.Outcome);
        Assert.Equal(@"C:\x.log", result.Log);
        Assert.True(result.IsInstalled);
    }

    [Fact]
    public void It_round_trips_by_outcome_name()
    {
        var result = new UpdateResult("0.4.1", UpdateOutcome.Refused, null, null, InstallProblem.WrongSigner, Now);
        var text = result.ToJson();
        Assert.Contains("\"Refused\"", text, StringComparison.Ordinal);
        Assert.Contains("\"WrongSigner\"", text, StringComparison.Ordinal);
        Assert.Equal(result, UpdateResult.Accept(text, Now));
    }

    [Theory]
    [InlineData("")]
    [InlineData("{ damaged")]
    [InlineData("[]")]
    [InlineData("""{"version":"0.4.1-rc1","outcome":"Installed","atUtc":"2026-12-09T10:00:00+00:00"}""")]
    [InlineData("""{"version":"0.4.1","outcome":"Exploded","atUtc":"2026-12-09T10:00:00+00:00"}""")]
    public void A_damaged_result_is_ignored(string text) => Assert.Null(UpdateResult.Accept(text, Now));

    [Fact]
    public void A_stale_or_future_result_is_ignored()
    {
        Assert.Null(UpdateResult.Accept(Json(at: Now.AddDays(-2)), Now));
        Assert.Null(UpdateResult.Accept(Json(at: Now.AddMinutes(10)), Now));
        Assert.NotNull(UpdateResult.Accept(Json(at: Now.AddMinutes(4)), Now));
        Assert.NotNull(UpdateResult.Accept(Json(at: Now.AddHours(-23)), Now));
    }

    [Fact]
    public void Setup_exit_codes_mean_what_docs_install_md_says()
    {
        Assert.Equal(UpdateOutcome.Installed, SetupExit.OutcomeOf(0));
        Assert.Equal(UpdateOutcome.Partial, SetupExit.OutcomeOf(9));
        Assert.Equal(UpdateOutcome.FilesInUse, SetupExit.OutcomeOf(7));
        Assert.Equal(UpdateOutcome.Failed, SetupExit.OutcomeOf(1));
        Assert.Equal(UpdateOutcome.Failed, SetupExit.OutcomeOf(2));
        Assert.Equal("/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=\"C:\\u\\setup.log\"", SetupExit.Arguments(@"C:\u\setup.log"));
        Assert.Throws<ArgumentException>(() => SetupExit.Arguments("a\" /DIR=\"x"));
    }

    [Fact]
    public void Every_outcome_and_problem_has_words()
    {
        foreach (var outcome in Enum.GetValues<UpdateOutcome>())
            Assert.Contains("0.4.1", UpdateText.Result(new UpdateResult("0.4.1", outcome, 3, "C:\\l.log", InstallProblem.HashMismatch, Now)), StringComparison.Ordinal);
        foreach (var problem in Enum.GetValues<InstallProblem>())
            Assert.False(string.IsNullOrWhiteSpace(UpdateText.Problem(problem)));
        foreach (var status in Enum.GetValues<UpdateStatus>())
            Assert.False(string.IsNullOrWhiteSpace(UpdateText.Status(status)));
        foreach (var net in Enum.GetValues<NetFailure>())
            Assert.False(string.IsNullOrWhiteSpace(UpdateText.Net(net, 503)));
        Assert.Equal(TrayStrings.UpdateNet_HttpStatus("503"), UpdateText.Net(NetFailure.HttpStatus, 503));
    }
}

public class UpdateRulesTests
{
    private static InstallRecord Record(string mode, string? app = @"C:\Users\me\AppData\Local\Programs\dos-win-mcp") =>
        new(mode, "0.4.0", null, 8765, app);

    [Theory]
    [InlineData("user", @"C:\Users\me\AppData\Local\Programs\dos-win-mcp\tray\dos-win-mcp-tray.exe", UpdateMethod.Setup)]
    [InlineData("USER", @"c:\users\ME\appdata\local\programs\dos-win-mcp\TRAY\dos-win-mcp-tray.exe", UpdateMethod.Setup)]
    [InlineData("user", "C:/Users/me/AppData/Local/Programs/dos-win-mcp/tray/dos-win-mcp-tray.exe", UpdateMethod.Setup)]
    [InlineData("quiet", @"C:\Users\me\AppData\Local\Programs\dos-win-mcp\tray\dos-win-mcp-tray.exe", UpdateMethod.ReleasePage)]
    [InlineData("user", @"C:\src\dos-win-mcp\tray\out\dos-win-mcp-tray.exe", UpdateMethod.ReleasePage)]
    [InlineData("user", @"C:\Users\me\AppData\Local\Programs\dos-win-mcp\tray\sub\dos-win-mcp-tray.exe", UpdateMethod.ReleasePage)]
    [InlineData("user", @"C:\Users\me\AppData\Local\Programs\dos-win-mcp\tray\..\x\dos-win-mcp-tray.exe", UpdateMethod.ReleasePage)]
    [InlineData("user", @"C:\Users\me\AppData\Local\Programs\dos-win-mcp-other\tray\dos-win-mcp-tray.exe", UpdateMethod.ReleasePage)]
    public void Update_is_offered_only_to_the_tray_a_user_mode_setup_installed(string mode, string exe, UpdateMethod method) =>
        Assert.Equal(method, UpdateRules.MethodFor(Record(mode), exe));

    [Fact]
    public void No_install_record_or_no_folder_means_the_release_page()
    {
        Assert.Equal(UpdateMethod.ReleasePage, UpdateRules.MethodFor(null, @"C:\x\tray\dos-win-mcp-tray.exe"));
        Assert.Equal(UpdateMethod.ReleasePage, UpdateRules.MethodFor(Record("user", app: null), @"C:\x\tray\dos-win-mcp-tray.exe"));
    }

    [Fact]
    public void The_install_record_names_its_folder()
    {
        var record = InstallRecord.Parse("""{"mode": "user", "version": "0.4.0", "app": "C:\\Programs\\dos-win-mcp", "port": 8765}""");
        Assert.Equal(@"C:\Programs\dos-win-mcp", record!.App);
    }

    [Fact]
    public void Up_to_date_needs_a_recent_successful_check()
    {
        var now = new DateTimeOffset(2026, 12, 9, 10, 0, 0, TimeSpan.Zero);
        var v040 = U.V("0.4.0");
        var v041 = U.V("0.4.1");
        Assert.Equal(UpdateStatus.UpToDate, UpdateRules.StatusOf(v040, v040, now.AddHours(-1), false, now));
        Assert.Equal(UpdateStatus.UpToDate, UpdateRules.StatusOf(v040, null, now.AddHours(-1), false, now));
        Assert.Equal(UpdateStatus.NotCheckedRecently, UpdateRules.StatusOf(v040, v040, now.AddHours(-26), false, now));
        Assert.Equal(UpdateStatus.CouldNotCheck, UpdateRules.StatusOf(v040, v040, now.AddHours(-1), true, now));
        Assert.Equal(UpdateStatus.NotChecked, UpdateRules.StatusOf(v040, null, null, false, now));
        Assert.Equal(UpdateStatus.Available, UpdateRules.StatusOf(v040, v041, now.AddDays(-5), true, now));
        Assert.Equal(UpdateStatus.DevBuild, UpdateRules.StatusOf(null, v041, now, false, now));
    }

    [Fact]
    public void The_agents_to_quit_leave_out_OpenCode_and_direct_callers()
    {
        var sessions = new List<SessionInfo>
        {
            new("claude-ai", "1", 1, 1, 10), new("local-agent-mode-dos-win-mcp", "1", 1, 1, 9),
            new("opencode", "1", 1, 1, 8), new("unknown", "", 1, 1, 7), new("codex-mcp-client", "1", 1, 1, 6),
        };
        Assert.Equal(["Claude Desktop", "Codex"], UpdateRules.AgentsToQuit(sessions));
        Assert.Empty(UpdateRules.AgentsToQuit(null));
    }
}

public sealed class VerifiedDownloadTests : IDisposable
{
    private readonly string _dir = U.TempDir();
    private readonly List<string> _log = [];

    public void Dispose() => Directory.Delete(_dir, recursive: true);

    private async Task<(VerifyResult Result, ScriptedHandler Handler)> Run(FakeRelease release, SignatureInfo tray, SignatureInfo setup,
        string installed = "0.4.0", UpdateSource? source = null, Func<HttpRequestMessage, HttpResponseMessage>? answer = null)
    {
        var handler = new ScriptedHandler(answer ?? release.Answer);
        using var client = new HttpClient(handler);
        var download = new VerifiedDownload(client, source ?? UpdateSource.GitHubReleases, new FakeAuthenticode(setup), tray,
            Path.Combine(_dir, "cache"), _log.Add);
        return (await download.RunAsync(release.Version, U.V(installed), CancellationToken.None), handler);
    }

    [Fact]
    public async Task A_setup_that_passes_every_check_is_kept_with_its_record()
    {
        var release = new FakeRelease("0.4.1");
        var (result, handler) = await Run(release, U.Ours, U.Ours);
        Assert.True(result.Ok, result.Detail);
        Assert.Equal(Path.Combine(_dir, "cache", "0.4.1", "dos-win-mcp-setup.exe"), result.Setup!.Path);
        Assert.Equal(release.Setup, File.ReadAllBytes(result.Setup.Path));
        Assert.NotNull(UpdateCache.ReadVerified(result.Setup.Path));
        Assert.Equal(
            ["https://github.com/jedbjorn/dos-win-mcp/releases/download/v0.4.1/SHA256SUMS.txt",
             "https://api.github.com/repos/jedbjorn/dos-win-mcp/releases/tags/v0.4.1",
             "https://github.com/jedbjorn/dos-win-mcp/releases/download/v0.4.1/dos-win-mcp-setup.exe",
             "https://release-assets.githubusercontent.com/github-production-release-asset/1?sig=x"],
            handler.Requests.Select(r => r.Uri.AbsoluteUri));
        Assert.Contains("application/vnd.github+json", handler.Requests[1].Accept, StringComparison.Ordinal);
        Assert.DoesNotContain(_log, l => l.Contains("sig=x", StringComparison.Ordinal));
    }

    [Fact]
    public async Task A_redirect_off_the_allowlist_is_refused()
    {
        var release = new FakeRelease("0.4.1") { SetupRedirect = "https://evil.example/setup.exe" };
        var (result, handler) = await Run(release, U.Ours, U.Ours);
        Assert.Equal(InstallProblem.RedirectNotAllowed, result.Problem);
        Assert.DoesNotContain(handler.Requests, r => r.Uri.Host == "evil.example");
        Assert.False(File.Exists(Path.Combine(_dir, "cache", "0.4.1", "dos-win-mcp-setup.exe")));
    }

    [Fact]
    public async Task A_redirect_back_to_github_is_refused()
    {
        var release = new FakeRelease("0.4.1") { SetupRedirect = "https://github.com/elsewhere/setup.exe" };
        var (result, _) = await Run(release, U.Ours, U.Ours);
        Assert.Equal(InstallProblem.RedirectNotAllowed, result.Problem);
    }

    [Fact]
    public async Task Sources_that_disagree_stop_it_before_the_download()
    {
        var release = new FakeRelease("0.4.1") { DigestHash = new string('d', 64) };
        var (result, handler) = await Run(release, U.Ours, U.Ours);
        Assert.Equal(InstallProblem.DigestMismatch, result.Problem);
        Assert.DoesNotContain(handler.Requests, r => r.Uri.AbsolutePath.EndsWith(".exe", StringComparison.Ordinal));
    }

    [Fact]
    public async Task A_download_that_does_not_match_is_deleted()
    {
        var release = new FakeRelease("0.4.1");
        release.Setup = Encoding.UTF8.GetBytes("tampered");
        var (result, _) = await Run(release, U.Ours, U.Ours);
        Assert.Equal(InstallProblem.HashMismatch, result.Problem);
        Assert.Empty(Directory.EnumerateFiles(Path.Combine(_dir, "cache", "0.4.1")));
    }

    [Fact]
    public async Task A_signed_tray_refuses_an_unsigned_setup_and_deletes_it()
    {
        var (result, _) = await Run(new FakeRelease("0.4.1"), U.Ours, U.Unsigned);
        Assert.Equal(InstallProblem.Unsigned, result.Problem);
        Assert.False(File.Exists(Path.Combine(_dir, "cache", "0.4.1", "dos-win-mcp-setup.exe")));
        Assert.False(File.Exists(Path.Combine(_dir, "cache", "0.4.1", UpdateCache.VerifiedFileName)));
    }

    [Fact]
    public async Task An_unsigned_tray_takes_an_unsigned_setup()
    {
        var (result, _) = await Run(new FakeRelease("0.4.1"), U.Unsigned, U.Unsigned);
        Assert.True(result.Ok, result.Detail);
    }

    [Fact]
    public async Task A_version_that_is_not_newer_makes_no_request()
    {
        var (result, handler) = await Run(new FakeRelease("0.4.0"), U.Ours, U.Ours, installed: "0.4.0");
        Assert.Equal(InstallProblem.NotNewer, result.Problem);
        Assert.Empty(handler.Requests);
    }

    [Fact]
    public async Task A_release_with_no_sums_file_is_refused()
    {
        var release = new FakeRelease("0.4.1");
        var (result, _) = await Run(release, U.Ours, U.Ours, answer: r =>
            r.RequestUri!.AbsolutePath.EndsWith("SHA256SUMS.txt", StringComparison.Ordinal) ? new HttpResponseMessage(HttpStatusCode.NotFound) : release.Answer(r));
        Assert.Equal(InstallProblem.SumsMissing, result.Problem);
    }

    [Fact]
    public async Task The_test_hook_fetches_everything_from_its_base()
    {
        var release = new FakeRelease("0.4.1") { SetupRedirect = null };
        var source = UpdateSource.TryTestBase("http://127.0.0.1:8080/qa", out _)!;
        var (result, handler) = await Run(release, U.Unsigned, U.Unsigned, source: source);
        Assert.True(result.Ok, result.Detail);
        Assert.All(handler.Requests, r => Assert.StartsWith("http://127.0.0.1:8080/qa/", r.Uri.AbsoluteUri, StringComparison.Ordinal));
    }
}

/// <summary>The updater's Windows, faked: what it was asked, in order.</summary>
internal sealed class FakeUpdaterHost : IUpdaterHost
{
    public List<string> Calls { get; } = [];

    public int? ExitCode { get; set; } = 0;

    public Action<string>? DuringSetup { get; set; }

    public bool ClaimHeld { get; set; } = true;

    public bool WaitForTrayExit(int pid, TimeSpan timeout)
    {
        Calls.Add("wait " + pid);
        return true;
    }

    public ITrayInstanceClaim ClaimTrayInstance(TimeSpan timeout)
    {
        Calls.Add("claim");
        return new Claim(this);
    }

    public Task<int?> RunSetupAsync(string setupPath, string arguments, TimeSpan timeout)
    {
        Calls.Add("setup " + arguments);
        DuringSetup?.Invoke(setupPath);
        return Task.FromResult(ExitCode);
    }

    public bool StartTray()
    {
        Calls.Add("start tray");
        return true;
    }

    private sealed class Claim(FakeUpdaterHost host) : ITrayInstanceClaim
    {
        public bool Held => host.ClaimHeld;

        public ClaimRelease Release()
        {
            host.Calls.Add("release");
            return host.ClaimHeld ? ClaimRelease.Released : ClaimRelease.NotHeld;
        }

        public void Dispose()
        {
        }
    }
}

public sealed class SelfUpdateApplyTests : IDisposable
{
    private static readonly DateTimeOffset Now = new(2026, 12, 9, 10, 0, 0, TimeSpan.Zero);
    private readonly string _dir = U.TempDir();
    private readonly UpdatePaths _paths;
    private readonly List<string> _log = [];

    public SelfUpdateApplyTests() => _paths = new UpdatePaths(Path.Combine(_dir, "updates"));

    public void Dispose() => Directory.Delete(_dir, recursive: true);

    private string Verified(string version = "0.4.1", byte[]? bytes = null)
    {
        bytes ??= Encoding.UTF8.GetBytes("setup " + version);
        var dir = Path.Combine(_paths.CacheRoot, version);
        Directory.CreateDirectory(dir);
        var path = Path.Combine(dir, ReleaseChecks.SetupAsset);
        File.WriteAllBytes(path, bytes);
        UpdateCache.WriteVerified(path, new VerifiedRecord(version, ReleaseChecks.SetupAsset, U.Sha(bytes), Now));
        return path;
    }

    private Task<int> Run(string setup, FakeUpdaterHost host, SignatureInfo? self = null, SignatureInfo? setupSignature = null) =>
        SelfUpdateApply.RunAsync(setup, 4242, _paths, new FakeAuthenticode(setupSignature ?? U.Ours), self ?? U.Ours, host,
            new ManualTimeProvider(Now), _log.Add);

    private UpdateResult? Result() =>
        File.Exists(_paths.ResultFile) ? UpdateResult.Accept(File.ReadAllText(_paths.ResultFile), Now) : null;

    [Fact]
    public async Task It_waits_holds_the_mutex_runs_setup_records_and_starts_the_tray_last()
    {
        var host = new FakeUpdaterHost();
        Assert.Equal(SelfUpdateApply.Installed, await Run(Verified(), host));
        Assert.Equal("wait 4242", host.Calls[0]);
        Assert.Equal("claim", host.Calls[1]);
        Assert.StartsWith("setup /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG=\"", host.Calls[2], StringComparison.Ordinal);
        Assert.Contains(Path.Combine(_paths.LogsDir, "setup-0.4.1-"), host.Calls[2], StringComparison.Ordinal);
        Assert.Equal(["release", "start tray"], host.Calls.Skip(3));
        var result = Result()!;
        Assert.Equal(UpdateOutcome.Installed, result.Outcome);
        Assert.Equal(0, result.ExitCode);
        Assert.Equal("0.4.1", result.Version);
    }

    [Theory]
    [InlineData(7, UpdateOutcome.FilesInUse, SelfUpdateApply.InstallFailed)]
    [InlineData(9, UpdateOutcome.Partial, SelfUpdateApply.Installed)]
    [InlineData(1, UpdateOutcome.Failed, SelfUpdateApply.InstallFailed)]
    public async Task Setup_exit_codes_are_recorded_by_meaning(int code, UpdateOutcome outcome, int exit)
    {
        var host = new FakeUpdaterHost { ExitCode = code };
        Assert.Equal(exit, await Run(Verified(), host));
        Assert.Equal(outcome, Result()!.Outcome);
        Assert.Equal(code, Result()!.ExitCode);
        Assert.Equal("start tray", host.Calls[^1]);
    }

    [Fact]
    public async Task A_setup_that_never_finishes_is_reported()
    {
        var host = new FakeUpdaterHost { ExitCode = null };
        Assert.Equal(SelfUpdateApply.InstallFailed, await Run(Verified(), host));
        Assert.Equal(UpdateOutcome.TimedOut, Result()!.Outcome);
    }

    [Fact]
    public async Task A_setup_changed_after_it_was_verified_never_runs()
    {
        var path = Verified();
        File.WriteAllText(path, "changed");
        var host = new FakeUpdaterHost();
        Assert.Equal(SelfUpdateApply.Refused, await Run(path, host));
        Assert.DoesNotContain(host.Calls, c => c.StartsWith("setup", StringComparison.Ordinal));
        Assert.Equal(UpdateOutcome.Refused, Result()!.Outcome);
        Assert.Equal(InstallProblem.HashMismatch, Result()!.Problem);
        Assert.Equal("start tray", host.Calls[^1]);
        Assert.Equal("wait 4242", host.Calls[0]);
    }

    [Fact]
    public async Task A_setup_outside_the_cache_never_runs()
    {
        var elsewhere = Path.Combine(_dir, "dos-win-mcp-setup.exe");
        File.WriteAllText(elsewhere, "x");
        var host = new FakeUpdaterHost();
        Assert.Equal(SelfUpdateApply.Refused, await Run(elsewhere, host));
        Assert.DoesNotContain(host.Calls, c => c.StartsWith("setup", StringComparison.Ordinal));
        // A refusal waits for the old tray before it starts the installed one.
        Assert.Equal(["wait 4242", "start tray"], host.Calls);
    }

    [Fact]
    public async Task A_setup_in_another_versions_folder_never_runs()
    {
        var path = Verified("0.4.1");
        var moved = Path.Combine(_paths.CacheRoot, "0.9.0", ReleaseChecks.SetupAsset);
        Directory.CreateDirectory(Path.GetDirectoryName(moved)!);
        File.Copy(path, moved);
        File.Copy(Path.Combine(Path.GetDirectoryName(path)!, UpdateCache.VerifiedFileName),
                  Path.Combine(Path.GetDirectoryName(moved)!, UpdateCache.VerifiedFileName));
        var host = new FakeUpdaterHost();
        Assert.Equal(SelfUpdateApply.Refused, await Run(moved, host));
        Assert.DoesNotContain(host.Calls, c => c.StartsWith("setup", StringComparison.Ordinal));
    }

    [Fact]
    public async Task The_updater_checks_the_signature_again()
    {
        var host = new FakeUpdaterHost();
        Assert.Equal(SelfUpdateApply.Refused, await Run(Verified(), host, self: U.Ours, setupSignature: U.Unsigned));
        Assert.Equal(InstallProblem.Unsigned, Result()!.Problem);
        Assert.Equal(["wait 4242", "start tray"], host.Calls);
    }

    [Fact]
    public async Task A_claim_that_never_got_the_mutex_still_defers_to_the_running_tray()
    {
        var host = new FakeUpdaterHost { ClaimHeld = false };
        Assert.Equal(SelfUpdateApply.Installed, await Run(Verified(), host));
        Assert.Equal(["release", "start tray"], host.Calls.Skip(3));
    }

    [Fact]
    public void Clean_up_keeps_only_the_newest_setup_logs()
    {
        Directory.CreateDirectory(_paths.LogsDir);
        for (var i = 0; i < 8; i++)
        {
            var log = Path.Combine(_paths.LogsDir, $"setup-0.4.{i}-20261209-09000{i}.log");
            File.WriteAllText(log, "log");
            File.SetLastWriteTimeUtc(log, Now.UtcDateTime.AddMinutes(i));
        }
        File.WriteAllText(Path.Combine(_paths.LogsDir, "other.txt"), "kept");
        UpdateCache.CleanUp(_paths, U.V("0.4.1"));
        var left = Directory.EnumerateFiles(_paths.LogsDir).Select(Path.GetFileName).Order(StringComparer.Ordinal).ToList();
        Assert.Equal(UpdateCache.KeepSetupLogs + 1, left.Count);
        Assert.Contains("other.txt", left);
        Assert.Contains("setup-0.4.7-20261209-090007.log", left);
        Assert.DoesNotContain("setup-0.4.2-20261209-090002.log", left);
    }

    [Fact]
    public void Clean_up_removes_the_updater_and_old_downloads_and_keeps_a_newer_one()
    {
        Directory.CreateDirectory(Path.Combine(_paths.UpdaterDir, "x"));
        Verified("0.4.0");
        Verified("0.4.1");
        Verified("0.5.0");
        var removed = UpdateCache.CleanUp(_paths, U.V("0.4.1"));
        Assert.Equal(3, removed.Count);
        Assert.False(Directory.Exists(_paths.UpdaterDir));
        Assert.Equal(["0.5.0"], Directory.EnumerateDirectories(_paths.CacheRoot).Select(Path.GetFileName));
    }
}

internal sealed class FakeSelfUpdater : ISelfUpdater
{
    public List<string> Started { get; } = [];

    public string? Refusal { get; set; }

    public string? Start(string setupPath)
    {
        Started.Add(setupPath);
        return Refusal;
    }
}

public sealed class UpdateServiceTests : IDisposable
{
    private static readonly DateTimeOffset Start = new(2026, 12, 9, 8, 0, 0, TimeSpan.Zero);
    private readonly string _dir = U.TempDir();
    private readonly ManualTimeProvider _time = new(Start);
    private readonly FakeSelfUpdater _self = new();
    private readonly List<string> _log = [];
    private readonly List<ReleaseVersion> _quit = [];
    private UpdatePaths Paths => new(Path.Combine(_dir, "updates"));
    private string StatePath => Path.Combine(_dir, "tray-updates.json");

    public void Dispose() => Directory.Delete(_dir, recursive: true);

    private UpdateService Make(ScriptedHandler handler, UpdateMethod method = UpdateMethod.Setup, string installed = "0.4.0", bool on = true,
                               SignatureInfo? tray = null) =>
        new(new HttpClient(handler), () => tray ?? U.Ours, null, new FakeAuthenticode(U.Ours), _self, Paths, StatePath,
            ReleaseVersion.TryParseInstalled(installed), method, () => on, on, _time, a => a(), _log.Add, _quit.Add,
            () => TimeSpan.FromMinutes(7));

    [Fact]
    public async Task A_check_records_the_latest_and_announces_it_once()
    {
        var release = new FakeRelease("0.4.1");
        var announced = new List<ReleaseVersion>();
        using (var service = Make(new ScriptedHandler(release.Answer)))
        {
            service.NewVersionFound += (_, v) => announced.Add(v);
            await service.CheckNowAsync();
            Assert.Equal([U.V("0.4.1")], announced);
            var now = service.Current;
            Assert.Equal(U.V("0.4.1"), now.Latest);
            Assert.Equal(Start, now.LastCheckedUtc);
            Assert.True(now.CanUpdate);
            Assert.Equal(UpdateStatus.Available, now.StatusAt(Start));

            // Not shown (the icon was not there): offered again at the next check.
            _time.Advance(TimeSpan.FromMinutes(1));
            await service.CheckNowAsync();
            Assert.Equal(2, announced.Count);
            service.MarkAnnounced(U.V("0.4.1"));
            _time.Advance(TimeSpan.FromMinutes(1));
            await service.CheckNowAsync();
            Assert.Equal(2, announced.Count);
        }
        // Remembered across restarts.
        using var again = Make(new ScriptedHandler(release.Answer));
        again.NewVersionFound += (_, v) => announced.Add(v);
        Assert.Equal(U.V("0.4.1"), again.Current.Latest);
        await again.CheckNowAsync();
        Assert.Equal(2, announced.Count);
    }

    [Fact]
    public async Task A_failed_check_never_moves_last_checked_nor_says_up_to_date()
    {
        var fail = false;
        var release = new FakeRelease("0.4.0");
        using var service = Make(new ScriptedHandler(r => fail ? throw new HttpRequestException("offline") : release.Answer(r)));
        await service.CheckNowAsync();
        Assert.Equal(UpdateStatus.UpToDate, service.Current.StatusAt(Start));

        fail = true;
        _time.Advance(TimeSpan.FromHours(2));
        await service.CheckNowAsync();
        var now = service.Current;
        Assert.Equal(Start, now.LastCheckedUtc);
        Assert.True(now.LastCheckFailed);
        Assert.Equal(UpdateStatus.CouldNotCheck, now.StatusAt(_time.GetUtcNow()));
        Assert.Equal(NetFailure.Offline, now.Failure!.Failure);

        // Logged once until it works again.
        _time.Advance(TimeSpan.FromMinutes(1));
        await service.CheckNowAsync();
        Assert.Single(_log, l => l.Contains("couldn't check", StringComparison.Ordinal));
    }

    [Fact]
    public async Task A_failed_check_is_remembered_when_the_tray_starts_again()
    {
        var fail = false;
        var release = new FakeRelease("0.4.0");
        var handler = new ScriptedHandler(r => fail ? throw new HttpRequestException("offline") : release.Answer(r));
        using (var service = Make(handler))
        {
            await service.CheckNowAsync();
            fail = true;
            _time.Advance(TimeSpan.FromHours(2));
            await service.CheckNowAsync();
        }
        using (var restarted = Make(handler))
        {
            var now = restarted.Current;
            Assert.Equal(Start, now.LastCheckedUtc);
            Assert.True(now.LastCheckFailed);
            Assert.Equal(NetFailure.Offline, now.Failure!.Failure);
            Assert.Equal(UpdateStatus.CouldNotCheck, now.StatusAt(_time.GetUtcNow()));

            fail = false;
            _time.Advance(TimeSpan.FromHours(1));
            await restarted.CheckNowAsync();
            Assert.Equal(UpdateStatus.UpToDate, restarted.Current.StatusAt(_time.GetUtcNow()));
        }
        using var again = Make(handler);
        Assert.False(again.Current.LastCheckFailed);
        Assert.Equal(UpdateStatus.UpToDate, again.Current.StatusAt(_time.GetUtcNow()));
    }

    [Fact]
    public void With_checks_off_nothing_is_sent_in_48_hours()
    {
        var handler = new ScriptedHandler(new FakeRelease("0.4.1").Answer);
        using var service = Make(handler, on: false);
        service.Start();
        _time.Advance(TimeSpan.FromHours(48), () => service.Loop.Running?.GetAwaiter().GetResult());
        Assert.Empty(handler.Requests);
        Assert.False(service.Current.AutomaticChecks);
    }

    [Fact]
    public async Task Update_downloads_checks_and_hands_over_then_quits()
    {
        var release = new FakeRelease("0.4.1");
        using var service = Make(new ScriptedHandler(release.Answer));
        await service.CheckNowAsync();
        await service.InstallAsync();
        var started = Assert.Single(_self.Started);
        Assert.Equal(Path.Combine(Paths.CacheRoot, "0.4.1", "dos-win-mcp-setup.exe"), started);
        Assert.Equal([U.V("0.4.1")], _quit);
        Assert.Equal(InstallPhase.HandingOff, service.Current.Install.Phase);
    }

    [Fact]
    public async Task A_refused_download_is_shown_and_nothing_starts()
    {
        var release = new FakeRelease("0.4.1") { DigestHash = new string('d', 64) };
        using var service = Make(new ScriptedHandler(release.Answer));
        await service.CheckNowAsync();
        await service.InstallAsync();
        Assert.Empty(_self.Started);
        Assert.Empty(_quit);
        Assert.Equal(InstallPhase.Refused, service.Current.Install.Phase);
        Assert.Equal(InstallProblem.DigestMismatch, service.Current.Install.Problem);
        Assert.True(service.Current.CanUpdate, "the user may try again");
    }

    [Fact]
    public async Task A_tray_that_setup_did_not_install_never_downloads()
    {
        var handler = new ScriptedHandler(new FakeRelease("0.4.1").Answer);
        using var service = Make(handler, method: UpdateMethod.ReleasePage);
        await service.CheckNowAsync();
        Assert.True(service.Current.UpdateAvailable);
        Assert.False(service.Current.CanUpdate);
        await service.InstallAsync();
        Assert.Single(handler.Requests);
        Assert.Empty(_self.Started);
    }

    [Fact]
    public async Task A_development_build_compares_nothing_and_installs_nothing()
    {
        using var service = Make(new ScriptedHandler(new FakeRelease("0.4.1").Answer), installed: "0.0.0-dev");
        var announced = 0;
        service.NewVersionFound += (_, _) => announced++;
        await service.CheckNowAsync();
        Assert.Equal(0, announced);
        Assert.False(service.Current.CanUpdate);
        Assert.Equal(UpdateStatus.DevBuild, service.Current.StatusAt(Start));
    }

    [Fact]
    public void The_updaters_result_is_read_once_and_removed()
    {
        Directory.CreateDirectory(Paths.UpdatesDir);
        File.WriteAllText(Paths.ResultFile, new UpdateResult("0.4.1", UpdateOutcome.Installed, 0, "C:\\l.log", null, Start).ToJson());
        using var service = Make(new ScriptedHandler(_ => new HttpResponseMessage(HttpStatusCode.NotFound)), installed: "0.4.1");
        Assert.Equal(UpdateOutcome.Installed, service.Current.Result!.Outcome);
        Assert.True(service.HasUnpresentedResult);
        Assert.False(File.Exists(Paths.ResultFile));
        service.MarkResultPresented();
        Assert.False(service.HasUnpresentedResult);
        Assert.NotNull(service.Current.Result);
    }

    [Fact]
    public void A_stale_result_is_removed_and_not_shown()
    {
        Directory.CreateDirectory(Paths.UpdatesDir);
        File.WriteAllText(Paths.ResultFile, new UpdateResult("0.4.1", UpdateOutcome.Installed, 0, null, null, Start.AddDays(-3)).ToJson());
        using var service = Make(new ScriptedHandler(_ => new HttpResponseMessage(HttpStatusCode.NotFound)));
        Assert.Null(service.Current.Result);
        Assert.False(File.Exists(Paths.ResultFile));
    }
}

public class UpdateSettingsTests
{
    [Fact]
    public void Automatic_checks_are_on_unless_switched_off()
    {
        Assert.True(TraySettings.Parse("{}").CheckForUpdates);
        Assert.True(TraySettings.Parse("""{"check_for_updates": true}""").CheckForUpdates);
        var off = TraySettings.Parse("""{"check_for_updates": false}""");
        Assert.False(off.CheckForUpdates);
        Assert.False(TraySettings.Parse(off.ToJson()).CheckForUpdates);
    }

    [Fact]
    public void The_test_hook_keeps_its_own_update_state()
    {
        Assert.Equal(TrayPaths.UpdateStateFile, TrayPaths.UpdateStateFileFor(null));
        Assert.Equal(TrayPaths.UpdateStateFile, TrayPaths.UpdateStateFileFor(" "));
        Assert.Equal(TrayPaths.UpdateTestStateFile, TrayPaths.UpdateStateFileFor("http://127.0.0.1:8780"));
        Assert.NotEqual(TrayPaths.UpdateStateFile, TrayPaths.UpdateTestStateFile);
    }

    [Fact]
    public void The_updater_arguments_parse()
    {
        var args = TrayArguments.Parse(["--apply", @"C:\u\cache\0.4.1\dos-win-mcp-setup.exe", "--wait-pid", "4242"]);
        Assert.True(args.IsApply);
        Assert.Equal(@"C:\u\cache\0.4.1\dos-win-mcp-setup.exe", args.ApplySetup);
        Assert.Equal(4242, args.WaitPid);
        Assert.Empty(args.Unknown);
        Assert.False(TrayArguments.Parse(["--startup"]).IsApply);
        Assert.Null(TrayArguments.Parse(["--wait-pid", "-1"]).WaitPid);
        Assert.False(TrayArguments.Parse(["--apply"]).IsApply);
    }

    [Fact]
    public void The_menu_offers_Check_for_updates_whatever_the_service_does()
    {
        foreach (var state in new[] { DisplayState.Stopped, DisplayState.Running })
        {
            var e = TrayMenuModel.Entries(state, live: false, paused: false, callInProgress: false, busy: true);
            Assert.True(e.Single(x => x.Command == TrayMenuCommand.CheckForUpdates).Enabled);
        }
    }
}
