// Adapted from rst-c src/RST.Tray/Updates/SelfUpdate.cs, same owner.
// Changes: dos-win-mcp's names and folders; the updater runs dos-win-mcp-setup.exe (SelfUpdateApply in
// DosWinMcp.Tray.Core) instead of msiexec; no per-machine or bundle detection (UpdateRules.MethodFor decides); the
// installed tray to start is found from install.json, never from the command line; the setup is run with its own
// handle so the updater waits on that process alone.
//
//   SelfUpdater   in the running tray: copies the tray's folder to %LOCALAPPDATA%\dos-win-mcp\updates\updater\, with
//                 dos-win-mcp-tray.exe renamed dos-win-mcp-updater.exe (the apphost still loads dos-win-mcp-tray.dll
//                 beside it), and starts that copy with --apply <verified setup> --wait-pid <this tray>. The tray then
//                 quits.
//   Updater       the copy's Main: only as dos-win-mcp-updater.exe in the updater folder; runs SelfUpdateApply
//                 (re-verify, wait for the tray, run setup, record, start the new tray).
//
// The copy's name and place matter: setup closes every dos-win-mcp-tray.exe that runs from its install folder, and
// refuses to install while files in that folder are in use; the updater is neither.

using System.Diagnostics;
using System.Globalization;
using System.IO;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.Shell;

namespace DosWinMcp.Tray.Updates;

internal sealed class SelfUpdater : ISelfUpdater
{
    private readonly string _sourceDir;
    private readonly string _updaterDir;
    private readonly int _waitPid;
    private readonly Action<string> _log;

    /// <param name="sourceDir">The running tray's folder (AppContext.BaseDirectory).</param>
    /// <param name="updaterDir">%LOCALAPPDATA%\dos-win-mcp\updates\updater.</param>
    /// <param name="waitPid">The tray process the updater waits for (this one).</param>
    public SelfUpdater(string sourceDir, string updaterDir, int waitPid, Action<string>? log = null)
    {
        _sourceDir = Path.GetFullPath(sourceDir);
        _updaterDir = Path.GetFullPath(updaterDir);
        _waitPid = waitPid;
        _log = log ?? (_ => { });
    }

    public string? Start(string setupPath)
    {
        try
        {
            if (Directory.Exists(_updaterDir)) Directory.Delete(_updaterDir, recursive: true);
            Directory.CreateDirectory(_updaterDir);
            var copied = 0;
            foreach (var file in Directory.EnumerateFiles(_sourceDir, "*", SearchOption.AllDirectories))
            {
                var relative = Path.GetRelativePath(_sourceDir, file);
                if (string.Equals(relative, TrayPaths.ExeName, StringComparison.OrdinalIgnoreCase)) relative = TrayPaths.UpdaterExeName;
                var target = Path.Combine(_updaterDir, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                File.Copy(file, target, overwrite: true);
                copied++;
            }
            var exe = Path.Combine(_updaterDir, TrayPaths.UpdaterExeName);
            if (!File.Exists(exe)) return $"{TrayPaths.ExeName} is not in {_sourceDir}";
            if (File.Exists(Path.Combine(_updaterDir, TrayPaths.ExeName))) return $"the updater folder still holds {TrayPaths.ExeName}";

            // ShellExecute: the copy inherits no handle from this process.
            var start = new ProcessStartInfo(exe) { UseShellExecute = true, WorkingDirectory = _updaterDir };
            start.ArgumentList.Add(TrayPaths.ApplyArgument);
            start.ArgumentList.Add(setupPath);
            start.ArgumentList.Add(TrayPaths.WaitPidArgument);
            start.ArgumentList.Add(_waitPid.ToString(CultureInfo.InvariantCulture));
            using var process = Process.Start(start);
            if (process is null) return "the updater did not start";
            _log($"self-update: copied {copied} files to {_updaterDir}; started {TrayPaths.UpdaterExeName} (pid {process.Id}) --apply \"{setupPath}\" --wait-pid {_waitPid}");
            return null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception or InvalidOperationException)
        {
            return ex.GetType().Name + ": " + ex.Message;
        }
    }
}

/// <summary>
/// The updater holding the tray's single-instance mutex (<c>Local\dos-win-mcp.Tray.&lt;UserSid&gt;</c>, the same
/// TrayPaths.MutexName the tray claims) while setup replaces dos-win-mcp's files. A Mutex belongs to the thread that
/// took it, and the updater's work is async, so one dedicated thread takes it, holds it, and releases it on
/// <see cref="Release"/>. When the mutex is not free within the timeout the claim is returned not held and that thread
/// goes on waiting, so it takes the mutex the moment the old tray lets it go (setup closing it), and no tray can start
/// from the folder being replaced after that.
/// </summary>
internal sealed class TrayInstanceClaim : ITrayInstanceClaim
{
    /// <summary>How long one <see cref="Release"/> waits for the claim's thread to finish.</summary>
    private static readonly TimeSpan ReleaseWait = TimeSpan.FromSeconds(10);

