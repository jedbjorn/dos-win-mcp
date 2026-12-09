// dos-win-mcp's own (the shape of rst-c's TrayStrings.cs): typed accessors for TrayStrings.resx, public so XAML binds
// them with {x:Static res:TrayStrings.Key}. English only: lookups use the neutral resources and invariant formatting.

using System.Globalization;
using System.Resources;

namespace DosWinMcp.Tray.Resources;

public static class TrayStrings
{
    internal static readonly ResourceManager ResourceManager = new("DosWinMcp.Tray.Resources.TrayStrings", typeof(TrayStrings).Assembly);

    /// <summary>The string <paramref name="key"/>; the key itself when it is missing.</summary>
    public static string Get(string key) => ResourceManager.GetString(key, CultureInfo.InvariantCulture) ?? key;

    private static string Format(string key, params object?[] args) => string.Format(CultureInfo.InvariantCulture, Get(key), args);

    public static string Tray_Name => Get(nameof(Tray_Name));

    public static string Tooltip(object? arg0) => Format(nameof(Tooltip), arg0);

    public static string Window_Title => Get(nameof(Window_Title));

    public static string Window_Heading => Get(nameof(Window_Heading));

    public static string Tab_Status => Get(nameof(Tab_Status));

    public static string Tab_Activity => Get(nameof(Tab_Activity));

    public static string Tab_Agents => Get(nameof(Tab_Agents));

    public static string Tab_Settings => Get(nameof(Tab_Settings));

    public static string Footer_RunsInTray => Get(nameof(Footer_RunsInTray));

    public static string Footer_Close => Get(nameof(Footer_Close));

    public static string Notice_Title => Get(nameof(Notice_Title));

    public static string Common_OK => Get(nameof(Common_OK));

    public static string Common_Cancel => Get(nameof(Common_Cancel));

    public static string Common_Yes => Get(nameof(Common_Yes));

    public static string Common_No => Get(nameof(Common_No));

    public static string Menu_Open => Get(nameof(Menu_Open));

    public static string Menu_StartService => Get(nameof(Menu_StartService));

    public static string Menu_StopService => Get(nameof(Menu_StopService));

    public static string Menu_PauseAgents => Get(nameof(Menu_PauseAgents));

    public static string Menu_ResumeAgents => Get(nameof(Menu_ResumeAgents));

    public static string Menu_StopCurrentAction => Get(nameof(Menu_StopCurrentAction));

    public static string Menu_Quit => Get(nameof(Menu_Quit));

    public static string State_Checking => Get(nameof(State_Checking));

    public static string State_NotInstalled => Get(nameof(State_NotInstalled));

    public static string State_Unknown => Get(nameof(State_Unknown));

    public static string State_Stopped => Get(nameof(State_Stopped));

    public static string State_Starting => Get(nameof(State_Starting));

    public static string State_Running => Get(nameof(State_Running));

    public static string State_Active => Get(nameof(State_Active));

    public static string State_Paused => Get(nameof(State_Paused));

    public static string Explain_Checking => Get(nameof(Explain_Checking));

    public static string Explain_NotInstalled => Get(nameof(Explain_NotInstalled));

    public static string Explain_Unknown => Get(nameof(Explain_Unknown));

    public static string Explain_Stopped => Get(nameof(Explain_Stopped));

    public static string Explain_Starting => Get(nameof(Explain_Starting));

    public static string Explain_Running => Get(nameof(Explain_Running));

    public static string Explain_Active => Get(nameof(Explain_Active));

    public static string Explain_Paused => Get(nameof(Explain_Paused));

    public static string Status_ServiceHeading => Get(nameof(Status_ServiceHeading));

    public static string Status_Start => Get(nameof(Status_Start));

    public static string Status_Stop => Get(nameof(Status_Stop));

    public static string Status_Restart => Get(nameof(Status_Restart));

    public static string Status_Pause => Get(nameof(Status_Pause));

    public static string Status_Resume => Get(nameof(Status_Resume));

    public static string Status_DetailsHeading => Get(nameof(Status_DetailsHeading));

    public static string Status_Port => Get(nameof(Status_Port));

    public static string Status_Account => Get(nameof(Status_Account));

    public static string Status_Admin => Get(nameof(Status_Admin));

    public static string Status_AdminHint => Get(nameof(Status_AdminHint));

    public static string Status_SignIn => Get(nameof(Status_SignIn));

    public static string Status_Version => Get(nameof(Status_Version));

    public static string Status_Yes => Get(nameof(Status_Yes));

    public static string Status_No => Get(nameof(Status_No));

    public static string Status_NotKnown => Get(nameof(Status_NotKnown));

    public static string Status_AgentsHeading => Get(nameof(Status_AgentsHeading));

    public static string Status_NoAgents => Get(nameof(Status_NoAgents));

