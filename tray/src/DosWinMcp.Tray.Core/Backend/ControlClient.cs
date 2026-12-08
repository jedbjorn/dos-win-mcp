// dos-win-mcp's own: the client for the service's control interface (contract "Control interface"): HTTP on
// 127.0.0.1:<port> under /control/v1/, a bearer token read from %LOCALAPPDATA%\dos-win-mcp\control-<port>.token, no
// proxy, no Origin header. The token is cached per port and read again when the service refuses it, when the service
// does not answer, and after a start or restart (the service writes a new one at each start and removes it at exit).

using System.Collections.Concurrent;
using System.Globalization;
using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.Backend;

/// <summary>A token read: the token, or why there is none.</summary>
public sealed record TokenRead(string? Token, string Problem = "")
{
    public static TokenRead Of(string token) => new(token);

    public static TokenRead Missing(string problem) => new(null, problem);
}

public sealed class ControlClient : IDisposable
{
    public static readonly TimeSpan ReadTimeout = TimeSpan.FromSeconds(3);
    public static readonly TimeSpan ActionTimeout = TimeSpan.FromSeconds(15);

    private readonly HttpClient _http;
    private readonly Func<int, TokenRead> _readToken;
    private readonly ConcurrentDictionary<int, string> _tokens = new();

    /// <param name="handler">The HTTP handler (a SocketsHttpHandler with no proxy in the app; a fake in the tests).</param>
    /// <param name="readToken">Reads the token file for a port.</param>
    public ControlClient(HttpMessageHandler handler, Func<int, TokenRead> readToken)
    {
        ArgumentNullException.ThrowIfNull(handler);
        _readToken = readToken ?? throw new ArgumentNullException(nameof(readToken));
        _http = new HttpClient(handler, disposeHandler: true) { Timeout = Timeout.InfiniteTimeSpan };
    }

    /// <summary>The handler the app uses: loopback only, so never a proxy, and no cookies.</summary>
    public static HttpMessageHandler DefaultHandler() => new SocketsHttpHandler
    {
        UseProxy = false,
        UseCookies = false,
        AllowAutoRedirect = false,
        ConnectTimeout = TimeSpan.FromSeconds(2),
    };

    /// <summary><c>%LOCALAPPDATA%\dos-win-mcp\control-&lt;port&gt;.token</c>.</summary>
    public static string TokenPath(string stateDirectory, int port) =>
        Path.Combine(stateDirectory, "control-" + port.ToString(CultureInfo.InvariantCulture) + ".token");

    /// <summary>Reads a token file: its trimmed text, or the problem (missing, empty, unreadable).</summary>
    public static TokenRead ReadTokenFile(string path)
    {
        try
        {
            if (!File.Exists(path)) return TokenRead.Missing("missing: " + path);
            var text = File.ReadAllText(path).Trim();
            return text.Length == 0 ? TokenRead.Missing("empty: " + path) : TokenRead.Of(text);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return TokenRead.Missing(ex.Message);
        }
    }

    public Task<BackendResult<LiveStatus>> StatusAsync(int port, CancellationToken cancellationToken) =>
        SendAsync(port, HttpMethod.Get, "status", ReadTimeout, BackendJson.LiveStatus, cancellationToken);

    public Task<BackendResult<ActivityPage>> ActivityAsync(int port, long after, int limit, CancellationToken cancellationToken) =>
        SendAsync(port, HttpMethod.Get,
            "activity?after=" + after.ToString(CultureInfo.InvariantCulture) + "&limit=" + limit.ToString(CultureInfo.InvariantCulture),
            ReadTimeout, BackendJson.ActivityPage, cancellationToken);

    /// <summary>
    /// A POST. The value is true except for a cancel with nothing to stop: <c>{"ok": true, "cancelled": false}</c>.
    /// </summary>
    public Task<BackendResult<bool>> PostAsync(int port, ControlAction action, CancellationToken cancellationToken) =>
        SendAsync(port, HttpMethod.Post, action.ToString().ToLowerInvariant(), ActionTimeout,
            reply => action != ControlAction.Cancel || (BackendJson.Bool(reply, "cancelled") ?? true), cancellationToken);

