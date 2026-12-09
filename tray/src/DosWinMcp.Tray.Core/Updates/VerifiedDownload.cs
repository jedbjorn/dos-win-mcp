// Adapted from rst-c src/RST.Core/Updates/VerifiedDownload.cs, same owner.
// Changes: one asset (dos-win-mcp-setup.exe) from one repository, through an UpdateSource (GitHub, or the test hook's
// base); check 4 is the setup's Authenticode signature (SignaturePolicy) instead of an MSI's Property table; no
// Recheck (nothing is reinstalled from the cache).
//
// Download the release's setup and prove it. Every request is BUILT by the source from the fixed repo, the
// full-release tag and the file name, and sent through the tray's one HttpClient, which never follows redirects:
//
//   0. check 4 first (newer than the running tray): no request at all otherwise
//   1. GET  <github>/jedbjorn/dos-win-mcp/releases/download/<tag>/SHA256SUMS.txt   redirects followed only to the
//                                                                                release-asset hosts; 64 KB at most
//   2. GET  <api>/repos/jedbjorn/dos-win-mcp/releases/tags/<tag>                   no redirect; 4 MB at most; the
//      asset's digest. The sums line and the digest must agree before anything is downloaded
//   3. GET  <github>/jedbjorn/dos-win-mcp/releases/download/<tag>/dos-win-mcp-setup.exe   redirects as in 1; 512 MB
//      at most; hashed while it streams into updates\cache\<version>\dos-win-mcp-setup.exe.download, then moved into
//      place when the hash is the one both sources gave
//   4. its Authenticode signature (IAuthenticode, SignaturePolicy) against the running tray's
//
// Only then is verified.json written beside it. Anything else is a refusal with a logged reason, the file is deleted,
// and setup never runs. Nothing here throws.

using System.Net;
using System.Security.Cryptography;
using System.Text;

namespace DosWinMcp.Tray.Updates;

/// <summary>A setup in the cache that passed every check.</summary>
public sealed record VerifiedSetup(ReleaseVersion Version, string Path, string Sha256)
{
    public VerifiedRecord Record(DateTimeOffset at) => new(Version.ToString(), ReleaseChecks.SetupAsset, Sha256, at);
}

/// <summary>The outcome: the verified setup, or the refusal (with a detail for the log only).</summary>
public sealed record VerifyResult(VerifiedSetup? Setup, InstallProblem Problem, string Detail, NetFailure? Net = null, int? Status = null)
{
    public bool Ok => Setup is not null;

    public static VerifyResult Refused(CheckResult check) => new(null, check.Problem, check.Detail);
}

public sealed class VerifiedDownload
{
    /// <summary>The largest setup the tray downloads.</summary>
    public const long MaxSetupBytes = 512L * 1024 * 1024;

    /// <summary>The largest API answer read (a release's JSON, notes included).</summary>
    public const int MaxApiBytes = 4 * 1024 * 1024;

    public const int MaxRedirects = 5;

    /// <summary>How long SHA256SUMS.txt or the API call may take.</summary>
    public static readonly TimeSpan SmallRequestTimeout = TimeSpan.FromSeconds(30);

    /// <summary>How long the setup download may take in all.</summary>
    public static readonly TimeSpan DownloadTimeout = TimeSpan.FromMinutes(15);

    private readonly HttpClient _http;
    private readonly UpdateSource _source;
    private readonly IAuthenticode _authenticode;
    private readonly SignatureInfo _tray;
    private readonly string _cacheRoot;
    private readonly Action<string> _log;
    private readonly TimeProvider _time;

    /// <param name="http">The tray's client: its handler must not follow redirects (TrayHttp).</param>
    /// <param name="source">GitHub, or the test hook's base.</param>
    /// <param name="authenticode">Reads the setup's signature.</param>
    /// <param name="tray">The running tray's own signature: it decides what the setup's must be.</param>
    /// <param name="cacheRoot">updates\cache.</param>
    public VerifiedDownload(HttpClient http, UpdateSource source, IAuthenticode authenticode, SignatureInfo tray, string cacheRoot,
                            Action<string>? log = null, TimeProvider? time = null)
    {
        _http = http ?? throw new ArgumentNullException(nameof(http));
        _source = source ?? throw new ArgumentNullException(nameof(source));
        _authenticode = authenticode ?? throw new ArgumentNullException(nameof(authenticode));
        _tray = tray ?? throw new ArgumentNullException(nameof(tray));
        _cacheRoot = cacheRoot ?? throw new ArgumentNullException(nameof(cacheRoot));
        _log = log ?? (_ => { });
        _time = time ?? TimeProvider.System;
    }