    private readonly ManualResetEvent _stop = new(false);
    private readonly ManualResetEventSlim _decided = new();
    private readonly Action<string> _log;
    private Thread? _owner;
    private volatile bool _held;
    private volatile bool _wasHeld;
    private bool _stopped, _finished;

    private TrayInstanceClaim(Action<string>? log) => _log = log ?? (_ => { });

    public bool Held => _held;

    public static TrayInstanceClaim TryClaim(string userSid, TimeSpan timeout, Action<string>? log = null)
    {
        var name = TrayPaths.MutexName(userSid);
        var claim = new TrayInstanceClaim(log);
        claim._owner = new Thread(() => claim.Hold(name, timeout)) { IsBackground = true, Name = "dos-win-mcp tray instance claim" };
        claim._owner.Start();
        claim._decided.Wait();
        return claim;
    }

    private void Hold(string name, TimeSpan timeout)
    {
        try
        {
            HoldCore(name, timeout);
        }
        catch (Exception ex)
        {
            // Never an unhandled exception on this thread (it would end the updater mid-install): the claim is not held.
            _held = false;
            _log("updater: the tray's single-instance mutex could not be claimed: " + ex.Message);
        }
        finally
        {
            _decided.Set();
        }
    }

    private void HoldCore(string name, TimeSpan timeout)
    {
        using var mutex = new Mutex(false, name);
        var asked = Stopwatch.GetTimestamp();
        var taken = Take(mutex, timeout);
        _held = taken;
        _decided.Set();
        if (!taken)
        {
            taken = Take(mutex, Timeout.InfiniteTimeSpan); // until the tray lets go, or Release
            if (taken)
            {
                _log($"updater: took the tray's single-instance mutex {Stopwatch.GetElapsedTime(asked).TotalSeconds:0.0} s after asking, once the tray let it go");
                _held = true;
            }
        }
        if (taken)
        {
            _stop.WaitOne();
            mutex.ReleaseMutex();
            _held = false;
        }
        _wasHeld = taken;
    }

    /// <summary>True when this thread now owns the mutex; false on the timeout or a <see cref="Release"/>.</summary>
    private bool Take(Mutex mutex, TimeSpan timeout)
    {
        try
        {
            return WaitHandle.WaitAny([mutex, _stop], timeout) == 0;
        }
        catch (AbandonedMutexException ex) when (ex.MutexIndex == 0)
        {
            return true; // the old tray ended without releasing it: Windows gives it to this one waiter
        }
    }

    public ClaimRelease Release()
    {
        lock (_stop)
        {
            if (_finished) return _wasHeld ? ClaimRelease.Released : ClaimRelease.NotHeld;
            if (!_stopped)
            {
                _stopped = true;
                _stop.Set();
            }
            // Only a finished thread has certainly released the mutex (or stopped waiting for it).
            if (_owner is { } owner && !owner.Join(ReleaseWait)) return ClaimRelease.Unconfirmed;
            _finished = true;
            _decided.Dispose();
            return _wasHeld ? ClaimRelease.Released : ClaimRelease.NotHeld;
        }
    }

    public void Dispose() => Release();
}

/// <summary>The updater's Windows: wait for the old tray, run setup, start the new tray.</summary>
internal sealed class UpdaterHost : IUpdaterHost
{
    private readonly Action<string> _log;

