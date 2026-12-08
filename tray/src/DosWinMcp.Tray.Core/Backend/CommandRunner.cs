// dos-win-mcp's own: runs a program the way the tray must run the Python CLI: never a console window (CreateNoWindow,
// no shell), stdout and stderr read in full, a time limit after which the whole process tree is stopped, and always on a
// thread-pool thread so the UI thread never waits on it.

using System.ComponentModel;
using System.Diagnostics;
using System.Text;

namespace DosWinMcp.Tray.Backend;

/// <param name="Started">False when the program could not be started at all (missing, blocked).</param>
public sealed record CommandResult(int ExitCode, string StdOut, string StdErr, bool TimedOut, bool Started = true, string StartError = "");

public interface ICommandRunner
{
    Task<CommandResult> RunAsync(string fileName, IReadOnlyList<string> args, TimeSpan timeout, CancellationToken cancellationToken);
}

public sealed class ProcessCommandRunner : ICommandRunner
{
    public Task<CommandResult> RunAsync(string fileName, IReadOnlyList<string> args, TimeSpan timeout, CancellationToken cancellationToken) =>
        Task.Run(() => RunCoreAsync(fileName, args, timeout, cancellationToken), cancellationToken);

    /// <summary>The start information: no window, no shell, UTF-8 both ways (Python honours PYTHONIOENCODING).</summary>
    public static ProcessStartInfo StartInfo(string fileName, IReadOnlyList<string> args)
    {
        var info = new ProcessStartInfo(fileName)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            WindowStyle = ProcessWindowStyle.Hidden,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        foreach (var arg in args) info.ArgumentList.Add(arg);
        info.Environment["PYTHONIOENCODING"] = "utf-8";
        info.Environment["PYTHONUTF8"] = "1";
        return info;
    }

    private static async Task<CommandResult> RunCoreAsync(string fileName, IReadOnlyList<string> args, TimeSpan timeout, CancellationToken cancellationToken)
    {
        using var process = new Process { StartInfo = StartInfo(fileName, args) };
        try
        {
            if (!process.Start()) return new CommandResult(-1, "", "", false, Started: false, StartError: "the process did not start");
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or IOException or UnauthorizedAccessException)
        {
            return new CommandResult(-1, "", "", false, Started: false, StartError: ex.Message);
        }

        // Nothing is ever typed into the CLI: close its stdin so a prompt can never wait for input.
        try { process.StandardInput.Close(); } catch (IOException) { }

        var stdout = process.StandardOutput.ReadToEndAsync(CancellationToken.None);
        var stderr = process.StandardError.ReadToEndAsync(CancellationToken.None);
        using var limit = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        limit.CancelAfter(timeout);
        var timedOut = false;
        try
        {
            await process.WaitForExitAsync(limit.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            timedOut = !cancellationToken.IsCancellationRequested;
            try { process.Kill(entireProcessTree: true); } catch (Exception) { /* already gone */ }
            try { await process.WaitForExitAsync(CancellationToken.None).WaitAsync(TimeSpan.FromSeconds(5)).ConfigureAwait(false); } catch (Exception) { }
            if (!timedOut) throw;
        }

        string output = "", error = "";
        try
        {
            output = await stdout.WaitAsync(TimeSpan.FromSeconds(5)).ConfigureAwait(false);
            error = await stderr.WaitAsync(TimeSpan.FromSeconds(5)).ConfigureAwait(false);
        }
        catch (Exception) when (timedOut)
        {
            // A child the CLI started may still hold the pipes; what was read is enough to report the timeout.
        }
        catch (TimeoutException)
        {
            // Same: a grandchild kept the pipe open after the CLI itself exited.
        }
        return new CommandResult(timedOut ? -1 : process.ExitCode, output, error, timedOut);
    }
}
