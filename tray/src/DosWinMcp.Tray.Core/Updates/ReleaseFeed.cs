// Adapted from rst-c src/RST.Core/Updates/ReleaseFeed.cs, same owner.
// Changes: one repository, and the URLs and allowlist come from an UpdateSource (GitHub, or the test hook's base);
// FeedResult and the never-throws contract are unchanged.
//
// The update feed. One request per check:
//
//   HEAD https://github.com/jedbjorn/dos-win-mcp/releases/latest      (redirects NOT followed)
//   302  Location: https://github.com/jedbjorn/dos-win-mcp/releases/tag/v0.4.1
//
// GitHub answers with the latest FULL release (pre-releases and drafts are never "latest"); a repo with no full
// release redirects to /releases instead. This is github.com's web front end, not api.github.com, so it is outside
// the REST API's 60-an-hour unauthenticated limit. The Location is checked, never followed: allowed by the source,
// for this exact repo, ending in /releases/tag/<tag> where the tag is a full release (ReleaseVersion.TryParseTag).
// Anything else fails closed ("couldn't check"). Nothing here throws.

using System.Net;

namespace DosWinMcp.Tray.Updates;

/// <summary>What the feed said.</summary>
public enum FeedOutcome
{
    /// <summary>The latest full release is <see cref="FeedResult.Version"/>.</summary>
    Latest,

    /// <summary>The repo has no full release yet (GitHub redirected to /releases).</summary>
    NoRelease,

    /// <summary>The check failed: offline, a proxy refusal, an unexpected answer. Reported as "couldn't check".</summary>
    Failed,
}

/// <param name="Outcome">What happened.</param>
/// <param name="Version">The latest full release (only for <see cref="FeedOutcome.Latest"/>).</param>
/// <param name="Reason">Why it failed, for the log only (only for <see cref="FeedOutcome.Failed"/>).</param>
/// <param name="Failure">The kind of failure, for the window's plain wording.</param>
/// <param name="Status">The HTTP status, when the failure is one.</param>
public sealed record FeedResult(
    FeedOutcome Outcome, ReleaseVersion? Version = null, string? Reason = null,
    NetFailure Failure = NetFailure.Unexpected, int? Status = null)
{
    public static FeedResult Latest(ReleaseVersion version) => new(FeedOutcome.Latest, version);

    public static FeedResult None { get; } = new(FeedOutcome.NoRelease);

    public static FeedResult Fail(string reason, NetFailure failure = NetFailure.Unexpected, int? status = null) =>
        new(FeedOutcome.Failed, Reason: reason, Failure: failure, Status: status);
}

public static class ReleaseFeed
{
    /// <summary>How long the HEAD may take before it counts as failed.</summary>
    public static readonly TimeSpan RequestTimeout = TimeSpan.FromSeconds(30);

    /// <summary>
    /// Reads the answer to <see cref="UpdateSource.LatestUri"/>: <paramref name="status"/> and its Location header
    /// (<paramref name="location"/>, absolute or relative to <paramref name="requestUri"/>).
    /// </summary>
    public static FeedResult ParseLatestRedirect(UpdateSource source, HttpStatusCode status, Uri? location, Uri requestUri)
    {
        ArgumentNullException.ThrowIfNull(source);
        var code = (int)status;
        if (code is not (301 or 302 or 303 or 307 or 308))
            return code == 200
                ? FeedResult.Fail("HTTP 200: the redirect was followed or GitHub changed releases/latest")
                : FeedResult.Fail($"HTTP {code}", NetFailures.FromStatus(code), code);
        if (location is null) return FeedResult.Fail($"HTTP {code} without a Location");

        Uri target;
        try
        {
            target = location.IsAbsoluteUri ? location : new Uri(requestUri, location);
        }
        catch (UriFormatException)
        {
            return FeedResult.Fail("unreadable Location");
        }
        if (!source.IsAllowed(target, UpdateHostUse.Feed))
            return FeedResult.Fail("Location off the allowlist: " + target.GetLeftPart(UriPartial.Authority));
        if (!string.IsNullOrEmpty(target.Query) || !string.IsNullOrEmpty(target.Fragment))
            return FeedResult.Fail("unexpected Location: " + target.AbsoluteUri);

        // GitHub echoes the request's owner/name case; repo names are case-insensitive.
        var path = target.AbsolutePath.TrimEnd('/');
        var releases = source.RepoPath + "/releases";
        if (string.Equals(path, releases, StringComparison.OrdinalIgnoreCase)) return FeedResult.None;
        var tagPrefix = releases + "/tag/";
        if (!path.StartsWith(tagPrefix, StringComparison.OrdinalIgnoreCase))
            return FeedResult.Fail("unexpected Location: " + target.AbsoluteUri);

        var tag = path[tagPrefix.Length..];
        return ReleaseVersion.TryParseTag(tag) is { } version
            ? FeedResult.Latest(version)
            : FeedResult.Fail("not a full-release tag: " + tag);
    }

    /// <summary>
    /// Sends the one HEAD through <paramref name="client"/> (whose handler must not follow redirects) and reads the
    /// answer. Never throws; a failure or a timeout is <see cref="FeedOutcome.Failed"/>.
    /// </summary>
    public static async Task<FeedResult> GetLatestAsync(HttpMessageInvoker client, UpdateSource source, CancellationToken cancel)
    {
        ArgumentNullException.ThrowIfNull(client);
        ArgumentNullException.ThrowIfNull(source);
        var uri = source.LatestUri;
        if (!source.IsAllowed(uri, UpdateHostUse.Feed)) return FeedResult.Fail("off the allowlist: " + uri);

        using var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancel);
        timeout.CancelAfter(RequestTimeout);
        try
        {
            using var request = new HttpRequestMessage(HttpMethod.Head, uri);
            using var response = await client.SendAsync(request, timeout.Token).ConfigureAwait(false);
            return ParseLatestRedirect(source, response.StatusCode, response.Headers.Location, uri);
        }
        catch (OperationCanceledException) when (cancel.IsCancellationRequested)
        {
            return FeedResult.Fail("cancelled", NetFailure.Cancelled);
        }
        catch (OperationCanceledException)
        {
            return FeedResult.Fail($"no answer in {RequestTimeout.TotalSeconds:0} s", NetFailure.TimedOut);
        }
        catch (Exception ex)
        {
            return FeedResult.Fail(ex.GetType().Name + ": " + ex.Message, NetFailures.FromException(ex));
        }
    }
}