    /// <summary>Forgets the cached tokens: the service writes a new one at every start.</summary>
    public void ForgetTokens() => _tokens.Clear();

    /// <summary>The request URL: always 127.0.0.1, so the Host header is what the service accepts.</summary>
    public static Uri Url(int port, string path) =>
        new("http://127.0.0.1:" + port.ToString(CultureInfo.InvariantCulture) + "/control/v1/" + path);

    private async Task<BackendResult<T>> SendAsync<T>(int port, HttpMethod method, string path, TimeSpan timeout,
                                                       Func<JsonElement, T> read, CancellationToken cancellationToken)
    {
        for (var attempt = 0; ; attempt++)
        {
            if (!_tokens.TryGetValue(port, out var token))
            {
                var read1 = _readToken(port);
                if (read1.Token is null)
                    return BackendResult<T>.Fail(BackendErrorKind.TokenUnreadable, "token_unreadable", TrayStrings.Error_TokenUnreadable, read1.Problem);
                token = read1.Token;
                _tokens[port] = token;
            }

            using var request = new HttpRequestMessage(method, Url(port, path));
            request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/json"));
            if (method == HttpMethod.Post) request.Content = new StringContent("{}", System.Text.Encoding.UTF8, "application/json");

            using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
            limit.CancelAfter(timeout);
            HttpResponseMessage response;
            string body;
            try
            {
                response = await _http.SendAsync(request, limit.Token).ConfigureAwait(false);
                body = await response.Content.ReadAsStringAsync(limit.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
            {
                return BackendResult<T>.Fail(BackendErrorKind.Cancelled, "cancelled", TrayStrings.Error_Cancelled);
            }
            catch (OperationCanceledException)
            {
                return BackendResult<T>.Fail(BackendErrorKind.Timeout, "timeout", TrayStrings.Error_ServiceSlow);
            }
            catch (HttpRequestException ex)
            {
                // Not running: the token goes with the service, and the next start writes a new one.
                _tokens.TryRemove(port, out _);
                return BackendResult<T>.Fail(BackendErrorKind.Unreachable, "unreachable", TrayStrings.Error_ServiceUnreachable, ex.Message);
            }

            using (response)
            {
                if (response.StatusCode is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden)
                {
                    // A new token after a restart: read the file again, once.
                    _tokens.TryRemove(port, out _);
                    if (attempt == 0 && response.StatusCode == HttpStatusCode.Unauthorized) continue;
                    return BackendResult<T>.Fail(BackendErrorKind.Unauthorized, "unauthorized", TrayStrings.Error_TokenRefused,
                        ((int)response.StatusCode).ToString(CultureInfo.InvariantCulture));
                }

                var json = BackendJson.ParseObject(body);
                if (!response.IsSuccessStatusCode)
                {
                    var (code, message) = json is { } e ? BackendJson.ErrorOf(e) : ("", "");
                    return BackendResult<T>.Fail(BackendErrorKind.Failed, code.Length > 0 ? code : "http_" + (int)response.StatusCode,
                        message.Length > 0 ? message : TrayStrings.Error_Failed, CliBackend.Tail(body));
                }
                if (json is not { } reply)
                    return BackendResult<T>.Fail(BackendErrorKind.BadReply, "bad_reply", TrayStrings.Error_BadReply, CliBackend.Tail(body));
                if (!BackendJson.IsOk(reply))
                {
                    var (code, message) = BackendJson.ErrorOf(reply);
                    return BackendResult<T>.Fail(BackendErrorKind.Failed, code.Length > 0 ? code : "failed",
                        message.Length > 0 ? message : TrayStrings.Error_Failed);
                }
                return BackendResult<T>.Success(read(reply));
            }
        }
    }

    public void Dispose() => _http.Dispose();
}
