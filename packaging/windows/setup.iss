; Adapted from jedbjorn/render-it packaging/windows/setup.iss and revit-servicing.iss (same owner).
; Per-user Inno Setup script for dos-win-mcp. build.py passes the defines; see docs/windows-packaging.md.
;   /DAppVersion=<version from pyproject.toml>   /DStage=<staging folder>
;   optional: /DNumericVersion=a.b.c  /DHaveTray  /DIcon=<.ico>  /DSignedUninstallerDir=<dir>  /DProbe
#ifndef AppVersion
  #error Pass /DAppVersion. Build with packaging/windows/build.py.
#endif
#ifndef Stage
  #error Pass /DStage. Build with packaging/windows/build.py.
#endif

[Setup]
AppId=dos-win-mcp
AppName=dos-win-mcp
AppVersion={#AppVersion}
AppVerName=dos-win-mcp {#AppVersion}
#ifdef NumericVersion
VersionInfoVersion={#NumericVersion}
#endif
DefaultDirName={localappdata}\Programs\dos-win-mcp
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableProgramGroupPage=yes
DisableDirPage=yes
OutputBaseFilename=dos-win-mcp-setup
#ifdef Icon
SetupIconFile={#Icon}
#endif
#ifdef HaveTray
UninstallDisplayIcon={app}\tray\dos-win-mcp-tray.exe
#else
UninstallDisplayIcon={app}\python\pythonw.exe
#endif
UninstallDisplayName=dos-win-mcp
; Each install replaces the uninstall log with the files it installed.
UninstallLogMode=overwrite
ChangesEnvironment=yes
; Setup stops the tray and the service itself, through the CLI, before replacing files.
CloseApplications=no
RestartApplications=no
SetupLogging=yes
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
#ifdef SignedUninstallerDir
SignedUninstaller=yes
SignedUninstallerDir={#SignedUninstallerDir}
#endif

[Tasks]
; Shown in user mode only. Quiet mode ignores them: autostart and PATH on, no tray.
Name: "autostart"; Description: "Start the service when I sign in"
#ifdef HaveTray
Name: "trayicon"; Description: "Show the tray icon when I sign in"
#endif
Name: "path"; Description: "Add the dos-win-mcp command to my PATH"

[Files]
#ifndef Probe
Source: "{#Stage}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\bin\dos-win-mcp.cmd"; DestDir: "{app}\bin"; Flags: ignoreversion
Source: "{#Stage}\contents.txt"; DestDir: "{app}"; Flags: ignoreversion
#ifdef HaveTray
Source: "{#Stage}\tray\*"; DestDir: "{app}\tray"; Flags: ignoreversion recursesubdirs createallsubdirs
#endif
#endif

[InstallDelete]
; The app owns these trees. Drop modules removed by the new build.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\tray"
Type: files; Name: "{userprograms}\dos-win-mcp.lnk"; Check: IsQuietMode

[UninstallDelete]
; comtypes writes generated modules inside the private Python at run time.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\tray"
Type: dirifempty; Name: "{app}\bin"
Type: dirifempty; Name: "{app}"

#ifdef HaveTray
[Icons]
Name: "{userprograms}\dos-win-mcp"; Filename: "{app}\tray\dos-win-mcp-tray.exe"; WorkingDir: "{app}\tray"; Check: IsUserMode

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "dos-win-mcp"; ValueData: """{app}\tray\dos-win-mcp-tray.exe"" --startup"; Flags: uninsdeletevalue; Check: WantTrayAtSignIn

[Run]
; Explorer starts the tray as the signed-in user, never elevated, as RST-C's StartTray helper does.
Filename: "{win}\explorer.exe"; Parameters: """{app}\tray\dos-win-mcp-tray.exe"""; Description: "Open dos-win-mcp"; Flags: postinstall nowait skipifsilent; Check: IsUserMode
#endif

[Code]
const
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\dos-win-mcp_is1';
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';
  RunValue = 'dos-win-mcp';
  InstallerMutex = 'Global\dos-win-mcp-installer-';
  DefaultPort = '8765';
  TrayExe = 'dos-win-mcp-tray.exe';

var
  ModePage: TInputOptionWizardPage;
  ModeFromCommandLine, PreviousMode, Port, ServiceTask: String;
  SetupErrors, SetupNotes: String;
  TrayWasRunning, ServiceWasRunning: Boolean;

function OpenForWrite(Name: String; Access, Share, Security, Disposition, Flags, Template: Cardinal): THandle;
  external 'CreateFileW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';
function CreateInstallerMutex(Security, InitialOwner: Cardinal; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function GetCurrentProcessId: Cardinal;
  external 'GetCurrentProcessId@kernel32.dll stdcall';
function ProcessIdToSessionId(ProcessId: Cardinal; var Session: Cardinal): Boolean;
  external 'ProcessIdToSessionId@kernel32.dll stdcall';

{ ---- Paths and choices ---- }

function AppDir: String;
begin
  Result := ExpandConstant('{app}');
end;

function StateDir: String;
begin
  Result := ExpandConstant('{localappdata}\dos-win-mcp');
end;

function OldVenv: String;
begin
  Result := StateDir + '\venv';
end;

function PythonExe: String;
begin
  Result := AppDir + '\python\python.exe';
end;

function TrayPath: String;
begin
  Result := AppDir + '\tray\' + TrayExe;
end;

function IsQuietMode: Boolean;
begin
  Result := (ModePage <> nil) and (ModePage.SelectedValueIndex = 1);
end;

function IsUserMode: Boolean;
begin
  Result := not IsQuietMode;
end;

function ModeName: String;
begin
  if IsQuietMode then Result := 'quiet' else Result := 'user';
end;

{ Whether setup runs with administrator rights. /DTestNotAdmin is for testing under Wine, where
  setup always runs as an administrator; build.py never passes it. }
function CallerIsAdmin: Boolean;
begin
#ifdef TestNotAdmin
  Result := False;
#else
  Result := IsAdmin;
#endif
end;

function WantAutostart: Boolean;
begin
  Result := IsQuietMode or WizardIsTaskSelected('autostart');
end;

function WantTrayAtSignIn: Boolean;
begin
#ifdef HaveTray
  Result := IsUserMode and WizardIsTaskSelected('trayicon');
#else
  Result := False;
#endif
end;

function WantPath: Boolean;
begin
  Result := IsQuietMode or WizardIsTaskSelected('path');
end;

{ A 0.2.0 pip install keeps its venv in the state folder and its service on the default port. }
function Migrating: Boolean;
begin
  Result := (Port = DefaultPort) and FileExists(OldVenv + '\Scripts\pythonw.exe');
end;

procedure AddError(Text: String);
begin
  Log('ERROR: ' + Text);
  SetupErrors := SetupErrors + Text + #13#10;
end;

procedure AddNote(Text: String);
begin
  Log('NOTE: ' + Text);
  SetupNotes := SetupNotes + Text + #13#10;
end;

{ ---- One installer at a time (from render-it's ClaimInstaller) ---- }

function ClaimInstaller: Boolean;
var
  Handle: THandle;
  AlreadyOpen: Boolean;
begin
  Handle := CreateInstallerMutex(0, 0, InstallerMutex +
    GetSHA256OfString(Lowercase(ExpandConstant('{userappdata}'))));
  AlreadyOpen := DLLGetLastError = 183;
  Result := (Handle <> 0) and not AlreadyOpen;
  { Keep the successful handle until process exit, including through uninstall. }
  if not Result then begin
    if Handle <> 0 then CloseHandle(Handle);
    Log('Another dos-win-mcp setup or uninstall is running.');
    SuppressibleMsgBox('Finish the other dos-win-mcp setup or uninstall and try again.',
      mbError, MB_OK, IDOK);
  end;
end;

{ ---- The CLI owns the service. Setup only calls it. ---- }

{ Read one top-level value from the CLI's flat JSON reply. Not a JSON parser. }
function JsonField(Text, Key: String): String;
var
  P, Q: Integer;
  S: String;
begin
  Result := '';
  P := Pos('"' + Key + '"', Text);
  if P = 0 then Exit;
  S := Copy(Text, P + Length(Key) + 2, Length(Text));
  P := Pos(':', S);
  if P = 0 then Exit;
  S := TrimLeft(Copy(S, P + 1, Length(S)));
  if S = '' then Exit;
  if S[1] = '"' then begin
    Q := 2;
    while (Q <= Length(S)) and not ((S[Q] = '"') and (S[Q - 1] <> '\')) do Q := Q + 1;
    Result := Copy(S, 2, Q - 2);
    StringChangeEx(Result, '\"', '"', True);
    StringChangeEx(Result, '\\', '\', True);
  end else begin
    Q := 1;
    while (Q <= Length(S)) and (Pos(S[Q], ',} ' + #13 + #10) = 0) do Q := Q + 1;
    Result := Copy(S, 1, Q - 1);
  end;
end;

function CliPresent: Boolean;
begin
  Result := FileExists(AppDir + '\python\Lib\site-packages\dos_win_mcp\__main__.py');
end;

{ Run "dos-win-mcp <Args> --json" with the private Python. Returns '' on success,
  otherwise one sentence for the user. Reply receives stdout. }
function RunCli(Args: String; var Reply: String): String;
var
  Code, I: Integer;
  Output: TExecOutput;
  LastErr: String;
begin
  Result := '';
  Reply := '';
  if not FileExists(PythonExe) then begin
    Result := 'The private Python is missing from ' + AppDir + '\python.';
    Exit;
  end;
  if not CliPresent then begin
    Result := 'This build of dos-win-mcp has no command-line entry point (dos_win_mcp\__main__.py), so setup could not run "dos-win-mcp ' + Args + '".';
    Exit;
  end;
  Log('Running: dos-win-mcp ' + Args + ' --json');
  try
    if not ExecAndCaptureOutput(PythonExe, '-I -B -m dos_win_mcp ' + Args + ' --json', AppDir,
        SW_HIDE, ewWaitUntilTerminated, Code, Output) then begin
      Result := 'Could not run ' + PythonExe + ': ' + SysErrorMessage(Code);
      Exit;
    end;
  except
    Result := 'Could not run ' + PythonExe + ': ' + GetExceptionMessage;
    Exit;
  end;
  for I := 0 to GetArrayLength(Output.StdOut) - 1 do
    Reply := Reply + Output.StdOut[I] + #13#10;
  LastErr := '';
  for I := 0 to GetArrayLength(Output.StdErr) - 1 do
    if Trim(Output.StdErr[I]) <> '' then LastErr := Trim(Output.StdErr[I]);
  Log('Exit code ' + IntToStr(Code) + '. Output: ' + Trim(Reply));
  if LastErr <> '' then Log('Last error line: ' + LastErr);
  if Code = 0 then Exit;
  if (Code = 2) or (JsonField(Reply, 'error') = 'usage') then begin
    { An unknown command or option: argparse's exit code 2, or the CLI's "usage" error with --json }
    if JsonField(Reply, 'message') <> '' then LastErr := JsonField(Reply, 'message');
    Result := 'This build of dos-win-mcp does not support "dos-win-mcp ' + Args + ' --json" (' + LastErr + ').';
  end
  else begin
    Result := JsonField(Reply, 'message');
    if Result = '' then Result := LastErr;
    Result := '"dos-win-mcp ' + Args + '" failed (exit code ' + IntToStr(Code) + '): ' + Result;
  end;
end;

function ServiceArgs(Command: String): String;
begin
  Result := 'service ' + Command + ' --port ' + Port;
end;

{ ---- Processes and files in use (from render-it's KnownProcesses and FileInUse) ---- }

{ taskkill arguments for running processes whose executable is Path. }
function ProcessArgs(ExeName, Path: String; var InMySession: Boolean): String;
var
  Locator, Wmi, Processes, Process: Variant;
  I, Pid: Integer;
  Session, ItsSession: Cardinal;
  Exe: String;
begin
  Result := '';
  InMySession := False;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Wmi := Locator.ConnectServer('.', 'root\cimv2');
    Processes := Wmi.ExecQuery('SELECT ProcessId, ExecutablePath, SessionId FROM Win32_Process ' +
      'WHERE Name = "' + ExeName + '"');
    for I := 0 to Processes.Count - 1 do begin
      Process := Processes.ItemIndex(I);
      if not VarIsNull(Process.ExecutablePath) then begin
        Exe := Process.ExecutablePath;
        if CompareText(Exe, Path) = 0 then begin
          Pid := Process.ProcessId;
          ItsSession := Process.SessionId;
          Result := Result + ' /PID ' + IntToStr(Pid);
          if ProcessIdToSessionId(GetCurrentProcessId, Session) and (ItsSession = Session) then
            InMySession := True;
        end;
      end;
    end;
  except
    Log('Process paths unavailable: ' + GetExceptionMessage);
  end;
end;

function FileInUse(Path: String): Boolean;
var
  Handle: THandle;
begin
  Result := False;
  if not FileExists(Path) then Exit;
  Handle := OpenForWrite(Path, $40000000, 0, 0, 3, $80, 0);
  Result := Handle = THandle(-1);
  if not Result then CloseHandle(Handle);
  if Result then Log('Cannot open for replacement: ' + Path);
end;

function FilesInUse: String;
var
  Mine: Boolean;
begin
  Result := '';
  if (ProcessArgs('pythonw.exe', AppDir + '\python\pythonw.exe', Mine) <> '') or
     (ProcessArgs('python.exe', PythonExe, Mine) <> '') or
     FileInUse(AppDir + '\python\pythonw.exe') or FileInUse(PythonExe) then
    Result := 'dos-win-mcp is still running from ' + AppDir + '. Quit Claude, ChatGPT and any other agent that has dos-win-mcp open, then retry.'
  else if (ProcessArgs(TrayExe, TrayPath, Mine) <> '') or FileInUse(TrayPath) then
    Result := 'Quit the dos-win-mcp tray app (right-click its icon, then Quit), then retry.';
end;

{ Close the tray the way an installer closes any app: WM_CLOSE to its top-level window
  (taskkill without /F), then end it if it is still there after five seconds. }
procedure CloseTray(var WasInMySession: Boolean);
var
  Args: String;
  Code, Tries: Integer;
  Mine: Boolean;
begin
  Args := ProcessArgs(TrayExe, TrayPath, WasInMySession);
  if Args = '' then Exit;
  Log('Closing the tray app:' + Args);
  Exec(ExpandConstant('{sys}\taskkill.exe'), Args, '', SW_HIDE, ewWaitUntilTerminated, Code);
  for Tries := 1 to 20 do begin
    Sleep(250);
    if ProcessArgs(TrayExe, TrayPath, Mine) = '' then Exit;
  end;
  Args := ProcessArgs(TrayExe, TrayPath, Mine);
  if Args <> '' then begin
    Log('The tray app did not close. Ending it:' + Args);
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F' + Args, '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
end;

{ Start the tray hidden after an upgrade. Never elevated: the tray refuses that. }
procedure RestartTray;
var
  Code: Integer;
begin
  if not FileExists(TrayPath) then Exit;
  if CallerIsAdmin then begin
    AddNote('Open dos-win-mcp from the Start menu to show its tray icon again.');
    Exit;
  end;
  if not Exec(TrayPath, '--startup', AppDir + '\tray', SW_SHOWNORMAL, ewNoWait, Code) then
    Log('Could not restart the tray app: ' + SysErrorMessage(Code));
end;

{ ---- PATH, Run value and install record ---- }

function SamePath(A, B: String): Boolean;
begin
  Result := CompareText(RemoveBackslashUnlessRoot(Trim(A)), RemoveBackslashUnlessRoot(Trim(B))) = 0;
end;

procedure SetUserPath(Add: Boolean);
var
  Old, New, Dir: String;
  Parts: TArrayOfString;
  I: Integer;
begin
  Dir := AppDir + '\bin';
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Old) then Old := '';
  New := '';
  if Old <> '' then begin
    Parts := StringSplit(Old, [';'], stAll);
    for I := 0 to GetArrayLength(Parts) - 1 do
      if not SamePath(Parts[I], Dir) then begin
        if New <> '' then New := New + ';';
        New := New + Parts[I];
      end;
  end;
  if Add then begin
    if (New <> '') and (New[Length(New)] <> ';') then New := New + ';';
    New := New + Dir;
  end;
  if New = Old then Exit;
  if New = '' then
    RegDeleteValue(HKCU, 'Environment', 'Path')
  else if not RegWriteExpandStringValue(HKCU, 'Environment', 'Path', New) then
    AddError('Could not update your PATH.');
  if Add then Log('Added ' + Dir + ' to the user PATH.') else Log('Removed ' + Dir + ' from the user PATH.');
end;

procedure WriteInstallRecord;
var
  App: String;
  Lines: TArrayOfString;
begin
  App := AppDir;
  StringChangeEx(App, '\', '\\', True);
  SetArrayLength(Lines, 1);
  // The contract's record has mode and version; app and port are extra keys for readers that want them.
  Lines[0] := '{"mode": "' + ModeName + '", "version": "{#AppVersion}", "app": "' + App + '", "port": ' + Port + '}';
  if not ForceDirectories(StateDir) or
     not SaveStringsToUTF8FileWithoutBOM(StateDir + '\install.json', Lines, False) then
    AddError('Could not write ' + StateDir + '\install.json.');
end;

{ ---- 0.2.0 migration: agents whose configuration still starts the old venv ---- }

function MentionsOldVenv(FileName: String): Boolean;
var
  Text: AnsiString;
  S: String;
begin
  Result := False;
  if not FileExists(FileName) or not LoadStringFromFile(FileName, Text) then Exit;
  S := Lowercase(String(Text));
  StringChangeEx(S, '\\', '\', True);
  StringChangeEx(S, '/', '\', True);
  Result := Pos(Lowercase(OldVenv) + '\', S) > 0;
end;

procedure Reconnect(Id, Where: String);
var
  Msg, Reply: String;
begin
  Msg := RunCli('clients connect ' + Id, Reply);
  if Msg = '' then
    Log('Connected ' + Id + ' to this install in place of the 0.2.0 venv (' + Where + ').')
  else if IsQuietMode then
    AddError(Id + ' still starts dos-win-mcp from the old venv (' + Where + '). Fix its entry, then run "dos-win-mcp clients connect ' + Id + '". ' + Msg)
  else
    AddError(Id + ' still starts dos-win-mcp from the old venv (' + Where + '). Fix its entry, then open dos-win-mcp, Agents, and choose Connect. ' + Msg);
end;

procedure ReconnectAgents;
var
  Entry: TFindRec;
  Codex, File: String;
  Claude: Boolean;
begin
  Claude := False;
  File := ExpandConstant('{userappdata}\Claude\claude_desktop_config.json');
  if MentionsOldVenv(File) then Claude := True;
  if FindFirst(ExpandConstant('{localappdata}\Claude-Data\claude_*'), Entry) then
    try
      repeat
        if MentionsOldVenv(ExpandConstant('{localappdata}\Claude-Data\') + Entry.Name + '\claude_desktop_config.json') then
          Claude := True;
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
  if Claude then Reconnect('claude-desktop', 'claude_desktop_config.json');

  File := ExpandConstant('{%USERPROFILE}\.claude.json');
  if MentionsOldVenv(File) then Reconnect('claude-code', File);

  Codex := GetEnv('CODEX_HOME');
  if Codex = '' then Codex := ExpandConstant('{%USERPROFILE}\.codex');
  File := Codex + '\config.toml';
  if MentionsOldVenv(File) then begin
    { The ChatGPT app and the Codex CLI share this file. }
    if FindFirst(ExpandConstant('{localappdata}\Packages\OpenAI.Codex_*'), Entry) then begin
      FindClose(Entry);
      Reconnect('chatgpt-desktop', File);
    end else
      Reconnect('codex-cli', File);
  end;
end;

{ ---- Service steps after the files are in place ---- }

{ A failed start in quiet mode is only a note when the task itself is in order: no one may be signed in. }
procedure StartFailed(Msg: String);
begin
  if IsQuietMode and WantAutostart and (SetupErrors = '') then
    AddNote('The service did not start now, so it will start at the next sign-in. ' + Msg)
  else
    AddError(Msg);
end;

{ The program the service task runs, read back from Task Scheduler; '' if it cannot be read. }
function TaskCommand(Task: String): String;
var
  Code, I: Integer;
  Output: TExecOutput;
begin
  Result := '';
  if Task = '' then Exit;
  try
    if ExecAndCaptureOutput(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
        '-NoProfile -NonInteractive -Command "(Get-ScheduledTask -TaskPath ''\'' -TaskName ''' + Task + ''').Actions.Execute"',
        '', SW_HIDE, ewWaitUntilTerminated, Code, Output) and (Code = 0) then
      for I := 0 to GetArrayLength(Output.StdOut) - 1 do
        if Trim(Output.StdOut[I]) <> '' then Result := Trim(Output.StdOut[I]);
  except
    Log('Could not read the task: ' + GetExceptionMessage);
  end;
  Log('Task ' + Task + ' runs: ' + Result);
end;

function ElevatedTaskMessage: String;
begin
  Result := 'The dos-win-mcp 0.2.0 service task was registered with administrator rights, so only an ' +
    'elevated command can move it to this install. Its task still runs 0.2.0 from ' + OldVenv + '. ' +
    'Run setup again from an elevated prompt (an administrator''s SSH session is elevated), or run ' +
    '"dos-win-mcp service restart" once from an elevated prompt.';
end;

{ Run autostart and restart once with administrator rights. Windows asks the user. }
function RestartElevated(Switch: String): Boolean;
var
  Code: Integer;
  Py, Logged, Params: String;
  Lines: AnsiString;
begin
  Py := '"' + PythonExe + '" -I -B -m dos_win_mcp ';
  Logged := ExpandConstant('{tmp}\elevated-service.log');
  Params := '/S /C "' + Py + ServiceArgs('autostart ' + Switch) + ' --json >> "' + Logged + '" 2>&1 & ' +
    Py + ServiceArgs('restart') + ' --json >> "' + Logged + '" 2>&1"';
  Result := ShellExec('runas', ExpandConstant('{cmd}'), Params, AppDir, SW_HIDE, ewWaitUntilTerminated, Code);
  if not Result then Log('The elevated command did not run: ' + SysErrorMessage(Code));
  if LoadStringFromFile(Logged, Lines) then Log('Elevated service commands: ' + String(Lines));
end;

{ 0.2.0's task runs the venv's pythonw.exe on port 8765. "service restart" from this install's
  Python stops it and points the task here, unless the task was registered elevated and setup
  is not: then the CLI would start the old task as it is, so ask for elevation instead. }
procedure MigrateService(Switch: String);
var
  Msg, Reply, Runs: String;
  Elevated: Boolean;
begin
  Elevated := False;
  if RunCli(ServiceArgs('status'), Reply) = '' then begin
    Elevated := JsonField(Reply, 'elevated') = 'true';
    ServiceTask := JsonField(Reply, 'task');
  end;
  if Elevated and not CallerIsAdmin then begin
    if WizardSilent then begin
      AddError(ElevatedTaskMessage);
      Exit;
    end;
    if (MsgBox('dos-win-mcp 0.2.0 runs with administrator rights. To move it to this install, ' +
        'Windows will ask once for administrator rights.', mbConfirmation, MB_OKCANCEL) <> IDOK) or
       not RestartElevated(Switch) then begin
      AddError(ElevatedTaskMessage);
      Exit;
    end;
  end else begin
    Msg := RunCli(ServiceArgs('autostart ' + Switch), Reply);
    if Msg <> '' then AddError(Msg);
    Msg := RunCli(ServiceArgs('restart'), Reply);
    if Msg <> '' then StartFailed(Msg);
  end;
  Runs := TaskCommand(ServiceTask);
  if (Runs <> '') and not SamePath(Runs, AppDir + '\python\pythonw.exe') then begin
    if Elevated and not CallerIsAdmin then AddError(ElevatedTaskMessage)
    else AddError('The dos-win-mcp service task still runs ' + Runs + ', not this install.');
    Exit;
  end;
  { The CLI failed: leave the agents on the venv, which still works with whatever runs. }
  if SetupErrors <> '' then Exit;
  if Runs = '' then Log('Could not confirm which Python the service task runs.');
  ReconnectAgents;
  AddNote('dos-win-mcp 0.2.0 in ' + OldVenv + ' is no longer used. You can delete that folder.');
end;

procedure ServiceSteps;
var
  Msg, Reply, Switch: String;
begin
  if not CliPresent then begin
    AddError('This build of dos-win-mcp has no command-line entry point (dos_win_mcp\__main__.py). ' +
      'Setup installed the files but could not register or start the service.');
    Exit;
  end;
  if WantAutostart then Switch := 'on' else Switch := 'off';
  if Migrating then begin
    MigrateService(Switch);
    Exit;
  end;
  Msg := RunCli(ServiceArgs('autostart ' + Switch), Reply);
  if Msg <> '' then AddError(Msg);
  Msg := RunCli(ServiceArgs('start'), Reply);
  if Msg <> '' then StartFailed(Msg);
end;

{ ---- Setup events ---- }

function InitializeSetup: Boolean;
begin
  Result := ClaimInstaller;
  if not Result then Exit;
  ModeFromCommandLine := Lowercase(ExpandConstant('{param:MODE|}'));
  if (ModeFromCommandLine <> '') and (ModeFromCommandLine <> 'user') and (ModeFromCommandLine <> 'quiet') then begin
    SuppressibleMsgBox('Unknown /MODE=' + ModeFromCommandLine + '. Use /MODE=user or /MODE=quiet.', mbError, MB_OK, IDOK);
    Result := False;
    Exit;
  end;
  PreviousMode := GetPreviousData('Mode', '');
  Port := ExpandConstant('{param:PORT|}');
  if Port = '' then Port := GetPreviousData('Port', DefaultPort);
  if (StrToIntDef(Port, 0) < 1) or (StrToIntDef(Port, 0) > 65535) then begin
    SuppressibleMsgBox('Unknown /PORT=' + Port + '. Use a port from 1 to 65535.', mbError, MB_OK, IDOK);
    Result := False;
  end;
end;

procedure InitializeWizard;
var
  Mode: String;
begin
  ModePage := CreateInputOptionPage(wpWelcome, 'How should dos-win-mcp run?',
    'Choose user mode or quiet mode.',
    'Both modes install the same service. You can run setup again to change the mode.',
    True, False);
  ModePage.Add('User: the dos-win-mcp app and tray icon, to start, stop and watch the service and connect your agents');
  ModePage.Add('Quiet: only the background service, started at every sign-in, with no windows (for test machines)');
  Mode := ModeFromCommandLine;
  if Mode = '' then Mode := PreviousMode;
  if Mode = 'quiet' then ModePage.SelectedValueIndex := 1 else ModePage.SelectedValueIndex := 0;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := ((PageID = ModePage.ID) and (ModeFromCommandLine <> '')) or
    ((PageID = wpSelectTasks) and IsQuietMode);
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine;
  if IsQuietMode then
    Result := Result + 'Quiet mode:' + NewLine + Space + 'The service starts when you sign in.' + NewLine +
      Space + 'The dos-win-mcp command is added to your PATH.' + NewLine + Space + 'No app, tray icon or shortcut.'
  else
    Result := Result + 'User mode:' + NewLine + MemoTasksInfo;
  if Migrating then
    Result := Result + NewLine + NewLine + 'The dos-win-mcp 0.2.0 service in ' + OldVenv +
      ' will be moved to this install.';
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'Mode', ModeName);
  SetPreviousData(PreviousDataKey, 'Port', Port);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Msg, Reply: String;
begin
  Result := '';
  if FileExists(PythonExe) then begin
    { Upgrade: stop what runs from the old files, on the port it was installed with. }
    CloseTray(TrayWasRunning);
    Msg := RunCli('service stop --port ' + GetPreviousData('Port', DefaultPort), Reply);
    if Msg <> '' then Log('Stopping the installed service before the upgrade: ' + Msg);
  end;
  Result := FilesInUse;
  if Result <> '' then begin
    Log(Result);
    if TrayWasRunning then RestartTray;
    Result := Result + #13#10 + 'Setup has not changed anything.';
  end;
end;

procedure CurStepChanged(Step: TSetupStep);
begin
  if Step <> ssPostInstall then Exit;
  Log('Mode: ' + ModeName + '. Port: ' + Port + '. Autostart: ' + IntToStr(Ord(WantAutostart)) +
    '. Tray at sign-in: ' + IntToStr(Ord(WantTrayAtSignIn)) + '. PATH: ' + IntToStr(Ord(WantPath)) + '.');
  WriteInstallRecord;
  SetUserPath(WantPath);
  if not WantTrayAtSignIn then RegDeleteValue(HKCU, RunKey, RunValue);
  ServiceSteps;
  { Interactive installs open the tray from the finished page instead. }
  if TrayWasRunning and IsUserMode and WizardSilent then RestartTray;
  if SetupErrors <> '' then
    SuppressibleMsgBox('dos-win-mcp was installed, but these steps need attention:' + #13#10#13#10 +
      SetupErrors, mbError, MB_OK, IDOK);
end;

procedure CurPageChanged(PageID: Integer);
var
  Text: String;
begin
  if PageID <> wpFinished then Exit;
  Text := 'Setup has installed dos-win-mcp.';
  if SetupErrors <> '' then Text := Text + #13#10#13#10 + 'These steps need attention:' + #13#10 + SetupErrors;
  if SetupNotes <> '' then Text := Text + #13#10 + SetupNotes;
  WizardForm.FinishedLabel.Caption := Text;
  WizardForm.FinishedLabel.AdjustHeight;
  WizardForm.RunList.Top := WizardForm.FinishedLabel.Top + WizardForm.FinishedLabel.Height + ScaleY(12);
end;

function GetCustomSetupExitCode: Integer;
begin
  { 9: installed, but a service or agent step failed. The setup log has the details. }
  Result := 0;
  if SetupErrors <> '' then Result := 9;
end;

{ ---- Uninstall ---- }

function InitializeUninstall: Boolean;
var
  Reason, Reply: String;
begin
  Result := ClaimInstaller;
  if not Result then Exit;
  if not RegQueryStringValue(HKCU, UninstallKey, 'Inno Setup CodeFile: Port', Port) or (Port = '') then
    Port := DefaultPort;
  CloseTray(TrayWasRunning);
  if RunCli(ServiceArgs('status'), Reply) = '' then begin
    ServiceWasRunning := JsonField(Reply, 'state') = 'running';
    ServiceTask := JsonField(Reply, 'task');
  end;
  Reason := RunCli(ServiceArgs('stop'), Reply);
  if Reason <> '' then Log(Reason);
  repeat
    Reason := FilesInUse;
    Result := Reason = '';
    if Result then Exit;
    Log(Reason);
  until SuppressibleMsgBox(Reason, mbError, MB_RETRYCANCEL, IDCANCEL) <> IDRETRY;
  { Cancelled: leave things as they were. }
  if ServiceWasRunning then RunCli(ServiceArgs('start'), Reply);
  if TrayWasRunning then RestartTray;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Msg, Reply, Report, Issues: String;
  Code: Integer;
begin
  if Step = usUninstall then begin
    Issues := '';
    { The clients package removes every registration it owns and reports the rest. }
    Msg := RunCli('clients uninstall', Reply);
    if Msg <> '' then begin
      Log(Msg);
      Report := JsonField(Reply, 'report');
      if Report <> '' then
        Issues := Issues + 'Some agent settings could not be cleaned up. See ' + Report + '.' + #13#10
      else if CliPresent then
        Issues := Issues + Msg + #13#10;
    end;
    Msg := RunCli(ServiceArgs('autostart off'), Reply);
    if Msg <> '' then Log(Msg);
    { The CLI has no command to delete the task; remove the one it reported by name. }
    if ServiceTask <> '' then begin
      Exec(ExpandConstant('{sys}\schtasks.exe'), '/Delete /TN "' + ServiceTask + '" /F', '',
        SW_HIDE, ewWaitUntilTerminated, Code);
      Log('schtasks /Delete ' + ServiceTask + ': exit code ' + IntToStr(Code));
      if (Code <> 0) and (TaskCommand(ServiceTask) <> '') then
        Issues := Issues + 'Could not remove the scheduled task ' + ServiceTask +
          '. If it was registered with administrator rights, remove it in Task Scheduler as an administrator.' + #13#10;
    end;
    RegDeleteValue(HKCU, RunKey, RunValue);
    SetUserPath(False);
    DeleteFile(StateDir + '\install.json');
    if Issues <> '' then begin
      Log(Issues);
      SuppressibleMsgBox('dos-win-mcp is being removed, but:' + #13#10#13#10 + Issues, mbInformation, MB_OK, IDOK);
    end;
  end;
  if Step = usPostUninstall then begin
    Msg := 'Remove the dos-win-mcp logs, settings and recordings in ' + StateDir + '?';
    if DirExists(OldVenv) then Msg := Msg + ' This also removes the dos-win-mcp 0.2.0 venv in it.';
    if DirExists(StateDir) and not UninstallSilent and
       (MsgBox(Msg + #13#10 + 'Choose No to keep this folder.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES) then
      DelTree(StateDir, True, True, True);
  end;
end;
