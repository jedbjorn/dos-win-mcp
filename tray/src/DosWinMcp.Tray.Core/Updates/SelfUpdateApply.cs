// Adapted from rst-c src/RST.Core/Updates/SelfUpdateApply.cs, same owner.
// Changes: the package is dos-win-mcp-setup.exe, run silently with a log (SetupExit.Arguments), instead of an MSI or a
// Burn bundle; its signature is checked again (SignaturePolicy) instead of an MSI's Property table; setup's exit codes
// are recorded by meaning (UpdateOutcome); no 1618 retries (Inno Setup has no such code); a setup that runs longer than
// SetupTimeout is left running and reported; the installed tray to start is found from install.json by the host.
//
// The updater copy's job. The installer replaces the running tray, so the tray copies itself to
// %LOCALAPPDATA%\dos-win-mcp\updates\updater\ under ANOTHER exe name (dos-win-mcp-updater.exe: setup closes
// dos-win-mcp-tray.exe by name and path, and checks the install folder for files in use), starts it with
//
//   dos-win-mcp-updater.exe --apply <updates\cache\<version>\dos-win-mcp-setup.exe> --wait-pid <tray pid>
//
// and quits. The copy then:
//   1. waits (up to a minute) for that pid to exit, if it is a dos-win-mcp tray: before anything else, so that no path
//      starts the installed tray while the old one still runs
//   2. accepts only dos-win-mcp-setup.exe in the tray's own cache that the tray verified (verified.json), in its
//      version's folder, whose SHA256 is still the verified one and whose signature passes the same policy: --apply
//      runs nothing else, whoever starts it
//   3. takes the tray's single-instance mutex, so a tray started meanwhile (the Run value, a click on the Start menu
//      shortcut, setup's own restart of a tray it closed) exits at once instead of running from the folder being replaced
//   4. holds the setup against writes, re-hashes it, and runs it: dos-win-mcp-setup.exe /VERYSILENT /SUPPRESSMSGBOXES
//      /NORESTART /LOG="<updates\logs\setup-<version>-<time>.log>", waited on by its own handle
//   5. records the result in updates\result.json (the new tray shows it once; a refusal too, so it is never silent)
//   6. lets the mutex go and starts the installed tray with no switch: its window opens on the result. If a tray
//      already holds the mutex, that launch only brings its window forward, so there is never a second tray.

namespace DosWinMcp.Tray.Updates;

/// <summary>The updater's view of Windows (the tray's real one; tests fake it).</summary>
public interface IUpdaterHost
{
    /// <summary>Waits for <paramref name="pid"/> to exit, when it is a dos-win-mcp tray. False when it still runs after <paramref name="timeout"/>.</summary>
    bool WaitForTrayExit(int pid, TimeSpan timeout);

    /// <summary>
    /// Takes the tray's single-instance mutex, waiting up to <paramref name="timeout"/>, and holds it until released.
    /// When it is not free in time the claim is returned NOT held and keeps waiting in the background: it takes the
    /// mutex the moment the tray lets it go (setup closing it). A failure to make the claim at all throws.
    /// </summary>
    ITrayInstanceClaim ClaimTrayInstance(TimeSpan timeout);

    /// <summary>
    /// Runs <paramref name="setupPath"/> with <paramref name="arguments"/> and waits for it. Its exit code, or null when
    /// it ran longer than <paramref name="timeout"/> (it is left running). Throws when it could not start.
    /// </summary>
    Task<int?> RunSetupAsync(string setupPath, string arguments, TimeSpan timeout);

    /// <summary>Starts the installed tray (no switch). False when it could not.</summary>
    bool StartTray();
}

/// <summary>What <see cref="ITrayInstanceClaim.Release"/> found.</summary>
public enum ClaimRelease
{
    /// <summary>The claim held the mutex and has released it: the tray started next can take it.</summary>
    Released,

    /// <summary>The claim never got the mutex (a tray holds it) and has stopped waiting for it.</summary>
    NotHeld,

    /// <summary>The claim's thread has not finished within the wait: the mutex may still be held. Call again to wait more.</summary>
    Unconfirmed,
}

/// <summary>The updater's claim on the tray's single-instance mutex (<see cref="IUpdaterHost.ClaimTrayInstance"/>).</summary>
public interface ITrayInstanceClaim : IDisposable
{
    /// <summary>The updater holds the mutex now: taken at once, or later, in the background, once the tray let it go.</summary>
    bool Held { get; }

    /// <summary>
    /// Releases the mutex, or stops waiting for it when it was never taken, and waits a bounded time until that is
    /// done (so a tray started next can take it). Calling again waits again; once confirmed it returns the same.
    /// </summary>
    ClaimRelease Release();
}

public static class SelfUpdateApply
{
    /// <summary>How long the updater waits for the old tray to exit before it goes on anyway (setup closes it).</summary>
    public static readonly TimeSpan TrayExitTimeout = TimeSpan.FromSeconds(60);

    /// <summary>How long the updater waits for the tray's mutex before setup starts; the claim goes on waiting after.</summary>
    public static readonly TimeSpan ClaimTimeout = TimeSpan.FromSeconds(5);