    public UpdaterHost(Action<string> log) => _log = log;

    public bool WaitForTrayExit(int pid, TimeSpan timeout)
    {
        try
        {
            using var process = Process.GetProcessById(pid);
            if (!string.Equals(process.ProcessName, Path.GetFileNameWithoutExtension(TrayPaths.ExeName), StringComparison.OrdinalIgnoreCase))
                return true; // not a dos-win-mcp tray: nothing to wait for
            return process.WaitForExit(timeout);
        }
        catch (ArgumentException)
        {
            return true; // already gone
        }
        catch (InvalidOperationException)
        {
            return true; // exited after the lookup
        }
    }

    public ITrayInstanceClaim ClaimTrayInstance(TimeSpan timeout) => TrayInstanceClaim.TryClaim(SingleInstance.CurrentUserSid(), timeout, _log);

    public async Task<int?> RunSetupAsync(string setupPath, string arguments, TimeSpan timeout)
    {
        // Not ShellExecute: the updater waits on this process's own handle, and the setup needs no elevation (a
        // per-user install). Arguments are one string: Inno Setup reads /LOG="<path>" with the quotes after '='.
        var start = new ProcessStartInfo(setupPath, arguments)
        {
            UseShellExecute = false,
            WorkingDirectory = Path.GetDirectoryName(setupPath)!,
        };
        using var process = Process.Start(start) ?? throw new InvalidOperationException("setup did not start");
        _log($"updater: setup started (pid {process.Id})");
        using var wait = new CancellationTokenSource(timeout);
        try
        {
            await process.WaitForExitAsync(wait.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException)
        {
            return null;
        }
        return process.ExitCode;
    }

    /// <summary>
    /// Starts the installed tray, <c>&lt;app&gt;\tray\dos-win-mcp-tray.exe</c> from install.json (no switch: its window
    /// opens on the result). It is started even when another tray holds the mutex: that launch's first act is the
    /// single-instance check, so it only asks the running tray to show its window and exits.
    /// </summary>
    public bool StartTray()
    {
        var app = InstallRecord.Read(TrayPaths.InstallRecordFile)?.App;
        if (string.IsNullOrWhiteSpace(app))
        {
            _log("updater: install.json names no install folder");
            return false;
        }
        var exe = Path.Combine(app, "tray", TrayPaths.ExeName);
        if (!File.Exists(exe))
        {
            _log($"updater: {exe} is missing");
            return false;
        }
        using var process = Process.Start(new ProcessStartInfo(exe) { UseShellExecute = true, WorkingDirectory = Path.GetDirectoryName(exe)! });
        return process is not null;
    }
}

internal static class Updater
{
    /// <summary>
    /// The updater copy's entry point (--apply). Refused unless this process is dos-win-mcp-updater.exe in the updater
    /// folder: the installed dos-win-mcp-tray.exe never installs over its own files. Returns the process exit code.
    /// </summary>
    public static int Run(TrayArguments args)
    {
        var paths = new UpdatePaths(TrayPaths.UpdatesDir);
        var self = Environment.ProcessPath ?? "";
        var expected = Path.Combine(paths.UpdaterDir, TrayPaths.UpdaterExeName);
        if (!string.Equals(Path.GetFullPath(self), Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase))
        {
            Log.Warning("{Argument} ignored: only {Updater} applies an update (this is {Self})", TrayPaths.ApplyArgument, expected, self);
            return SelfUpdateApply.Refused;
        }
        Log.Information("dos-win-mcp updater (pid {Pid}) applying {Setup}", Environment.ProcessId, args.ApplySetup);
        var authenticode = new Authenticode();
        var signature = authenticode.Inspect(self);
        Log.Information("updater: this updater is {Signature}", signature);
        void Write(string m) => Log.Information("{Message}", m);
        var code = SelfUpdateApply.RunAsync(args.ApplySetup!, args.WaitPid, paths, authenticode, signature, new UpdaterHost(Write),
                                            TimeProvider.System, Write).GetAwaiter().GetResult();
        Log.Information("dos-win-mcp updater exits {Code}", code);
        return code;
    }
}
