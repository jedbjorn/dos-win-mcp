// Adapted from rst-c src/RST.Core/Updates/UpdateHosts.cs, with ReleaseFeed.LatestUri and InstallChecks.DownloadUri and
// ReleaseApiUri; same owner.
// Changes: one repository (jedbjorn/dos-win-mcp) instead of a product catalog; the URLs and the host allowlist are one
// object, so the QA test hook can swap every host for one base URL. UpdateSourceRule decides which source a tray uses.
//
// The ONE place that lists what the tray may talk to. Every URL the tray requests is built here from the fixed repo,
// and checked here before it is sent; a redirect is followed only to a host this list allows for that purpose.
//
//   github.com                            releases/latest (the feed) and release downloads
//   api.github.com                        one releases/tags/<tag> call per update, for GitHub's asset digest
//   release-assets.githubusercontent.com  where github.com redirects a release download
//   objects.githubusercontent.com         GitHub's previous release-asset host, still seen on older assets
//
// Exact host names only (no wildcards, no subdomains), HTTPS on the default port, no user info.
//
// The test hook: DOS_WIN_MCP_UPDATE_BASE=<base URL> (http allowed) replaces all four hosts with that one origin, so QA
// can run the whole flow against a fake GitHub. The paths stay GitHub's, under the base's path:
//
//   <base>/jedbjorn/dos-win-mcp/releases/latest
//   <base>/jedbjorn/dos-win-mcp/releases/download/<tag>/<file>
//   <base>/repos/jedbjorn/dos-win-mcp/releases/tags/<tag>
//
// and every request and redirect must stay on the base's scheme, host and port, under its path. UpdateSourceRule
// honours the variable only when the running tray is unsigned (a development or pull-request build); a signed tray
// ignores it and logs that it did.

using System.Globalization;

namespace DosWinMcp.Tray.Updates;

/// <summary>What a request is for, which decides the hosts it may reach.</summary>
public enum UpdateHostUse
{
    /// <summary>The <c>releases/latest</c> HEAD, and the Location it answers with.</summary>
    Feed,

    /// <summary>The one GitHub REST call per update.</summary>
    Api,

    /// <summary>A release asset download's first request: github.com.</summary>
    Download,

    /// <summary>Where a download may be redirected: GitHub's release-asset hosts only, never github.com again.</summary>
    DownloadRedirect,
}

public sealed class UpdateSource
{
    /// <summary>The repository releases come from.</summary>
    public const string Repo = "jedbjorn/dos-win-mcp";

    public const string GitHub = "github.com";

    public const string GitHubApi = "api.github.com";

    /// <summary>The environment variable of the QA test hook.</summary>
    public const string TestBaseVariable = "DOS_WIN_MCP_UPDATE_BASE";

    /// <summary>GitHub's release-asset hosts: where a <c>releases/download</c> URL redirects.</summary>
    public static IReadOnlyList<string> ReleaseAssetHosts { get; } =
        ["release-assets.githubusercontent.com", "objects.githubusercontent.com"];

    /// <summary>Every host the tray may contact, for the docs and an allowlist.</summary>
    public static IReadOnlyList<string> AllHosts { get; } = [GitHub, GitHubApi, .. ReleaseAssetHosts];

    /// <summary>GitHub's releases: the source of every signed tray.</summary>
    public static UpdateSource GitHubReleases { get; } = new(null);

    private readonly Uri? _base;
    private readonly string _basePath;

    private UpdateSource(Uri? testBase)
    {
        _base = testBase;
        _basePath = testBase is null ? "" : testBase.AbsolutePath.TrimEnd('/');
    }

    /// <summary>This is the test hook's fake GitHub, not GitHub.</summary>
    public bool IsTest => _base is not null;

    /// <summary>The test hook's base URL (null for GitHub).</summary>
    public Uri? TestBase => _base;

    /// <summary>
    /// The test hook's source for <paramref name="text"/>: an absolute http or https URL with no user info, query or
    /// fragment. Null, with <paramref name="error"/>, otherwise.
    /// </summary>
    public static UpdateSource? TryTestBase(string? text, out string? error)
    {
        error = null;
        if (string.IsNullOrWhiteSpace(text))
        {
            error = "empty";
            return null;
        }
        if (!Uri.TryCreate(text.Trim(), UriKind.Absolute, out var uri)
            || uri.Scheme is not ("http" or "https"))
        {
            error = "not an absolute http or https URL";
            return null;
        }
        if (!string.IsNullOrEmpty(uri.UserInfo) || !string.IsNullOrEmpty(uri.Query) || !string.IsNullOrEmpty(uri.Fragment))
        {
            error = "a base URL has no user info, query or fragment";
            return null;
        }
        return new UpdateSource(uri);
    }

