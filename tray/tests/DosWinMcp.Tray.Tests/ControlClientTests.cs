using System.Net;
using DosWinMcp.Tray.Backend;

namespace DosWinMcp.Tray.Tests;

public class ControlClientTests
{
    private sealed class FakeHandler(Func<HttpRequestMessage, HttpResponseMessage> answer) : HttpMessageHandler
    {
        public List<HttpRequestMessage> Requests { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken cancellationToken)
        {
            Requests.Add(request);
            return Task.FromResult(answer(request));
        }
    }

    private static HttpResponseMessage Json(HttpStatusCode code, string body) =>
        new(code) { Content = new StringContent(body, System.Text.Encoding.UTF8, "application/json") };

    [Fact]
    public async Task Status_goes_to_loopback_with_the_bearer_token_and_no_origin()
    {
        var handler = new FakeHandler(_ => Json(HttpStatusCode.OK, """{"ok": true, "paused": true, "port": 8765, "sessions": []}"""));
        var client = new ControlClient(handler, port => TokenRead.Of("secret-" + port));
        var result = await client.StatusAsync(8765, CancellationToken.None);
        Assert.True(result.Ok);
        Assert.True(result.Value!.Paused);
        var request = Assert.Single(handler.Requests);
        Assert.Equal("http://127.0.0.1:8765/control/v1/status", request.RequestUri!.ToString());
        Assert.Equal("Bearer", request.Headers.Authorization!.Scheme);
        Assert.Equal("secret-8765", request.Headers.Authorization.Parameter);
        Assert.False(request.Headers.Contains("Origin"));
        Assert.Equal(HttpMethod.Get, request.Method);
    }

    [Fact]
    public async Task Activity_and_posts()
    {
        var handler = new FakeHandler(r => Json(HttpStatusCode.OK, r.Method == HttpMethod.Get ? """{"ok": true, "latest": 3, "events": []}""" : """{"ok": true}"""));
        var client = new ControlClient(handler, _ => TokenRead.Of("t"));
        await client.ActivityAsync(8765, 40, 200, CancellationToken.None);
        Assert.True((await client.PostAsync(8765, ControlAction.Pause, CancellationToken.None)).Ok);
        await client.PostAsync(8765, ControlAction.Shutdown, CancellationToken.None);
        Assert.Equal("http://127.0.0.1:8765/control/v1/activity?after=40&limit=200", handler.Requests[0].RequestUri!.ToString());
        Assert.Equal("http://127.0.0.1:8765/control/v1/pause", handler.Requests[1].RequestUri!.ToString());
        Assert.Equal(HttpMethod.Post, handler.Requests[1].Method);
        Assert.Equal("http://127.0.0.1:8765/control/v1/shutdown", handler.Requests[2].RequestUri!.ToString());
    }

    [Fact]
    public async Task The_token_is_read_once_and_again_after_a_401()
    {
        var reads = 0;
        var calls = 0;
        var handler = new FakeHandler(r =>
        {
            calls++;
            return r.Headers.Authorization!.Parameter == "new"
                ? Json(HttpStatusCode.OK, """{"ok": true}""")
                : Json(HttpStatusCode.Unauthorized, """{"ok": false, "error": "unauthorized", "message": "Bad token."}""");
        });
        var client = new ControlClient(handler, _ => TokenRead.Of(++reads == 1 ? "old" : "new"));
        var result = await client.StatusAsync(8765, CancellationToken.None);
        Assert.True(result.Ok);
        Assert.Equal(2, reads);
        Assert.Equal(2, calls);
        await client.StatusAsync(8765, CancellationToken.None);
        Assert.Equal(2, reads); // cached
    }

    [Fact]
    public async Task A_token_refused_twice_is_unauthorized()
    {
        var client = new ControlClient(new FakeHandler(_ => Json(HttpStatusCode.Unauthorized, "")), _ => TokenRead.Of("t"));
        var result = await client.StatusAsync(8765, CancellationToken.None);
        Assert.Equal(BackendErrorKind.Unauthorized, result.Error!.Kind);
    }

    [Fact]
    public async Task A_missing_token_file_is_token_unreadable_without_a_request()
    {
        var handler = new FakeHandler(_ => throw new InvalidOperationException("must not send"));
        var client = new ControlClient(handler, _ => TokenRead.Missing("missing: x"));
        var result = await client.StatusAsync(8765, CancellationToken.None);
        Assert.Equal(BackendErrorKind.TokenUnreadable, result.Error!.Kind);
        Assert.Equal("missing: x", result.Error.Detail);
        Assert.Empty(handler.Requests);
    }

    [Fact]
    public async Task Connection_refused_is_unreachable()
    {
        var client = new ControlClient(new FakeHandler(_ => throw new HttpRequestException("Connection refused")), _ => TokenRead.Of("t"));
        Assert.Equal(BackendErrorKind.Unreachable, (await client.StatusAsync(8765, CancellationToken.None)).Error!.Kind);
    }

    [Fact]
    public async Task An_error_status_carries_the_services_message()
    {
        var client = new ControlClient(new FakeHandler(_ => Json(HttpStatusCode.Conflict,
            """{"ok": false, "error": "nothing_running", "message": "No action is running."}""")), _ => TokenRead.Of("t"));
        var result = await client.PostAsync(8765, ControlAction.Cancel, CancellationToken.None);
        Assert.Equal("nothing_running", result.Error!.Code);
        Assert.Equal("No action is running.", result.Error.Message);
    }

    [Fact]
    public async Task A_non_json_body_is_a_bad_reply()
    {
        var client = new ControlClient(new FakeHandler(_ => Json(HttpStatusCode.OK, "<html>")), _ => TokenRead.Of("t"));
        Assert.Equal(BackendErrorKind.BadReply, (await client.StatusAsync(8765, CancellationToken.None)).Error!.Kind);
    }

    [Fact]
    public void Token_file_reading()
    {
        var dir = Directory.CreateTempSubdirectory("tray-token-");
        try
        {
            var path = ControlClient.TokenPath(dir.FullName, 8765);
            Assert.EndsWith("control-8765.token", path);
            Assert.Null(ControlClient.ReadTokenFile(path).Token);
            File.WriteAllText(path, "  \n");
            Assert.StartsWith("empty", ControlClient.ReadTokenFile(path).Problem);
            File.WriteAllText(path, "abc123\r\n");
            Assert.Equal("abc123", ControlClient.ReadTokenFile(path).Token);
        }
        finally
        {
            dir.Delete(recursive: true);
        }
    }
}