    /// <summary>How long setup may run. It takes a minute or two; this leaves room for a slow disk and its 30 s waits.</summary>
    public static readonly TimeSpan SetupTimeout = TimeSpan.FromMinutes(30);

    /// <summary>How many times Finish waits for an unconfirmed release before it gives up starting a tray.</summary>
    public const int ReleaseAttempts = 4;

    /// <summary>Exit codes of the updater process.</summary>
    public const int Installed = 0, InstallFailed = 1, Refused = 2;

    /// <summary>Runs the update. Never throws.</summary>
    /// <param name="setupPath">The --apply argument.</param>
    /// <param name="waitPid">The --wait-pid argument.</param>
    /// <param name="self">The updater's own signature (the same files as the tray that started it).</param>
    public static async Task<int> RunAsync(
        string setupPath, int? waitPid, UpdatePaths paths, IAuthenticode authenticode, SignatureInfo self, IUpdaterHost host,
        TimeProvider time, Action<string> log)
    {
        ArgumentNullException.ThrowIfNull(paths);
        ArgumentNullException.ThrowIfNull(authenticode);
        ArgumentNullException.ThrowIfNull(self);
        ArgumentNullException.ThrowIfNull(host);
        ArgumentNullException.ThrowIfNull(time);
        log ??= _ => { };
        var folderVersion = VersionFromFolder(setupPath);
        ITrayInstanceClaim? instance = null;
        // First of all, before any path that ends by starting the installed tray (a refusal included): a tray started
        // while the old one still runs would only signal it and exit, and the old one is about to quit, leaving none.
        if (waitPid is { } pid)
        {
            try
            {
                log($"updater: waiting for the tray (pid {pid}) to exit");
                if (!host.WaitForTrayExit(pid, TrayExitTimeout))
                    log($"updater: the tray (pid {pid}) is still running after {TrayExitTimeout.TotalSeconds:0} s; going on (setup closes it)");
            }
            catch (Exception ex)
            {
                log($"updater: could not wait for the tray (pid {pid}): {ex.Message}; going on");
            }
        }
        try
        {
            var (path, record, version, refusal) = Accept(setupPath, paths, log);
            if (path is null)
            {
                log($"updater: refused: {refusal.Problem}: {refusal.Detail}");
                Finish(paths, folderVersion is { } v ? Refusal(v, refusal.Problem, time) : null, host, log, instance);
                return Refused;
            }
            var signature = authenticode.Inspect(path);
            var signed = SignaturePolicy.Check(self, signature);
            if (!signed.Passed)
            {
                log($"updater: refused: {signed.Problem}: {signed.Detail}");
                Finish(paths, Refusal(version, signed.Problem, time), host, log, instance);
                return Refused;
            }

            // While files are replaced, this process holds the tray's single-instance mutex: a tray started meanwhile
            // exits at once instead of running from the folder being replaced. A tray that does not let go in time is
            // closed by setup; the claim keeps waiting and takes the mutex at that moment. It is handed over (released)
            // right before the new tray is started, in Finish.
            instance = host.ClaimTrayInstance(ClaimTimeout);
            log(instance.Held
                ? "updater: holding the tray's single-instance mutex while dos-win-mcp is replaced"
                : $"updater: the tray's single-instance mutex was not free within {ClaimTimeout.TotalSeconds:0} s; going on, and taking it the moment the tray lets it go");

            Directory.CreateDirectory(paths.LogsDir);
            var logPath = paths.SetupLogFor(version, time.GetUtcNow());
            var arguments = SetupExit.Arguments(logPath);
            int? code;
            // The setup is held against writes and re-hashed through the same handle while it runs.
            using (var hold = UpdateCache.HoldVerified(path, record!.Sha256, log))
            {
                if (hold is null)
                {
                    log("updater: refused: the setup changed after it was verified");
                    Finish(paths, Refusal(version, InstallProblem.HashMismatch, time), host, log, instance);
                    return Refused;
                }
                log($"updater: \"{path}\" {arguments}");
                code = await host.RunSetupAsync(path, arguments, SetupTimeout).ConfigureAwait(false);
            }
            if (code is not { } exit)
            {
                log($"updater: setup did not finish within {SetupTimeout.TotalMinutes:0} minutes; it is left running (log {logPath})");
                Finish(paths, new UpdateResult(version.ToString(), UpdateOutcome.TimedOut, null, logPath, null, time.GetUtcNow()), host, log, instance);
                return InstallFailed;
            }
            var outcome = SetupExit.OutcomeOf(exit);
            log($"updater: setup exited {exit} ({outcome}; log {logPath})");
            Finish(paths, new UpdateResult(version.ToString(), outcome, exit, logPath, null, time.GetUtcNow()), host, log, instance);
            return outcome is UpdateOutcome.Installed or UpdateOutcome.Partial ? Installed : InstallFailed;
        }
        catch (Exception ex)
        {
            log("updater: failed: " + ex);
            Finish(paths, folderVersion is { } v
                ? new UpdateResult(v.ToString(), UpdateOutcome.UpdaterFailed, null, null, InstallProblem.UpdaterFailed, time.GetUtcNow())
                : null, host, log, instance);
            return InstallFailed;
        }
    }