    public static string Status_SessionLine(object? arg0, object? arg1) => Format(nameof(Status_SessionLine), arg0, arg1);

    public static string Status_SessionNoCalls(object? arg0) => Format(nameof(Status_SessionNoCalls), arg0);

    public static string Status_NowHeading => Get(nameof(Status_NowHeading));

    public static string Status_Idle => Get(nameof(Status_Idle));

    public static string Status_NotLive => Get(nameof(Status_NotLive));

    public static string Status_Now(object? arg0, object? arg1, object? arg2) => Format(nameof(Status_Now), arg0, arg1, arg2);

    public static string Status_StopCurrent => Get(nameof(Status_StopCurrent));

    public static string Status_Recording => Get(nameof(Status_Recording));

    public static string Activity_Heading => Get(nameof(Activity_Heading));

    public static string Activity_Description => Get(nameof(Activity_Description));

    public static string Activity_Empty => Get(nameof(Activity_Empty));

    public static string Activity_NotRunning => Get(nameof(Activity_NotRunning));

    public static string Activity_Failed => Get(nameof(Activity_Failed));

    public static string Activity_ColumnTime => Get(nameof(Activity_ColumnTime));

    public static string Activity_ColumnAgent => Get(nameof(Activity_ColumnAgent));

    public static string Activity_ColumnTool => Get(nameof(Activity_ColumnTool));

    public static string Activity_ColumnWhat => Get(nameof(Activity_ColumnWhat));

    public static string Activity_ColumnTook => Get(nameof(Activity_ColumnTook));

    public static string Agents_Heading => Get(nameof(Agents_Heading));

    public static string Agents_Description => Get(nameof(Agents_Description));

    public static string Agents_Loading => Get(nameof(Agents_Loading));

    public static string Agents_Refresh => Get(nameof(Agents_Refresh));

    public static string Agents_Connect => Get(nameof(Agents_Connect));

    public static string Agents_Disconnect => Get(nameof(Agents_Disconnect));

    public static string Agents_CopySettings => Get(nameof(Agents_CopySettings));

    public static string Agents_Copied => Get(nameof(Agents_Copied));

    public static string Agents_CopyFailed => Get(nameof(Agents_CopyFailed));

    public static string Agents_Working => Get(nameof(Agents_Working));

    public static string Agent_NotInstalled => Get(nameof(Agent_NotInstalled));

    public static string Agent_NotConnected => Get(nameof(Agent_NotConnected));

    public static string Agent_ConnectsAfterRestart => Get(nameof(Agent_ConnectsAfterRestart));

    public static string Agent_ConnectsWhenOpen => Get(nameof(Agent_ConnectsWhenOpen));

    public static string Agent_Connected => Get(nameof(Agent_Connected));

    public static string Agent_Manual => Get(nameof(Agent_Manual));

    public static string AgentHint_NotInstalled(object? arg0) => Format(nameof(AgentHint_NotInstalled), arg0);

    public static string AgentHint_NotConnected(object? arg0) => Format(nameof(AgentHint_NotConnected), arg0);

    public static string AgentHint_Restart(object? arg0) => Format(nameof(AgentHint_Restart), arg0);

    public static string AgentHint_WhenOpen(object? arg0) => Format(nameof(AgentHint_WhenOpen), arg0);

    public static string AgentHint_CannotConnect(object? arg0) => Format(nameof(AgentHint_CannotConnect), arg0);

    public static string AgentHint_Connected(object? arg0) => Format(nameof(AgentHint_Connected), arg0);

    public static string AgentHint_Manual => Get(nameof(AgentHint_Manual));

    public static string Agent_ConnectedMessage(object? arg0) => Format(nameof(Agent_ConnectedMessage), arg0);

    public static string Agent_DisconnectedMessage(object? arg0) => Format(nameof(Agent_DisconnectedMessage), arg0);

    public static string ComputerUse_Label => Get(nameof(ComputerUse_Label));

    public static string ComputerUse_On => Get(nameof(ComputerUse_On));

    public static string ComputerUse_Off => Get(nameof(ComputerUse_Off));

    public static string ComputerUse_Unknown => Get(nameof(ComputerUse_Unknown));

    public static string ComputerUse_TurnOff => Get(nameof(ComputerUse_TurnOff));

    public static string ComputerUse_TurnOn => Get(nameof(ComputerUse_TurnOn));

    public static string ComputerUse_Check => Get(nameof(ComputerUse_Check));

    public static string ComputerUse_Hint => Get(nameof(ComputerUse_Hint));

    public static string ComputerUse_NeedsAdmin => Get(nameof(ComputerUse_NeedsAdmin));

    public static string ComputerUse_ManualSteps => Get(nameof(ComputerUse_ManualSteps));

    public static string ComputerUse_Now(object? arg0) => Format(nameof(ComputerUse_Now), arg0);

