// dos-win-mcp's own: the plain words the window and the notification use for the update states (TrayStrings holds the
// texts; this maps the enums to them, so TrayStrings keeps exactly one accessor per resource).

using System.Globalization;
using DosWinMcp.Tray.Resources;

namespace DosWinMcp.Tray.Updates;

public static class UpdateText
{
    /// <summary>Why a check or a download failed on the network, in a few plain words.</summary>
    public static string Net(NetFailure failure, int? status) => failure switch
    {
        NetFailure.Offline => TrayStrings.UpdateNet_Offline,
        NetFailure.TimedOut => TrayStrings.UpdateNet_TimedOut,
        NetFailure.ProxyRefused => TrayStrings.UpdateNet_ProxyRefused,
        NetFailure.RateLimited => TrayStrings.UpdateNet_RateLimited,
        NetFailure.HttpStatus when status is { } code => TrayStrings.UpdateNet_HttpStatus(code.ToString(CultureInfo.InvariantCulture)),
        NetFailure.Cancelled => TrayStrings.UpdateNet_Cancelled,
        _ => TrayStrings.UpdateNet_Unexpected,
    };

    /// <summary>Why an install was refused, in a few plain words (completes "dos-win-mcp wasn't updated to X: ...").</summary>
    public static string Problem(InstallProblem problem, NetFailure? net = null, int? status = null) => problem switch
    {
        InstallProblem.Network => Net(net ?? NetFailure.Unexpected, status),
        InstallProblem.NotNewer => TrayStrings.UpdateProblem_NotNewer,
        InstallProblem.RedirectNotAllowed => TrayStrings.UpdateProblem_RedirectNotAllowed,
        InstallProblem.SumsMissing => TrayStrings.UpdateProblem_SumsMissing,
        InstallProblem.SumsUnreadable => TrayStrings.UpdateProblem_SumsUnreadable,
        InstallProblem.NotInSums => TrayStrings.UpdateProblem_NotInSums,
        InstallProblem.ReleaseNotFound => TrayStrings.UpdateProblem_ReleaseNotFound,
        InstallProblem.DigestMissing => TrayStrings.UpdateProblem_DigestMissing,
        InstallProblem.DigestMismatch => TrayStrings.UpdateProblem_DigestMismatch,
        InstallProblem.HashMismatch => TrayStrings.UpdateProblem_HashMismatch,
        InstallProblem.TooLarge => TrayStrings.UpdateProblem_TooLarge,
        InstallProblem.Unsigned => TrayStrings.UpdateProblem_Unsigned,
        InstallProblem.BadSignature => TrayStrings.UpdateProblem_BadSignature,
        InstallProblem.WrongSigner => TrayStrings.UpdateProblem_WrongSigner,
        InstallProblem.DiskError => TrayStrings.UpdateProblem_DiskError,
        InstallProblem.NotOffered => TrayStrings.UpdateProblem_NotOffered,
        InstallProblem.Cancelled => TrayStrings.UpdateProblem_Cancelled,
        _ => TrayStrings.UpdateProblem_Unexpected,
    };

    /// <summary>The status pill's text.</summary>
    public static string Status(UpdateStatus status) => status switch
    {
        UpdateStatus.Available => TrayStrings.Updates_StatusAvailable,
        UpdateStatus.UpToDate => TrayStrings.Updates_StatusUpToDate,
        UpdateStatus.CouldNotCheck => TrayStrings.Updates_StatusCouldNotCheck,
        UpdateStatus.NotCheckedRecently => TrayStrings.Updates_StatusNotRecently,
        UpdateStatus.DevBuild => TrayStrings.Updates_StatusDevBuild,
        _ => TrayStrings.Updates_StatusNotChecked,
    };

    /// <summary>The install's progress or refusal, or null when there is nothing to say.</summary>
    public static string? Install(InstallProgress install)
    {
        var version = install.Version?.ToString() ?? "";
        return install.Phase switch
        {
            InstallPhase.Downloading => TrayStrings.Updates_Downloading(version),
            InstallPhase.HandingOff => TrayStrings.Updates_HandingOff(version),
            InstallPhase.Refused => TrayStrings.Updates_Refused(version, Problem(install.Problem, install.Net, install.Status)),
            InstallPhase.Failed => TrayStrings.Updates_UpdaterFailed(version),
            _ => null,
        };
    }

    /// <summary>What the updater's result says.</summary>
    public static string Result(UpdateResult result)
    {
        var log = result.Log ?? "";
        return result.Outcome switch
        {
            UpdateOutcome.Installed => TrayStrings.Updates_ResultInstalled(result.Version),
            UpdateOutcome.Partial => TrayStrings.Updates_ResultPartial(result.Version, log),
            UpdateOutcome.FilesInUse => TrayStrings.Updates_ResultFilesInUse(result.Version, log),
            UpdateOutcome.Refused => TrayStrings.Updates_ResultRefused(result.Version, Problem(result.Problem ?? InstallProblem.UpdaterFailed)),
            UpdateOutcome.TimedOut => TrayStrings.Updates_ResultTimedOut(result.Version, log),
            UpdateOutcome.UpdaterFailed => TrayStrings.Updates_ResultUpdaterFailed(result.Version),
            _ => TrayStrings.Updates_ResultFailed(result.Version,
                     result.ExitCode?.ToString(CultureInfo.InvariantCulture) ?? "?", log),
        };
    }

    /// <summary>"Today at 09:14", "Yesterday at 17:02", or "9 Dec 2026 at 09:14", in local time; "Never" for null.</summary>
    public static string When(DateTimeOffset? at, DateTimeOffset now, TimeZoneInfo? zone = null)
    {
        if (at is not { } value) return TrayStrings.Updates_Never;
        zone ??= TimeZoneInfo.Local;
        var local = TimeZoneInfo.ConvertTime(value, zone);
        var today = TimeZoneInfo.ConvertTime(now, zone).Date;
        var time = local.ToString("t", CultureInfo.CurrentCulture);
        if (local.Date == today) return TrayStrings.Updates_Today(time);
        if (local.Date == today.AddDays(-1)) return TrayStrings.Updates_Yesterday(time);
        return TrayStrings.Updates_On(local.ToString("d MMM yyyy", CultureInfo.CurrentCulture), time);
    }
}