    /// <summary>Downloads <paramref name="version"/>'s setup and checks it all four ways against the running <paramref name="installed"/>. Never throws.</summary>
    public async Task<VerifyResult> RunAsync(ReleaseVersion version, ReleaseVersion? installed, CancellationToken cancel)
    {
        var result = await RunCoreAsync(version, installed, cancel).ConfigureAwait(false);
        if (result.Ok)
            _log($"verified dos-win-mcp {version}: {ReleaseChecks.SetupAsset} sha256 {result.Setup!.Sha256} (SHA256SUMS.txt and GitHub's digest agree; signature accepted)");
        else _log($"refused dos-win-mcp {version}: {result.Problem}: {result.Detail}");
        return result;
    }

    private async Task<VerifyResult> RunCoreAsync(ReleaseVersion version, ReleaseVersion? installed, CancellationToken cancel)
    {
        var newer = ReleaseChecks.Newer(version, installed);
        if (!newer.Passed) return VerifyResult.Refused(newer);

        var asset = ReleaseChecks.SetupAsset;
        var sumsUri = _source.DownloadUri(version, ReleaseChecks.SumsFileName);
        var apiUri = _source.ReleaseApiUri(version);
        var assetUri = _source.DownloadUri(version, asset);
        // What this update fetches, and from which release. The URLs are the ones built above (no query string, no
        // token); a redirect's signed URL is never logged.
        _log($"download: dos-win-mcp {version} (release {version.Tag}) from {_source}: {assetUri.GetLeftPart(UriPartial.Path)}, "
             + $"checksums {sumsUri.GetLeftPart(UriPartial.Path)}");

        // 1. SHA256SUMS.txt, from the same release.
        var sums = await FetchTextAsync(sumsUri, UpdateHostUse.Download, Sha256Sums.MaxLength, api: false, cancel).ConfigureAwait(false);
        if (sums.Failure is { } sumsFailure)
            return sumsFailure with { Problem = sums.Status == 404 ? InstallProblem.SumsMissing : sumsFailure.Problem };
        var parsed = Sha256Sums.TryParse(sums.Text, out var sumsError);
        if (parsed is null) return VerifyResult.Refused(new CheckResult(InstallProblem.SumsUnreadable, "SHA256SUMS.txt: " + sumsError));
        if (parsed.HashOf(asset) is not { } listed)
            return VerifyResult.Refused(new CheckResult(InstallProblem.NotInSums, $"SHA256SUMS.txt has no line for {asset}"));

        // 2. GitHub's own digest of the uploaded asset: one API call.
        var release = await FetchTextAsync(apiUri, UpdateHostUse.Api, MaxApiBytes, api: true, cancel).ConfigureAwait(false);
        if (release.Failure is { } apiFailure)
            return apiFailure with { Problem = release.Status == 404 ? InstallProblem.ReleaseNotFound : apiFailure.Problem };
        var digest = ReleaseChecks.FindDigest(release.Text!, version, asset, out var digestCheck);
        if (digest is null) return VerifyResult.Refused(digestCheck);
        var agree = ReleaseChecks.SourcesAgree(listed, digest, asset);
        if (!agree.Passed) return VerifyResult.Refused(agree);

        // 3. The setup itself.
        string path;
        try
        {
            var dir = UpdateCache.VersionDir(_cacheRoot, version);
            Directory.CreateDirectory(dir);
            path = Path.Combine(dir, asset);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return VerifyResult.Refused(new CheckResult(InstallProblem.DiskError, "cache folder: " + ex.Message));
        }

        string actual;
        if (TryReuse(path, listed))
        {
            actual = listed;
            _log($"{asset} {version} is already in the cache with the expected sha256; not downloaded again");
        }
        else
        {
            var download = await DownloadAsync(assetUri, path, cancel).ConfigureAwait(false);
            if (download.Failure is { } downloadFailure) return downloadFailure;
            actual = download.Text!;
            var hash = ReleaseChecks.HashMatches(actual, listed, asset);
            if (!hash.Passed)
            {
                TryDelete(path + ".download");
                return VerifyResult.Refused(hash);
            }
            try
            {
                File.Move(path + ".download", path, overwrite: true);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                TryDelete(path + ".download");
                return VerifyResult.Refused(new CheckResult(InstallProblem.DiskError, $"{asset}: {ex.Message}"));
            }
        }

        // 4. Its signature, against the running tray's.
        var signature = _authenticode.Inspect(path);
        var signed = SignaturePolicy.Check(_tray, signature);
        _log($"signature: {asset} is {signature}; this tray is {_tray}");
        if (!signed.Passed)
        {
            TryDelete(path);
            return VerifyResult.Refused(signed);
        }

        var verified = new VerifiedSetup(version, path, actual);
        try
        {
            UpdateCache.WriteVerified(path, verified.Record(_time.GetUtcNow()));
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return VerifyResult.Refused(new CheckResult(InstallProblem.DiskError, "verified.json: " + ex.Message));
        }
        return new VerifyResult(verified, InstallProblem.None, "");
    }