    /// <summary>The path of the repository's pages: <c>/jedbjorn/dos-win-mcp</c> (under the test base's path).</summary>
    public string RepoPath => _basePath + "/" + Repo;

    /// <summary><c>https://github.com/jedbjorn/dos-win-mcp/releases/latest</c>: the feed's one HEAD.</summary>
    public Uri LatestUri => Web(RepoPath + "/releases/latest");

    /// <summary><c>https://github.com/jedbjorn/dos-win-mcp/releases/download/&lt;tag&gt;/&lt;file&gt;</c>.</summary>
    public Uri DownloadUri(ReleaseVersion version, string fileName)
    {
        if (string.IsNullOrEmpty(fileName) || fileName.IndexOfAny(['/', '\\', '?', '#', '%']) >= 0 || fileName.Contains("..", StringComparison.Ordinal))
            throw new ArgumentException($"'{fileName}' is not a release file name.", nameof(fileName));
        return Web(RepoPath + "/releases/download/" + version.Tag + "/" + fileName);
    }

    /// <summary><c>https://api.github.com/repos/jedbjorn/dos-win-mcp/releases/tags/&lt;tag&gt;</c>.</summary>
    public Uri ReleaseApiUri(ReleaseVersion version) => _base is null
        ? new Uri("https://" + GitHubApi + "/repos/" + Repo + "/releases/tags/" + version.Tag, UriKind.Absolute)
        : Web(_basePath + "/repos/" + Repo + "/releases/tags/" + version.Tag);

    /// <summary>The release's page for a person to open (<paramref name="version"/>'s, or the latest).</summary>
    public Uri ReleasePageUri(ReleaseVersion? version) =>
        Web(RepoPath + (version is { } v ? "/releases/tag/" + v.Tag : "/releases/latest"));

    /// <summary>
    /// True when <paramref name="uri"/> may be requested for <paramref name="use"/>: for GitHub, absolute HTTPS on the
    /// default port, no user info, to a host listed for that use; for the test hook, the base's scheme, host and port,
    /// no user info, under the base's path.
    /// </summary>
    public bool IsAllowed(Uri? uri, UpdateHostUse use)
    {
        if (uri is null || !uri.IsAbsoluteUri || !string.IsNullOrEmpty(uri.UserInfo)) return false;
        if (_base is { } test)
        {
            return string.Equals(uri.Scheme, test.Scheme, StringComparison.Ordinal)
                && string.Equals(uri.IdnHost, test.IdnHost, StringComparison.OrdinalIgnoreCase)
                && uri.Port == test.Port
                && (_basePath.Length == 0 || uri.AbsolutePath.StartsWith(_basePath + "/", StringComparison.Ordinal));
        }
        if (!string.Equals(uri.Scheme, Uri.UriSchemeHttps, StringComparison.Ordinal) || !uri.IsDefaultPort) return false;
        IReadOnlyList<string> hosts = use switch
        {
            UpdateHostUse.Feed or UpdateHostUse.Download => [GitHub],
            UpdateHostUse.Api => [GitHubApi],
            UpdateHostUse.DownloadRedirect => ReleaseAssetHosts,
            _ => [],
        };
        foreach (var allowed in hosts)
            if (string.Equals(uri.IdnHost, allowed, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    /// <summary>For the log: "GitHub" or "the test base http://…".</summary>
    public override string ToString() => _base is null ? "GitHub" : "the test base " + _base.GetLeftPart(UriPartial.Path);

    private Uri Web(string path) => _base is null
        ? new Uri("https://" + GitHub + path, UriKind.Absolute)
        : new Uri(_base.GetLeftPart(UriPartial.Authority) + path, UriKind.Absolute);
}

public static class UpdateSourceRule
{
    /// <summary>
    /// The source a tray uses: GitHub, unless <paramref name="testBase"/> (DOS_WIN_MCP_UPDATE_BASE) is set and the
    /// running tray is unsigned. A signed tray ignores the variable and says so in the log, as does an unsigned tray
    /// given a value that is not a base URL.
    /// </summary>
    public static UpdateSource Choose(string? testBase, bool traySigned, Action<string>? log = null)
    {
        if (string.IsNullOrWhiteSpace(testBase)) return UpdateSource.GitHubReleases;
        if (traySigned)
        {
            log?.Invoke($"update source: {UpdateSource.TestBaseVariable} is set but ignored: this tray is signed; using GitHub");
            return UpdateSource.GitHubReleases;
        }
        var source = UpdateSource.TryTestBase(testBase, out var error);
        if (source is null)
        {
            log?.Invoke(string.Create(CultureInfo.InvariantCulture,
                $"update source: {UpdateSource.TestBaseVariable} ignored ({error}); using GitHub"));
            return UpdateSource.GitHubReleases;
        }
        log?.Invoke($"update source: {source} ({UpdateSource.TestBaseVariable}; honoured because this tray is unsigned)");
        return source;
    }
}
