using DosWinMcp.Tray.Backend;

namespace DosWinMcp.Tray.Tests;

public class CliLocatorTests
{
    private const string App = @"C:\Users\u\AppData\Local\Programs\dos-win-mcp\tray";
    private const string Local = @"C:\Users\u\AppData\Local";

    private static CliCommand? Find(string? path, params string[] existing) =>
        CliLocator.Find(new CliEnvironment(App + @"\", Local, path, f => existing.Contains(f, StringComparer.OrdinalIgnoreCase)));

    [Fact]
    public void The_private_python_beside_the_tray_comes_first()
    {
        var cli = Find(@"C:\bin", @"C:\Users\u\AppData\Local\Programs\dos-win-mcp\python\python.exe", @"C:\bin\dos-win-mcp.exe");
        Assert.NotNull(cli);
        Assert.Equal(@"C:\Users\u\AppData\Local\Programs\dos-win-mcp\python\python.exe", cli.FileName);
        Assert.Equal(["-I", "-B", "-m", "dos_win_mcp"], cli.PrefixArgs);
        Assert.Equal("beside the app", cli.Source);
    }

    [Fact]
    public void The_install_record_wins_when_it_names_a_python_that_exists()
    {
        var cli = CliLocator.Find(new CliEnvironment(@"D:\elsewhere", Local, null, f => f is @"E:\py\python.exe", @"E:\py\python.exe"));
        Assert.Equal(@"E:\py\python.exe", cli!.FileName);
        Assert.Equal("install record", cli.Source);
    }

    [Fact]
    public void A_tray_run_from_elsewhere_finds_the_default_install_folder()
    {
        var cli = CliLocator.Find(new CliEnvironment(@"C:\Temp\tray", Local, null,
            f => f == @"C:\Users\u\AppData\Local\Programs\dos-win-mcp\python\python.exe"));
        Assert.Equal("install folder", cli!.Source);
    }

    [Fact]
    public void Path_exe_then_cmd()
    {
        var exe = Find(@"C:\a;""C:\b with space"";C:\c", @"C:\b with space\dos-win-mcp.exe", @"C:\a\dos-win-mcp.cmd");
        // C:\a comes first on PATH and holds the .cmd.
        Assert.Equal("cmd.exe", exe!.FileName);
        Assert.Equal(["/d", "/c", @"C:\a\dos-win-mcp.cmd"], exe.PrefixArgs);

        var only = Find(@"C:\a;""C:\b with space""", @"C:\b with space\dos-win-mcp.exe");
        Assert.Equal(@"C:\b with space\dos-win-mcp.exe", only!.FileName);
        Assert.Empty(only.PrefixArgs);
    }

    [Fact]
    public void The_pip_venv_is_the_last_resort()
    {
        var cli = Find(null, @"C:\Users\u\AppData\Local\dos-win-mcp\venv\Scripts\dos-win-mcp.exe");
        Assert.Equal("pip install", cli!.Source);
    }

    [Fact]
    public void Nothing_found_is_null() => Assert.Null(Find(@"C:\Windows"));

    [Theory]
    [InlineData(@"C:\a\b\tray", @"C:\a\b")]
    [InlineData(@"C:\a\b\tray\", @"C:\a\b")]
    [InlineData(@"C:\", @"C:")]
    public void Parent(string path, string parent) => Assert.Equal(parent, CliLocator.Parent(path));
}

public class CliBackendTests
{
    private sealed class FakeRunner(Func<string, IReadOnlyList<string>, CommandResult> answer) : ICommandRunner
    {
        public List<(string File, IReadOnlyList<string> Args, TimeSpan Timeout)> Runs { get; } = [];

        public Task<CommandResult> RunAsync(string fileName, IReadOnlyList<string> args, TimeSpan timeout, CancellationToken cancellationToken)
        {
            Runs.Add((fileName, args, timeout));
            return Task.FromResult(answer(fileName, args));
        }
    }

    private static readonly CliCommand Python = new(@"C:\app\python\python.exe", CliLocator.ModuleArgs, "test");

    private static (DosWinMcpBackend Backend, FakeRunner Runner) Make(CommandResult result, CliCommand? cli = null, int? port = null)
    {
        var runner = new FakeRunner((_, _) => result);
        var backend = new DosWinMcpBackend(new CliBackend(() => cli ?? Python, runner, () => port),
            new ControlClient(new HttpClientHandler(), _ => TokenRead.Missing("unused")));
        return (backend, runner);
    }

    [Fact]
    public async Task Service_status_runs_the_module_with_json()
    {
        var (backend, runner) = Make(new CommandResult(0, """{"ok": true, "state": "running", "port": 8765}""", "", false));
        var result = await backend.ServiceStatusAsync();
        Assert.True(result.Ok);
        Assert.Equal(ServiceState.Running, result.Value!.State);
        var run = Assert.Single(runner.Runs);
        Assert.Equal(@"C:\app\python\python.exe", run.File);
        Assert.Equal(["-I", "-B", "-m", "dos_win_mcp", "service", "status", "--json"], run.Args);
        Assert.Equal(CliBackend.StatusTimeout, run.Timeout);
    }

    [Fact]
    public async Task A_configured_port_is_passed_to_service_and_clients_commands()
    {
        var (backend, runner) = Make(new CommandResult(0, """{"ok": true, "clients": []}""", "", false), port: 9000);
        await backend.ServiceAsync(ServiceVerb.Start);
        await backend.ListClientsAsync();
        Assert.Equal(["-I", "-B", "-m", "dos_win_mcp", "service", "start", "--port", "9000", "--json"], runner.Runs[0].Args);
        Assert.Equal(CliBackend.StartTimeout, runner.Runs[0].Timeout);
        // clients uses the port to see which apps are connected.
        Assert.Equal(["-I", "-B", "-m", "dos_win_mcp", "clients", "list", "--port", "9000", "--json"], runner.Runs[1].Args);
    }

    [Fact]
    public async Task A_failure_keeps_the_whole_reply()
    {
        var (backend, _) = Make(new CommandResult(1, """
            {"ok": false, "error": "needs_admin", "state": "on", "needs_admin": true,
             "manual_steps": ["Ask an administrator to set the policy."], "message": "Only an administrator can turn this off."}
            """, "", false));
        var result = await backend.ComputerUseAsync("claude-desktop", ComputerUseAction.Off);
        Assert.Equal("needs_admin", result.Error!.Code);
        Assert.Equal(["Ask an administrator to set the policy."], BackendJson.ComputerUseResult(result.Error.Reply!.Value).ManualSteps);
    }

    [Fact]
    public async Task Client_commands()
    {
        var (backend, runner) = Make(new CommandResult(0, """{"ok": true}""", "", false));
        await backend.ClientAsync("claude-desktop", connect: true);
        await backend.ClientAsync("codex-cli", connect: false);
        await backend.ComputerUseAsync("chatgpt-desktop", ComputerUseAction.Off);
        await backend.SetAutostartAsync(true);
        Assert.Equal(["clients", "connect", "claude-desktop", "--json"], runner.Runs[0].Args.Skip(4));
        Assert.Equal(["clients", "disconnect", "codex-cli", "--json"], runner.Runs[1].Args.Skip(4));
        Assert.Equal(["clients", "computer-use", "chatgpt-desktop", "off", "--json"], runner.Runs[2].Args.Skip(4));
        Assert.Equal(["service", "autostart", "on", "--json"], runner.Runs[3].Args.Skip(4));
    }

    [Theory]
    [InlineData("claude-desktop", true)]
    [InlineData("codex_cli.2", true)]
    [InlineData("a b", false)]
    [InlineData("x&calc", false)]
    [InlineData("-rf", false)]
    [InlineData("", false)]
    public void Safe_ids(string id, bool safe) => Assert.Equal(safe, CliBackend.IsSafeId(id));

    [Fact]
    public async Task An_unsafe_id_never_reaches_the_cli()
    {
        var (backend, runner) = Make(new CommandResult(0, """{"ok": true}""", "", false));
        var result = await backend.ClientAsync("x & calc", connect: true);
        Assert.False(result.Ok);
        Assert.Empty(runner.Runs);
    }

    [Fact]
    public async Task Ok_false_is_the_backends_own_message()
    {
        var (backend, _) = Make(new CommandResult(1, """{"ok": false, "error": "task_missing", "message": "The service is not set up for this user."}""", "trace", false));
        var result = await backend.ServiceAsync(ServiceVerb.Start);
        Assert.Equal(BackendErrorKind.Failed, result.Error!.Kind);
        Assert.Equal("task_missing", result.Error.Code);
        Assert.Equal("The service is not set up for this user.", result.Error.Message);
    }

    [Fact]
    public async Task Non_json_output_is_a_bad_reply_with_stderr_kept_for_the_log()
    {
        var (backend, _) = Make(new CommandResult(2, "", "usage: dos-win-mcp [-h] {serve,attach}\ndos-win-mcp: error: invalid choice: 'service'", false));
        var result = await backend.ServiceStatusAsync();
        Assert.Equal(BackendErrorKind.BadReply, result.Error!.Kind);
        Assert.Contains("invalid choice", result.Error.Detail);
        Assert.DoesNotContain("invalid choice", result.Error.Message);
    }

    [Fact]
    public async Task A_timeout_says_how_long()
    {
        var (backend, _) = Make(new CommandResult(-1, "", "", TimedOut: true));
        var result = await backend.ServiceStatusAsync();
        Assert.Equal(BackendErrorKind.Timeout, result.Error!.Kind);
        Assert.Contains("20 seconds", result.Error.Message);
    }

    [Fact]
    public async Task A_program_that_will_not_start_reads_as_not_installed()
    {
        var (backend, _) = Make(new CommandResult(-1, "", "", false, Started: false, StartError: "The system cannot find the file specified."));
        var result = await backend.ServiceStatusAsync();
        Assert.Equal(BackendErrorKind.NotInstalled, result.Error!.Kind);
    }

    [Fact]
    public async Task No_cli_is_not_installed()
    {
        var runner = new FakeRunner((_, _) => throw new InvalidOperationException("must not run"));
        var backend = new DosWinMcpBackend(new CliBackend(() => null, runner), new ControlClient(new HttpClientHandler(), _ => TokenRead.Missing("")));
        var result = await backend.ServiceStatusAsync();
        Assert.Equal(BackendErrorKind.NotInstalled, result.Error!.Kind);
        Assert.Empty(runner.Runs);
    }

    [Fact]
    public async Task Exit_code_zero_with_an_error_object_is_still_an_error()
    {
        var (backend, _) = Make(new CommandResult(0, """{"ok": false, "error": "x", "message": "Nope."}""", "", false));
        Assert.Equal("Nope.", (await backend.ServiceStatusAsync()).Error!.Message);
    }
}

public class ProcessCommandRunnerTests
{
    [Fact]
    public void Never_a_window_never_a_shell()
    {
        var info = ProcessCommandRunner.StartInfo("python.exe", ["-I", "-m", "dos_win_mcp", "service", "status", "--json"]);
        Assert.True(info.CreateNoWindow);
        Assert.False(info.UseShellExecute);
        Assert.True(info.RedirectStandardOutput);
        Assert.True(info.RedirectStandardError);
        Assert.True(info.RedirectStandardInput);
        Assert.Equal(System.Diagnostics.ProcessWindowStyle.Hidden, info.WindowStyle);
        Assert.Equal(["-I", "-m", "dos_win_mcp", "service", "status", "--json"], info.ArgumentList);
        Assert.Equal("utf-8", info.Environment["PYTHONIOENCODING"]);
    }

    [Fact]
    public async Task Reads_stdout_and_exit_code()
    {
        if (OperatingSystem.IsWindows()) return;
        var result = await new ProcessCommandRunner().RunAsync("/bin/sh", ["-c", "echo '{\"ok\": true}'; echo oops >&2; exit 3"],
            TimeSpan.FromSeconds(10), CancellationToken.None);
        Assert.True(result.Started);
        Assert.Equal(3, result.ExitCode);
        Assert.Equal("{\"ok\": true}", result.StdOut.Trim());
        Assert.Equal("oops", result.StdErr.Trim());
    }

    [Fact]
    public async Task A_slow_program_is_stopped_at_its_limit()
    {
        if (OperatingSystem.IsWindows()) return;
        var watch = System.Diagnostics.Stopwatch.StartNew();
        var result = await new ProcessCommandRunner().RunAsync("/bin/sh", ["-c", "sleep 30"], TimeSpan.FromMilliseconds(300), CancellationToken.None);
        Assert.True(result.TimedOut);
        Assert.True(watch.Elapsed < TimeSpan.FromSeconds(10));
    }

    [Fact]
    public async Task A_missing_program_did_not_start()
    {
        var result = await new ProcessCommandRunner().RunAsync("/no/such/dos-win-mcp-binary", [], TimeSpan.FromSeconds(5), CancellationToken.None);
        Assert.False(result.Started);
        Assert.NotEmpty(result.StartError);
    }
}