    private static bool TryReuse(string path, string expected)
    {
        try
        {
            return File.Exists(path) && UpdateCache.Sha256Of(path) == expected;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    /// <summary>A small text body (Failure set on any refusal; Status is the last HTTP status seen).</summary>
    private readonly record struct Fetched(string? Text, VerifyResult? Failure, int? Status);

    private async Task<Fetched> FetchTextAsync(Uri uri, UpdateHostUse use, int maxBytes, bool api, CancellationToken cancel)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancel);
        timeout.CancelAfter(SmallRequestTimeout);
        try
        {
            var (response, failure) = await SendAsync(uri, use, followRedirects: !api, api, timeout.Token).ConfigureAwait(false);
            if (failure is not null) return new Fetched(null, failure, failure.Status);
            using (response)
            {
                if (response!.Content.Headers.ContentLength is { } length && length > maxBytes)
                    return new Fetched(null, VerifyResult.Refused(new CheckResult(InstallProblem.TooLarge, $"{uri.AbsolutePath}: {length} bytes")), 200);
                await using var body = await response.Content.ReadAsStreamAsync(timeout.Token).ConfigureAwait(false);
                using var copy = new MemoryStream();
                var buffer = new byte[16 * 1024];
                int read;
                while ((read = await body.ReadAsync(buffer, timeout.Token).ConfigureAwait(false)) > 0)
                {
                    if (copy.Length + read > maxBytes)
                        return new Fetched(null, VerifyResult.Refused(new CheckResult(InstallProblem.TooLarge, $"{uri.AbsolutePath}: more than {maxBytes} bytes")), 200);
                    copy.Write(buffer, 0, read);
                }
                return new Fetched(Encoding.UTF8.GetString(copy.ToArray()), null, 200);
            }
        }
        catch (Exception ex)
        {
            return new Fetched(null, NetworkFailure(ex, uri, cancel), null);
        }
    }

    /// <summary>Streams the asset into <paramref name="path"/>.download; Text is its lower-case hex SHA256.</summary>
    private async Task<Fetched> DownloadAsync(Uri uri, string path, CancellationToken cancel)
    {
        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancel);
        timeout.CancelAfter(DownloadTimeout);
        var partial = path + ".download";
        FileStream file;
        try
        {
            file = new FileStream(partial, FileMode.Create, FileAccess.Write, FileShare.None, 1 << 16, useAsync: true);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return new Fetched(null, VerifyResult.Refused(new CheckResult(InstallProblem.DiskError, $"{partial}: {ex.Message}")), null);
        }

