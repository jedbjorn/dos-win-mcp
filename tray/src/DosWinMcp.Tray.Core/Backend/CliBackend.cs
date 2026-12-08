// dos-win-mcp's own: runs `dos-win-mcp <command> --json` (contract "Python CLI") and reads its one JSON object. The CLI
// is the only code path that starts, stops or registers the service; the tray never does any of that itself.

using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.Backend;

public sealed partial class CliBackend
{
    /// <summary>A status read: Python's cold start on a slow VM is a few seconds.</summary>
    public static readonly TimeSpan StatusTimeout = TimeSpan.FromSeconds(20);

    /// <summary>Start and restart wait for the service to answer (the 0.2.0 start script waits up to a minute).</summary>
    public static readonly TimeSpan StartTimeout = TimeSpan.FromSeconds(90);

    /// <summary>Stop, autostart, and the agent apps' commands.</summary>
    public static readonly TimeSpan ActionTimeout = TimeSpan.FromSeconds(45);

    private readonly Func<CliCommand?> _locate;
    private readonly ICommandRunner _runner;
    private readonly Func<int?> _port;
    private readonly Action<string> _log;

    /// <param name="locate">Finds the CLI now (null: not installed).</param>
    /// <param name="runner">Runs it.</param>
    /// <param name="port">The port to pass as <c>--port</c>; null leaves the CLI's default.</param>
    /// <param name="log">One line per call, for the tray's log.</param>
    public CliBackend(Func<CliCommand?> locate, ICommandRunner runner, Func<int?>? port = null, Action<string>? log = null)
    {
        _locate = locate ?? throw new ArgumentNullException(nameof(locate));
        _runner = runner ?? throw new ArgumentNullException(nameof(runner));
        _port = port ?? (() => null);
        _log = log ?? (_ => { });
    }

    /// <summary>
    /// The command line after the program and its prefix: <paramref name="command"/>, then <c>--port N</c> (the service
    /// commands use it for the service, the clients commands to see which apps are connected), then <c>--json</c>.
    /// </summary>
    public IReadOnlyList<string> Arguments(params string[] command)
    {
        var args = new List<string>(command);
        if (command.Length > 0 && command[0] is "service" or "clients" && _port() is { } port)
        {
            args.Add("--port");
            args.Add(port.ToString(CultureInfo.InvariantCulture));
        }
        args.Add("--json");
        return args;
    }

    /// <summary>A client id as the registry gives them (<c>claude-desktop</c>): letters, digits, dots, dashes, underscores.</summary>
    public static bool IsSafeId(string id) => SafeId().IsMatch(id ?? "");

    [GeneratedRegex("^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")]
    private static partial Regex SafeId();

    /// <summary>Runs one command and returns its JSON object, or the problem in plain words.</summary>
    public async Task<BackendResult<JsonElement>> RunAsync(IReadOnlyList<string> command, TimeSpan timeout, CancellationToken cancellationToken)
    {
        var cli = _locate();
        if (cli is null)
            return BackendResult<JsonElement>.Fail(BackendErrorKind.NotInstalled, "not_installed", TrayStrings.Error_NotInstalled);

        var args = cli.PrefixArgs.Concat(command).ToList();
        var label = string.Join(' ', command);
        CommandResult result;
        try
        {
            result = await _runner.RunAsync(cli.FileName, args, timeout, cancellationToken).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            return BackendResult<JsonElement>.Fail(BackendErrorKind.Cancelled, "cancelled", TrayStrings.Error_Cancelled);
        }

        if (!result.Started)
        {
            _log($"cli {label}: could not start {cli.FileName} ({result.StartError})");
            return BackendResult<JsonElement>.Fail(BackendErrorKind.NotInstalled, "not_started",
                TrayStrings.Error_CouldNotRun, result.StartError);
        }
        if (result.TimedOut)
        {
            _log($"cli {label}: no answer within {timeout.TotalSeconds:0} s; stopped");
            return BackendResult<JsonElement>.Fail(BackendErrorKind.Timeout, "timeout",
                TrayStrings.Error_Timeout((int)Math.Round(timeout.TotalSeconds)), Tail(result.StdErr));
        }

        var json = BackendJson.ParseObject(result.StdOut);
        if (json is not { } reply)
        {
            _log($"cli {label}: exit {result.ExitCode}, no JSON object on stdout; stderr: {Tail(result.StdErr)}");
            return BackendResult<JsonElement>.Fail(BackendErrorKind.BadReply, "bad_reply", TrayStrings.Error_BadReply,
                Tail(result.StdErr.Length > 0 ? result.StdErr : result.StdOut));
        }
        if (!BackendJson.IsOk(reply) || result.ExitCode != 0)
        {
            var (code, message) = BackendJson.ErrorOf(reply);
            _log($"cli {label}: exit {result.ExitCode}, error {code}: {message}");
            return BackendResult<JsonElement>.Fail(new BackendError(BackendErrorKind.Failed, code.Length > 0 ? code : "failed",
                message.Length > 0 ? message : TrayStrings.Error_Failed, Tail(result.StdErr), reply));
        }
        // The status poll runs every few seconds; only its failures are worth a line.
        if (!(command.Count > 1 && command[0] == "service" && command[1] == "status")) _log($"cli {label}: ok");
        return BackendResult<JsonElement>.Success(reply);
    }

    public async Task<BackendResult<T>> RunAsync<T>(IReadOnlyList<string> command, TimeSpan timeout, Func<JsonElement, T> read,
                                                    CancellationToken cancellationToken)
    {
        var result = await RunAsync(command, timeout, cancellationToken).ConfigureAwait(false);
        return result.Ok ? BackendResult<T>.Success(read(result.Value)) : result.As<T>();
    }

    /// <summary>The end of a long stderr: the traceback's last lines are the useful ones.</summary>
    internal static string Tail(string? text, int max = 600)
    {
        text = (text ?? "").Trim();
        return text.Length <= max ? text : "…" + text[^max..];
    }
}
