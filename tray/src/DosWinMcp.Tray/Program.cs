// Adapted from rst-c src/RST.Tray/Program.cs, same owner.
// Changes: the updater copy runs dos-win-mcp-setup.exe (Updates/SelfUpdate.cs); the elevation check runs for every start (RST checked only --startup): as SYSTEM the tray
// exits quietly, elevated through UAC it exits too, and an explicit start says why, so the tray never runs the CLI with
// administrator rights it was not meant to have.
//
//   dos-win-mcp-tray.exe              open the window (or, if a tray already runs for this user and session, ask it
//                                     to show its window, and exit)
//   dos-win-mcp-tray.exe --startup    start hidden in the notification area (the Run value); if a tray already runs,
//                                     exit quietly
//   dos-win-mcp-updater.exe --apply <setup> --wait-pid <pid>
//                                     the updater copy (only as %LOCALAPPDATA%\dos-win-mcp\updates\updater\
//                                     dos-win-mcp-updater.exe): runs the verified setup, then starts the installed tray
//
// Exit code 0 in every normal case, including a second launch; 1 when it failed; 2 when the icon could not be made.

using System.Windows;
using DosWinMcp.Tray.Resources;
using DosWinMcp.Tray.Settings;
using DosWinMcp.Tray.Shell;

namespace DosWinMcp.Tray;

internal static class Program
{
    [STAThread]
    public static int Main(string[] argv)
    {
        var args = TrayArguments.Parse(argv);
        // The updater copy first: it is not a tray, and claims the tray's mutex only while setup runs.
        if (args.IsApply) return RunUpdater(args);
        var notes = new List<string>();

        // Before the mutex or WPF: a tray started as SYSTEM or elevated is not the user's tray.
        var refusal = StartRefusal.None;
        try
        {
            var token = StartupToken.Read();
            refusal = TrayStartupToken.Check(token.ElevationType, token.IsSystem);
        }
        catch (Exception)
        {
            // Keep the tray available when the token read fails; the mutex still prevents duplicates.
            notes.Add("could not read the process token; continuing");
        }
        if (refusal != StartRefusal.None)
        {
            Log.Configure();
            Log.Information("dos-win-mcp tray not started: {Reason} ({Mode})",
                refusal == StartRefusal.System ? "running as SYSTEM" : "elevated through UAC", args.StartHidden ? "--startup" : "explicit start");
            if (refusal == StartRefusal.Elevated && !args.StartHidden)
                MessageBox.Show(TrayStrings.Elevated_Message, TrayStrings.Notice_Title, MessageBoxButton.OK, MessageBoxImage.Information);
            return 0;
        }

        // The single instance, before any other work. A launch that finds a tray exits right after logging so.
        SingleInstance? instance = null;
        Exception? claimFailure = null;
        try
        {
            instance = SingleInstance.TryClaim(SingleInstance.CurrentUserSid(), signalFirst: !args.StartHidden, log: notes.Add);
        }
        catch (Exception ex)
        {
            claimFailure = ex;
        }

        using (instance)
        {
            Log.Configure();
            try
            {
                foreach (var note in notes) Log.Warning("{Message}", note);
                if (claimFailure is not null)
                {
                    Log.Error(claimFailure, "single-instance check failed; not starting");
                    return 1;
                }
                if (instance is null)
                {
                    Log.Information("dos-win-mcp tray already running for this user (pid {Pid} exits){Signal}", Environment.ProcessId,
                        args.StartHidden ? "" : "; asked it to show its window");
                    return 0;
                }

                foreach (var unknown in args.Unknown) Log.Warning("ignored argument {Argument}", unknown);
                var app = new Application { ShutdownMode = ShutdownMode.OnExplicitShutdown };
                using var host = new TrayHost(args, instance);
                // A UI exception is logged and the tray keeps running: it must never vanish from under the user.
                app.DispatcherUnhandledException += (_, e) =>
                {
                    Log.Error(e.Exception, "UI exception (the tray keeps running)");
                    e.Handled = true;
                };
                app.Startup += (_, _) =>
                {
                    try
                    {
                        host.Start();
                    }
                    catch (Exception ex)
                    {
                        Log.Fatal(ex, "dos-win-mcp tray could not start; exiting");
                        app.Shutdown(2);
                    }
                };
                var code = app.Run();
                Log.Information("dos-win-mcp tray exited ({Code}; {Reason})", code, host.ExitReason);
                return code;
            }
            catch (Exception ex)
            {
                Log.Fatal(ex, "dos-win-mcp tray failed");
                return 1;
            }
        }
    }

    private static int RunUpdater(TrayArguments args)
    {
        Log.Configure();
        try
        {
            return Updates.Updater.Run(args);
        }
        catch (Exception ex)
        {
            Log.Fatal(ex, "dos-win-mcp updater failed");
            return 1;
        }
        finally
        {
            Log.CloseAndFlush();
        }
    }
}