        var complete = false;
        try
        {
            await using (file)
            {
                var (response, failure) = await SendAsync(uri, UpdateHostUse.Download, followRedirects: true, api: false, timeout.Token).ConfigureAwait(false);
                if (failure is not null) return new Fetched(null, failure, failure.Status);
                using (response)
                {
                    if (response!.Content.Headers.ContentLength is { } length && length > MaxSetupBytes)
                        return new Fetched(null, VerifyResult.Refused(new CheckResult(InstallProblem.TooLarge, $"{uri.AbsolutePath}: {length} bytes")), 200);
                    using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
                    await using var body = await response.Content.ReadAsStreamAsync(timeout.Token).ConfigureAwait(false);
                    var buffer = new byte[1 << 16];
                    long total = 0;
                    int read;
                    while ((read = await body.ReadAsync(buffer, timeout.Token).ConfigureAwait(false)) > 0)
                    {
                        total += read;
                        if (total > MaxSetupBytes)
                            return new Fetched(null, VerifyResult.Refused(new CheckResult(InstallProblem.TooLarge, $"{uri.AbsolutePath}: more than {MaxSetupBytes} bytes")), 200);
                        hash.AppendData(buffer, 0, read);
                        try
                        {
                            await file.WriteAsync(buffer.AsMemory(0, read), timeout.Token).ConfigureAwait(false);
                        }
                        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                        {
                            return new Fetched(null, VerifyResult.Refused(new CheckResult(InstallProblem.DiskError, $"{partial}: {ex.Message}")), 200);
                        }
                    }
                    await file.FlushAsync(timeout.Token).ConfigureAwait(false);
                    complete = true;
                    return new Fetched(Convert.ToHexString(hash.GetHashAndReset()).ToLowerInvariant(), null, 200);
                }
            }
        }
        catch (Exception ex)
        {
            return new Fetched(null, NetworkFailure(ex, uri, cancel), null);
        }
        finally
        {
            if (!complete) TryDelete(partial);
        }
    }

    /// <summary>
    /// GET <paramref name="uri"/>, following at most <see cref="MaxRedirects"/> redirects, each only to a host allowed
    /// for <paramref name="use"/> (the release-asset hosts for downloads; none for the API). Returns the final 200
    /// response, or a refusal (the response is then disposed, except that its status is reported).
    /// </summary>
    private async Task<(HttpResponseMessage? Response, VerifyResult? Failure)> SendAsync(
        Uri uri, UpdateHostUse use, bool followRedirects, bool api, CancellationToken cancel)
    {
        var target = uri;
        for (var hop = 0; ; hop++)
        {
            // The first request goes to its own host (github.com for a download); a redirect only to the
            // release-asset hosts, never back to github.com.
            var allowed = hop == 0 || use != UpdateHostUse.Download ? use : UpdateHostUse.DownloadRedirect;
            if (!_source.IsAllowed(target, allowed) || !string.IsNullOrEmpty(target.Fragment))
                return (null, VerifyResult.Refused(new CheckResult(InstallProblem.RedirectNotAllowed,
                    $"{uri.AbsolutePath}: {(hop == 0 ? "request" : "redirect")} to {target.GetLeftPart(UriPartial.Authority)} is off the allowlist")));

            using var request = new HttpRequestMessage(HttpMethod.Get, target);
            if (api)
            {
                request.Headers.Accept.ParseAdd("application/vnd.github+json");
                request.Headers.Add("X-GitHub-Api-Version", "2022-11-28");
            }
            var response = await _http.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, cancel).ConfigureAwait(false);
            var code = (int)response.StatusCode;
            if (code is 301 or 302 or 303 or 307 or 308)
            {
                var location = response.Headers.Location;
                response.Dispose();
                if (!followRedirects)
                    return (null, VerifyResult.Refused(new CheckResult(InstallProblem.RedirectNotAllowed, $"{uri.AbsolutePath}: the API redirected (HTTP {code})")));
                if (location is null)
                    return (null, VerifyResult.Refused(new CheckResult(InstallProblem.Network, $"{uri.AbsolutePath}: HTTP {code} without a Location")) with { Net = NetFailure.Unexpected });
                if (hop >= MaxRedirects)
                    return (null, VerifyResult.Refused(new CheckResult(InstallProblem.Network, $"{uri.AbsolutePath}: more than {MaxRedirects} redirects")) with { Net = NetFailure.Unexpected });
                try
                {
                    target = location.IsAbsoluteUri ? location : new Uri(target, location);
                }
                catch (UriFormatException)
                {
                    return (null, VerifyResult.Refused(new CheckResult(InstallProblem.RedirectNotAllowed, $"{uri.AbsolutePath}: unreadable Location")));
                }
                continue;
            }
            if (response.StatusCode != HttpStatusCode.OK)
            {
                var failure = new VerifyResult(null, InstallProblem.Network, $"{target.GetLeftPart(UriPartial.Path)}: HTTP {code}",
                                               NetFailures.FromStatus(code), code);
                response.Dispose();
                return (null, failure);
            }
            return (response, null);
        }
    }

    private static VerifyResult NetworkFailure(Exception ex, Uri uri, CancellationToken cancel)
    {
        if (cancel.IsCancellationRequested)
            return new VerifyResult(null, InstallProblem.Cancelled, $"{uri.AbsolutePath}: cancelled", NetFailure.Cancelled);
        if (ex is OperationCanceledException)
            return new VerifyResult(null, InstallProblem.Network, $"{uri.AbsolutePath}: no answer in time", NetFailure.TimedOut);
        return new VerifyResult(null, InstallProblem.Network, $"{uri.AbsolutePath}: {ex.GetType().Name}: {ex.Message}", NetFailures.FromException(ex));
    }

    private static void TryDelete(string path)
    {
        try
        {
            if (File.Exists(path)) File.Delete(path);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Left for the next clean-up.
        }
    }
}
