// Adapted from rst-c src/RST.Tray/Updates/TrayHttp.cs, same owner.
// Changes: namespace; the User-Agent is "dos-win-mcp-tray".
//
// The tray's one HTTP client, for the update checks and downloads only:
//
//   - redirects are NOT followed (AllowAutoRedirect = false): the feed reads releases/latest's Location itself, and
//     VerifiedDownload follows a download's redirect only to a host on UpdateSource's allowlist;
//   - the system proxy (UseProxy with no Proxy set means HttpClient.DefaultProxy: the Windows proxy settings, a PAC
//     script included), and the signed-in user's default credentials for that proxy only. No credentials are ever sent
//     to GitHub, and no cookies are kept;
//   - a fixed User-Agent, "dos-win-mcp-tray", with no version and nothing about the PC or the user.

using System.Net;
using System.Net.Http;

namespace DosWinMcp.Tray.Updates;

internal static class TrayHttp
{
    public const string UserAgent = "dos-win-mcp-tray";

    public static SocketsHttpHandler CreateHandler() => new()
    {
        AllowAutoRedirect = false,
        UseProxy = true,
        DefaultProxyCredentials = CredentialCache.DefaultCredentials,
        UseCookies = false,
        Credentials = null,
        PreAuthenticate = false,
        ConnectTimeout = TimeSpan.FromSeconds(20),
        PooledConnectionIdleTimeout = TimeSpan.FromMinutes(1),
    };

    public static HttpClient CreateClient()
    {
        var client = new HttpClient(CreateHandler(), disposeHandler: true) { Timeout = Timeout.InfiniteTimeSpan };
        client.DefaultRequestHeaders.UserAgent.ParseAdd(UserAgent);
        return client;
    }
}