    private static UpdateResult Refusal(ReleaseVersion version, InstallProblem problem, TimeProvider time) =>
        new(version.ToString(), UpdateOutcome.Refused, null, null, problem, time.GetUtcNow());

    /// <summary>The version folder's name (<c>cache\0.4.1\dos-win-mcp-setup.exe</c> gives 0.4.1), or null.</summary>
    private static ReleaseVersion? VersionFromFolder(string? setupPath)
    {
        try
        {
            return string.IsNullOrEmpty(setupPath) ? null : ReleaseVersion.TryParseTag("v" + Path.GetFileName(Path.GetDirectoryName(setupPath)));
        }
        catch (ArgumentException)
        {
            return null;
        }
    }

    /// <summary>The setup, if it is dos-win-mcp-setup.exe in a version folder of the tray's cache, verified and still intact.</summary>
    internal static (string? Path, VerifiedRecord? Record, ReleaseVersion Version, CheckResult Refusal) Accept(
        string setupPath, UpdatePaths paths, Action<string> log)
    {
        static (string?, VerifiedRecord?, ReleaseVersion, CheckResult) No(InstallProblem problem, string detail) =>
            (null, null, default, new CheckResult(problem, detail));
        if (string.IsNullOrWhiteSpace(setupPath)) return No(InstallProblem.UpdaterFailed, "no setup given");
        string full, cache;
        try
        {
            full = Path.GetFullPath(setupPath);
            cache = Path.GetFullPath(paths.CacheRoot) + Path.DirectorySeparatorChar;
        }
        catch (Exception ex) when (ex is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return No(InstallProblem.UpdaterFailed, $"'{setupPath}' is not a path: {ex.Message}");
        }
        if (!full.StartsWith(cache, StringComparison.OrdinalIgnoreCase))
            return No(InstallProblem.UpdaterFailed, $"{full} is not in the update cache {cache}");
        if (!string.Equals(Path.GetFileName(full), ReleaseChecks.SetupAsset, StringComparison.OrdinalIgnoreCase))
            return No(InstallProblem.UpdaterFailed, $"{full} is not {ReleaseChecks.SetupAsset}");
        var record = UpdateCache.ReadVerified(full, log);
        if (record is null || ReleaseVersion.TryParseTag("v" + record.Version) is not { } version)
            return No(InstallProblem.HashMismatch, $"{full} was not verified by the tray, or changed since");
        if (!string.Equals(Path.GetFileName(Path.GetDirectoryName(full)), version.ToString(), StringComparison.Ordinal)
            || !string.Equals(Path.GetDirectoryName(Path.GetDirectoryName(full)) + Path.DirectorySeparatorChar, cache, StringComparison.OrdinalIgnoreCase))
            return No(InstallProblem.HashMismatch, $"{full} is not in its version's folder ({version}) of the cache");
        return (full, record, version, CheckResult.Pass);
    }

    /// <summary>Records the result (null: nothing to record) and starts the installed tray, whatever happened.</summary>
    private static void Finish(UpdatePaths paths, UpdateResult? result, IUpdaterHost host, Action<string> log, ITrayInstanceClaim? instance)
    {
        if (result is not null)
        {
            try
            {
                UpdateFiles.WriteAtomic(paths.ResultFile, result.ToJson());
                log($"updater: recorded {result.Outcome} for {result.Version} in {paths.ResultFile}");
            }
            catch (Exception ex)
            {
                log("updater: could not record the result: " + ex.Message);
            }
        }
        // Hand the single-instance mutex over: released only now, with every file in place, right before the tray that
        // runs from the new files is started. A claim that never got the mutex stops waiting: a tray holds it, and the
        // launch below then only brings that tray's window forward (it shows this result) and exits, so the updater
        // never adds a second tray. A release that is never confirmed starts no tray: that launch would find the mutex
        // still held, signal a tray that is not there and exit, leaving none; the tray then starts at the next sign-in.
        if (instance is not null)
        {
            try
            {
                var release = instance.Release();
                for (var attempt = 1; release == ClaimRelease.Unconfirmed && attempt < ReleaseAttempts; attempt++)
                {
                    log("updater: the tray's single-instance mutex is not released yet; waiting");
                    release = instance.Release();
                }
                switch (release)
                {
                    case ClaimRelease.Released:
                        log("updater: released the tray's single-instance mutex");
                        break;
                    case ClaimRelease.NotHeld:
                        log("updater: stopped waiting for the tray's single-instance mutex (a tray holds it: the launch below defers to it)");
                        break;
                    default:
                        log("updater: the tray's single-instance mutex was not confirmed released; no tray is started now (it starts at the next sign-in)");
                        return;
                }
            }
            catch (Exception ex)
            {
                log("updater: releasing the tray's single-instance mutex failed: " + ex.Message);
            }
        }
        try
        {
            log(host.StartTray() ? "updater: started the installed tray" : "updater: could not start the installed tray; open dos-win-mcp from the Start menu");
        }
        catch (Exception ex)
        {
            log("updater: could not start the installed tray: " + ex.Message);
        }
    }
}