    public static string Client_Unknown => Get(nameof(Client_Unknown));

    public static string Client_Direct => Get(nameof(Client_Direct));

    public static string Settings_Appearance => Get(nameof(Settings_Appearance));

    public static string Settings_Theme => Get(nameof(Settings_Theme));

    public static string Settings_ThemeSystem => Get(nameof(Settings_ThemeSystem));

    public static string Settings_ThemeLight => Get(nameof(Settings_ThemeLight));

    public static string Settings_ThemeDark => Get(nameof(Settings_ThemeDark));

    public static string Settings_ThemeHint => Get(nameof(Settings_ThemeHint));

    public static string Settings_StartupHeading => Get(nameof(Settings_StartupHeading));

    public static string Settings_ServiceAtSignIn => Get(nameof(Settings_ServiceAtSignIn));

    public static string Settings_ServiceAtSignInHint => Get(nameof(Settings_ServiceAtSignInHint));

    public static string Settings_ServiceAtSignInUnknown => Get(nameof(Settings_ServiceAtSignInUnknown));

    public static string Settings_TrayAtSignIn => Get(nameof(Settings_TrayAtSignIn));

    public static string Settings_TrayAtSignInHint => Get(nameof(Settings_TrayAtSignInHint));

    public static string Settings_SaveFailed => Get(nameof(Settings_SaveFailed));

    public static string Settings_About => Get(nameof(Settings_About));

    public static string Settings_VersionFormat(object? arg0) => Format(nameof(Settings_VersionFormat), arg0);

    public static string Settings_AppVersionFormat(object? arg0) => Format(nameof(Settings_AppVersionFormat), arg0);

    public static string Settings_ServiceVersionFormat(object? arg0) => Format(nameof(Settings_ServiceVersionFormat), arg0);

    public static string Settings_Logs => Get(nameof(Settings_Logs));

    public static string Settings_OpenLogFolder => Get(nameof(Settings_OpenLogFolder));

    public static string Error_NotInstalled => Get(nameof(Error_NotInstalled));

    public static string Error_CouldNotRun => Get(nameof(Error_CouldNotRun));

    public static string Error_Timeout(object? arg0) => Format(nameof(Error_Timeout), arg0);

    public static string Error_BadReply => Get(nameof(Error_BadReply));

    public static string Error_Failed => Get(nameof(Error_Failed));

    public static string Error_Cancelled => Get(nameof(Error_Cancelled));

    public static string Error_TokenUnreadable => Get(nameof(Error_TokenUnreadable));

    public static string Error_TokenRefused => Get(nameof(Error_TokenRefused));

    public static string Error_ServiceSlow => Get(nameof(Error_ServiceSlow));

    public static string Error_ServiceUnreachable => Get(nameof(Error_ServiceUnreachable));

    public static string Problem_TokenUnreadable => Get(nameof(Problem_TokenUnreadable));

    public static string Problem_TokenRefused => Get(nameof(Problem_TokenRefused));

    public static string Problem_Slow => Get(nameof(Problem_Slow));

    public static string Problem_NotAnswering(object? arg0) => Format(nameof(Problem_NotAnswering), arg0);

    public static string Busy_Starting => Get(nameof(Busy_Starting));

    public static string Busy_Stopping => Get(nameof(Busy_Stopping));

    public static string Busy_Restarting => Get(nameof(Busy_Restarting));

    public static string Busy_AlreadyWorking => Get(nameof(Busy_AlreadyWorking));

    public static string Action_NotRunning => Get(nameof(Action_NotRunning));

    public static string Action_NothingToStop => Get(nameof(Action_NothingToStop));

    public static string Quit_Heading => Get(nameof(Quit_Heading));

    public static string Quit_Message => Get(nameof(Quit_Message));

    public static string Quit_StopAndQuit => Get(nameof(Quit_StopAndQuit));

    public static string Quit_KeepRunning => Get(nameof(Quit_KeepRunning));

    public static string Quit_StopFailed => Get(nameof(Quit_StopFailed));

    public static string Elevated_Message => Get(nameof(Elevated_Message));

    public static string Time_JustNow => Get(nameof(Time_JustNow));

    public static string Time_SecondsAgo(object? arg0) => Format(nameof(Time_SecondsAgo), arg0);

    public static string Time_MinutesAgo(object? arg0) => Format(nameof(Time_MinutesAgo), arg0);

    public static string Time_HoursAgo(object? arg0) => Format(nameof(Time_HoursAgo), arg0);

    public static string Time_Ms(object? arg0) => Format(nameof(Time_Ms), arg0);

    public static string Time_Seconds(object? arg0) => Format(nameof(Time_Seconds), arg0);

    public static string Time_Minutes(object? arg0, object? arg1) => Format(nameof(Time_Minutes), arg0, arg1);
}
