; Adapted from the Inno Setup scripts of a sister project by the same owner.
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
; The tray's updater copy, downloaded setups and their logs: removed also when the state folder is kept.
Type: filesandordirs; Name: "{localappdata}\dos-win-mcp\updates"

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
  { The tray's hidden window (TrayPaths.WindowName), which quits the tray on WM_CLOSE. }
  TrayWindowName = 'dos-win-mcp tray';
  WM_CLOSE = $0010;

var
  ModePage: TInputOptionWizardPage;
  ModeFromCommandLine, PreviousMode, Port, ServiceTask: String;
  SetupErrors, SetupNotes: String;
  TrayWasRunning, ServiceWasRunning, VenvPathRemoved: Boolean;
  { OpenCode, see SuspendOpenCode: the installed CLI knows the command; this run took our entry out of
    OpenCode's settings; the uninstaller has begun removing; and what OpenCodeAdvice may add when the
    files stay in use: why the entry could not be taken out, or which file still names dos-win-mcp. }
  OpenCodeAsked, OpenCodeOut, Removing: Boolean;
  { ReconnectAgents ran: the 0.2.0 venv is retired, and entries that start it are moved to this install.
    OpenCodeTried: this run has asked once to move OpenCode's, so it is not asked, or reported, again. }
  AgentsReconnected, OpenCodeTried: Boolean;
  OpenCodeNote: String;

function OpenForWrite(Name: String; Access, Share, Security, Disposition, Flags, Template: Cardinal): THandle;
  external 'CreateFileW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';
function CreateInstallerMutex(Security, InitialOwner: Cardinal; Name: String): THandle;
  external 'CreateMutexW@kernel32.dll stdcall';
function GetCurrentProcessId: Cardinal;
  external 'GetCurrentProcessId@kernel32.dll stdcall';
function TickCount: Cardinal;
  external 'GetTickCount@kernel32.dll stdcall';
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
{ Whether an earlier run of setup already made the 0.2.0 venv forward to an install. }
function VenvForwarded: Boolean;
var
  Head: AnsiString;
begin
  Result := LoadStringFromFile(OldVenv + '\Lib\site-packages\dos_win_mcp\server.py', Head) and
    (Pos('# dos-win-mcp: forwarder written by setup', String(Head)) = 1);
end;

{ A 0.2.0 pip install whose service this setup moves here. }
function Migrating: Boolean;
begin
  Result := (Port = DefaultPort) and FileExists(OldVenv + '\Scripts\pythonw.exe') and not VenvForwarded;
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

{ ---- One installer at a time (from the sister project's ClaimInstaller) ---- }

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
  C: Char;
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
    { The CLI writes ASCII only, so names outside it arrive as \uXXXX. }
    Q := 2;
    while (Q <= Length(S)) and (S[Q] <> '"') do begin
      if (S[Q] = '\') and (Q < Length(S)) then begin
        C := S[Q + 1];
        if C = 'u' then begin
          Result := Result + Chr(StrToIntDef('$' + Copy(S, Q + 2, 4), 63));
          Q := Q + 6;
        end else begin
          if C = 'n' then Result := Result + #10
          else if C = 'r' then Result := Result + #13
          else if C = 't' then Result := Result + #9
          else Result := Result + C;
          Q := Q + 2;
        end;
      end else begin
        Result := Result + S[Q];
        Q := Q + 1;
      end;
    end;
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

{ ---- Processes and files in use (from the sister project's KnownProcesses and FileInUse) ---- }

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

{ Python says whether it is the install's Python that is in use, where OpenCode may have a part. }
function FilesInUse(var Python: Boolean): String;
var
  Mine: Boolean;
begin
  Result := '';
  Python := (ProcessArgs('pythonw.exe', AppDir + '\python\pythonw.exe', Mine) <> '') or
     (ProcessArgs('python.exe', PythonExe, Mine) <> '') or
     FileInUse(AppDir + '\python\pythonw.exe') or FileInUse(PythonExe);
  if Python then
    Result := 'dos-win-mcp is still running from ' + AppDir + '. Quit Claude, ChatGPT and any other agent that has dos-win-mcp open, then retry.'
  else if (ProcessArgs(TrayExe, TrayPath, Mine) <> '') or FileInUse(TrayPath) then
    Result := 'Quit the dos-win-mcp tray app (right-click its icon, then Quit), then retry.';
end;

{ Milliseconds since Start, a TickCount. The counter starts over after 49 days: then only the time
  since that is counted, so a wait can come out longer, never endless. }
function ElapsedMs(Start: Cardinal): Cardinal;
begin
  Result := TickCount;
  if Result >= Start then Result := Result - Start;
end;

{ Whether OpenCode is what still runs this install's Python: 1 when one of those processes was started
  by OpenCode (a parent named OpenCode.exe or opencode-cli.exe, looked for a few levels up because an
  entry may start bin\dos-win-mcp.cmd, which starts the Python), 0 when each was started by something
  else, such as Claude, and -1 when that cannot be told: no process is seen, a parent is gone, or
  Windows does not say. }
function StartedByOpenCode: Integer;
var
  Locator, Wmi, Found, Process, Parents, Parent: Variant;
  I, Depth, Pid, Seen, Known: Integer;
  Exe, Name: String;
begin
  Result := -1;
  Seen := 0;
  Known := 0;
  try
    Locator := CreateOleObject('WbemScripting.SWbemLocator');
    Wmi := Locator.ConnectServer('.', 'root\cimv2');
    Found := Wmi.ExecQuery('SELECT ProcessId, ParentProcessId, ExecutablePath FROM Win32_Process ' +
      'WHERE Name = "pythonw.exe" OR Name = "python.exe"');
    for I := 0 to Found.Count - 1 do begin
      Process := Found.ItemIndex(I);
      if not VarIsNull(Process.ExecutablePath) then begin
        Exe := Process.ExecutablePath;
        if (CompareText(Exe, AppDir + '\python\pythonw.exe') = 0) or (CompareText(Exe, PythonExe) = 0) then begin
          Seen := Seen + 1;
          Pid := Process.ParentProcessId;
          for Depth := 1 to 6 do begin
            if Pid <= 0 then Break;
            Parents := Wmi.ExecQuery('SELECT Name, ParentProcessId FROM Win32_Process WHERE ProcessId = ' + IntToStr(Pid));
            if Parents.Count = 0 then Break;
            Parent := Parents.ItemIndex(0);
            Name := Parent.Name;
            if Depth = 1 then begin
              Known := Known + 1;
              Log('dos-win-mcp is still running, started by ' + Name + '.');
            end;
            if Pos('opencode', Lowercase(Name)) = 1 then begin
              Result := 1;
              Exit;
            end;
            Pid := Parent.ParentProcessId;
          end;
        end;
      end;
    end;
    if (Seen > 0) and (Known = Seen) then Result := 0;
  except
    Log('Could not tell what started dos-win-mcp: ' + GetExceptionMessage);
  end;
end;

{ What the files-in-use message adds about OpenCode. That OpenCode has not closed dos-win-mcp is said
  only when Windows shows it: with Claude connected as well, OpenCode's relay is gone a second after
  the entry leaves its settings and Claude's is what remains, and ending OpenCode's processes would
  help nobody. Where Windows does not say who started what remains, the sentence says "if". }
function OpenCodeAdvice: String;
var
  By: Integer;
begin
  Result := '';
  By := StartedByOpenCode;
  if By = 0 then Exit;
  if OpenCodeNote <> '' then
    Result := ' ' + OpenCodeNote
  else if OpenCodeOut and (By = 1) then
    Result := ' Setup took dos-win-mcp out of OpenCode''s settings, but OpenCode has not closed it. ' +
      'End OpenCode''s processes in Task Manager (OpenCode and opencode-cli), then retry.'
  else if OpenCodeOut then
    Result := ' Setup took dos-win-mcp out of OpenCode''s settings. If OpenCode is what still has it open, ' +
      'end OpenCode''s processes in Task Manager (OpenCode and opencode-cli), then retry.'
  else if By = 1 then
    Result := ' OpenCode has dos-win-mcp open, and keeps it open after its window is closed. ' +
      'End OpenCode''s processes in Task Manager (OpenCode and opencode-cli), then retry.';
end;

{ FilesInUse, after giving a service that was just stopped, and its script worker, up to ten
  seconds to exit: they take a moment after the port closes. With our entry just taken out of
  OpenCode's settings, up to thirty: OpenCode closes the relay a second or so after that, five at
  most. The time is measured, not counted in sleeps: each look costs some too. }
function FilesStillInUse: String;
var
  Start, Limit, Waited: Cardinal;
  Python: Boolean;
begin
  if OpenCodeOut then Limit := 30000 else Limit := 10000;
  Start := TickCount;
  repeat
    Result := FilesInUse(Python);
    if Result = '' then Exit;
    Waited := ElapsedMs(Start);
    if Waited >= Limit then Break;
    if Limit - Waited < 250 then Sleep(Limit - Waited) else Sleep(250);
  until False;
  if Python then Result := Result + OpenCodeAdvice;
end;

{ Close the tray the way an installer closes any app: WM_CLOSE to its top-level window
  (taskkill without /F), then end it if it is still there after five seconds. }
procedure CloseTray(var WasInMySession: Boolean);
var
  Args: String;
  Code: Integer;
  Start: Cardinal;
  Mine: Boolean;
  Wnd: HWND;
begin
  Args := ProcessArgs(TrayExe, TrayPath, WasInMySession);
  if Args = '' then Exit;
  { WM_CLOSE to the tray's hidden window quits it at once. taskkill sends WM_CLOSE to the windows it
    finds, and the main window only hides on WM_CLOSE, as it does for its close button. }
  Wnd := FindWindowByWindowName(TrayWindowName);
  if Wnd <> 0 then begin
    Log('Closing the tray app: WM_CLOSE to its window.');
    PostMessage(Wnd, WM_CLOSE, 0, 0);
  end else begin
    Log('Closing the tray app:' + Args);
    Exec(ExpandConstant('{sys}\taskkill.exe'), Args, '', SW_HIDE, ewWaitUntilTerminated, Code);
  end;
  Start := TickCount;
  repeat
    Sleep(250);
    if ProcessArgs(TrayExe, TrayPath, Mine) = '' then Exit;
  until ElapsedMs(Start) >= 5000;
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

{ Put the install's bin folder first on the user PATH (Add) or take it off. DropVenv also takes the 0.2.0 venv's
  Scripts off, so the bare "dos-win-mcp" command reaches this install; VenvPathRemoved records it. }
procedure SetUserPath(Add, DropVenv: Boolean);
var
  Old, New, Dir: String;
  Parts: TArrayOfString;
  I: Integer;
begin
  Dir := AppDir + '\bin';
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Old) then Old := '';
  New := '';
  if Add then New := Dir;
  if Old <> '' then begin
    Parts := StringSplit(Old, [';'], stAll);
    for I := 0 to GetArrayLength(Parts) - 1 do
      { Our own entry is already first, or is being removed. }
      if not SamePath(Parts[I], Dir) then begin
        if DropVenv and SamePath(Parts[I], OldVenv + '\Scripts') then begin
          VenvPathRemoved := True;
          Log('Removed ' + Parts[I] + ' (dos-win-mcp 0.2.0) from the user PATH.');
        end else begin
          if New <> '' then New := New + ';';
          New := New + Parts[I];
        end;
      end;
  end;
  if New = Old then Exit;
  if New = '' then
    RegDeleteValue(HKCU, 'Environment', 'Path')
  else if not RegWriteExpandStringValue(HKCU, 'Environment', 'Path', New) then
    AddError('Could not update your PATH.');
  if Add then Log('Put ' + Dir + ' first on the user PATH.') else Log('Removed ' + Dir + ' from the user PATH.');
end;

{ Uninstall: give the 0.2.0 venv its PATH entry back, at the end, if setup took it off. }
procedure RestoreVenvPath;
var
  Old: String;
begin
  if not RegQueryStringValue(HKCU, 'Environment', 'Path', Old) then Old := '';
  if Pos(Lowercase(OldVenv + '\Scripts'), Lowercase(Old)) > 0 then Exit;
  if (Old <> '') and (Old[Length(Old)] <> ';') then Old := Old + ';';
  if RegWriteExpandStringValue(HKCU, 'Environment', 'Path', Old + OldVenv + '\Scripts') then
    Log('Put ' + OldVenv + '\Scripts back on the user PATH.');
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

{ Whether the file names something in the folder Dir. }
function Mentions(FileName, Dir: String): Boolean;
var
  Text: AnsiString;
  S: String;
begin
  Result := False;
  if not FileExists(FileName) or not LoadStringFromFile(FileName, Text) then Exit;
  S := Lowercase(String(Text));
  StringChangeEx(S, '\\', '\', True);
  StringChangeEx(S, '/', '\', True);
  Result := Pos(Lowercase(Dir) + '\', S) > 0;
end;

{ ---- OpenCode: out of the way while the files are replaced or removed ---- }

{ OpenCode's background server outlives its window and keeps our relay, and so this install's Python,
  open. Quitting OpenCode does not help; it closes the relay within seconds of our entry leaving its
  settings. So the installed CLI takes the entry out before the files-in-use check ("clients suspend",
  which records what it took) and puts it back as it was afterwards ("clients resume"). The record is
  in the state folder, so the next setup finishes what one that died could not. }

{ Whether the file names dos-win-mcp in any form: the install folder, bin\dos-win-mcp.cmd, the bare
  command from PATH, or the Python module (-m dos_win_mcp). With Dir, whether it names something in
  that folder. }
function NamesUs(FileName, Dir: String): Boolean;
var
  Text: AnsiString;
  S: String;
begin
  if Dir <> '' then begin
    Result := Mentions(FileName, Dir);
    Exit;
  end;
  Result := False;
  if not FileExists(FileName) or not LoadStringFromFile(FileName, Text) then Exit;
  S := Lowercase(String(Text));
  Result := (Pos('dos-win-mcp', S) > 0) or (Pos('dos_win_mcp', S) > 0);
end;

{ The opencode.json or opencode.jsonc that names something in Dir, or dos-win-mcp in any form when
  Dir is '', wherever these variables put OpenCode's folder; '' when neither does. }
function OpenCodeFileNaming(Dir: String): String;
var
  Folder: String;
begin
  Folder := GetEnv('OPENCODE_CONFIG_DIR');
  if Folder = '' then begin
    Folder := GetEnv('XDG_CONFIG_HOME');
    if Folder = '' then Folder := ExpandConstant('{%USERPROFILE}\.config');
    Folder := Folder + '\opencode';
  end;
  Result := Folder + '\opencode.json';
  if not NamesUs(Result, Dir) then Result := Folder + '\opencode.jsonc';
  if not NamesUs(Result, Dir) then Result := '';
end;

{ Take our entry out of OpenCode's settings, with the CLI that is installed now. OpenCodeNote is what
  OpenCodeAdvice may add if the files stay in use all the same; nothing here is an error by itself, and
  on a computer whose OpenCode settings do not name dos-win-mcp the note stays empty. }
procedure SuspendOpenCode;
var
  Msg, Reply, Named: String;
begin
  OpenCodeNote := '';
  Msg := RunCli('clients suspend', Reply);
  OpenCodeAsked := JsonField(Reply, 'changed') <> '';
  OpenCodeOut := JsonField(Reply, 'changed') = 'true';
  { The CLI's own sentence names what stood in the way, a settings file or something else, and what to
    do about it. Whether OpenCode has dos-win-mcp at all is then not known, so the note does not say so. }
  if (Msg <> '') and OpenCodeAsked then
    OpenCodeNote := 'If OpenCode has dos-win-mcp, it keeps it open after its window is closed, and setup could not ' +
      'take it out of OpenCode''s settings. ' + JsonField(Reply, 'message');
  if OpenCodeOut or (OpenCodeNote <> '') then Exit;
  { Nothing was taken out, and OpenCode's settings still name dos-win-mcp: an entry the CLI does not
    take for its own (one that starts bin\dos-win-mcp.cmd, or has another name), or any entry at all
    when the installed dos-win-mcp is from before it knew OpenCode and has no such command. }
  Named := OpenCodeFileNaming('');
  if Named = '' then Exit;
  OpenCodeNote := 'OpenCode keeps the servers it starts open after its window is closed, and ' + Named +
    ' names dos-win-mcp. ';
  if OpenCodeAsked then
    OpenCodeNote := OpenCodeNote + 'If a server in that file starts this install, remove it there, then retry.'
  else
    OpenCodeNote := OpenCodeNote + 'The installed dos-win-mcp is too old to take it out itself: remove the ' +
      'dos-win-mcp server from that file, then retry. Afterwards run "dos-win-mcp clients connect opencode-desktop".';
end;

{ Put back what SuspendOpenCode took out, in this run or in one that died. Returns '' when nothing is
  left out, otherwise what went wrong, for the user.

  "clients resume" fails only when an entry is on record as taken out and could not go back, so its
  failure is OpenCode's to be named for. A run that gives no reply at all (the Python did not start)
  is about OpenCode only when this run took the entry out; otherwise it is logged and no more, as
  on a computer that never had OpenCode. }
function ResumeOpenCode: String;
var
  Reply: String;
begin
  Result := RunCli('clients resume', Reply);
  if Result = '' then begin
    OpenCodeOut := False;
    Exit;
  end;
  if (JsonField(Reply, 'changed') = '') and not OpenCodeOut then begin
    Log('Nothing was taken out of OpenCode''s settings in this run, so this is not reported: ' + Result);
    Result := '';
    Exit;
  end;
  if JsonField(Reply, 'message') <> '' then Result := JsonField(Reply, 'message');
  Result := 'Setup took dos-win-mcp out of OpenCode''s settings and could not put it back. ' + Result;
  Log(Result);
end;

{ What to do about it. Quiet says which install the person is left with: a quiet one has no app to
  open. The caller knows: this run's mode once the files are in, the installed mode when setup
  refuses, and the recorded mode in the uninstaller, which has no mode page. Connect puts back what
  is on record before it does anything else. }
function ConnectOpenCodeAgain(Quiet: Boolean): String;
begin
  if Quiet then Result := ' Run "dos-win-mcp clients connect opencode-desktop".'
  else Result := ' Open dos-win-mcp, Agents, and choose Connect for OpenCode.';
end;

{ Whether the install being removed is a quiet one, from what setup recorded. }
function UninstallingQuiet: Boolean;
var
  Mode: String;
begin
  Result := RegQueryStringValue(HKCU, UninstallKey, 'Inno Setup CodeFile: Mode', Mode) and (Mode = 'quiet');
end;

{ ---- 0.2.0 migration: agents whose configuration still starts the old venv ---- }

function MentionsOldVenv(FileName: String): Boolean;
begin
  Result := Mentions(FileName, OldVenv);
end;

procedure Reconnect(Id, Where: String);
var
  Msg, Reply: String;
begin
  Msg := RunCli('clients connect ' + Id + ' --port ' + Port, Reply);
  if Msg = '' then
    Log('Connected ' + Id + ' to this install in place of the 0.2.0 venv (' + Where + ').')
  else if (Id = 'opencode-desktop') and (JsonField(Reply, 'error') = 'not_installed') then
    { OpenCode's CLI reads the same file, and without the desktop app there is nothing to connect. The
      entry goes on working: the venv's dos-win-mcp.exe now starts this install. Not a failure. }
    Log('OpenCode Desktop is not installed, so the entry in ' + Where + ' stays as it is. It starts this install ' +
      'through the 0.2.0 venv.')
  else if IsQuietMode then
    AddError(Id + ' still starts dos-win-mcp from the old venv (' + Where + '). Fix its entry, then run "dos-win-mcp clients connect ' + Id + '". ' + Msg)
  else
    AddError(Id + ' still starts dos-win-mcp from the old venv (' + Where + '). Fix its entry, then open dos-win-mcp, Agents, and choose Connect. ' + Msg);
end;

{ OpenCode's entry, when it starts the 0.2.0 venv: connect it to this install. The entry keeps its
  file and its other keys; only what it starts changes. Asked once in a run: ReconnectAgents calls
  this, and ssPostInstall again for an entry that was out of the file the first time, so an entry
  that could not be moved would otherwise be reported twice. }
procedure ReconnectOpenCode;
var
  File: String;
begin
  if OpenCodeTried then Exit;
  File := OpenCodeFileNaming(OldVenv);
  if File = '' then Exit;
  OpenCodeTried := True;
  Reconnect('opencode-desktop', File);
end;

procedure ReconnectAgents;
var
  Entry: TFindRec;
  Codex, File: String;
  Claude: Boolean;
begin
  AgentsReconnected := True;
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

  { If setup took OpenCode's entry out for this upgrade, it is not in the file now: ssPostInstall
    comes back to it once the entry is in again. }
  ReconnectOpenCode;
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

{ The installing user's SID, from the task name dos-win-mcp-<SID>-<port> that the CLI reported. }
function TaskSid: String;
var
  Suffix: String;
begin
  Result := '';
  Suffix := '-' + Port;
  if (Pos('dos-win-mcp-S-', ServiceTask) = 1) and
     (Copy(ServiceTask, Length(ServiceTask) - Length(Suffix) + 1, Length(Suffix)) = Suffix) then
    Result := Copy(ServiceTask, Length('dos-win-mcp-') + 1,
      Length(ServiceTask) - Length('dos-win-mcp-') - Length(Suffix));
end;

{ Run autostart and restart once with administrator rights. Windows asks the user. --expect-sid makes
  both refuse to act if the person who answers the prompt elevates as another account, whose task
  would then run this user's code. }
{ Run service commands (each like 'restart') once with administrator rights; Windows asks the user.
  Returns what they printed, or '' when they did not run. Each passes --expect-sid, so it changes
  nothing if the prompt is approved as another account. }
function RunElevated(Commands: array of String): String;
var
  Code, I: Integer;
  Py, Logged, Params, Sid: String;
  Lines: AnsiString;
begin
  Result := '';
  Sid := TaskSid;
  if Sid = '' then begin
    Log('Not elevating: the service task''s owner is unknown (' + ServiceTask + ').');
    Exit;
  end;
  Py := '"' + PythonExe + '" -I -B -m dos_win_mcp ';
  Logged := AddBackslash(GetTempDir) + 'dos-win-mcp-elevated-' + IntToStr(GetCurrentProcessId) + '.log';
  DeleteFile(Logged);
  Params := '';
  for I := 0 to GetArrayLength(Commands) - 1 do begin
    if Params <> '' then Params := Params + ' & ';
    Params := Params + Py + ServiceArgs(Commands[I]) + ' --json --expect-sid ' + Sid + ' >> "' + Logged + '" 2>&1';
  end;
  if not ShellExec('runas', ExpandConstant('{cmd}'), '/S /C "' + Params + '"', AppDir, SW_HIDE,
                   ewWaitUntilTerminated, Code) then begin
    Log('The elevated command did not run: ' + SysErrorMessage(Code));
    Exit;
  end;
  if LoadStringFromFile(Logged, Lines) then Result := String(Lines);
  DeleteFile(Logged);
  Log('Elevated service commands: ' + Result);
end;

function WrongUserText: String;
begin
  Result := 'Administrator rights were given for another account, so nothing was changed. ' +
    'Approve the prompt as ' + GetUserNameString + '.';
end;

{ Run autostart and restart once with administrator rights. }
function RestartElevated(Switch: String): Boolean;
var
  Lines: String;
begin
  Lines := RunElevated(['autostart ' + Switch, 'restart']);
  Result := Lines <> '';
  if Pos('"wrong_user"', Lines) > 0 then begin
    AddError(WrongUserText);
    Result := False;
  end;
end;

{ After a migration no path may lead to 0.2.0's code: when it found the service down it re-registered
  the task for itself without a logon trigger. Take its Scripts off the user PATH (this install's bin
  is first), and make the venv's dos_win_mcp.server forward to this install, so its dos-win-mcp.exe,
  which SSH commands and agent settings may still name, runs 0.3.0. Uninstall puts it back. }
procedure RetireVenv;
var
  Msg, Reply: String;
begin
  if WantPath then SetUserPath(True, True);
  { The uninstall key's values were written before this step; record it there for the uninstaller. }
  if VenvPathRemoved then
    RegWriteStringValue(HKCU, UninstallKey, 'Inno Setup CodeFile: VenvPathRemoved', '1');
  Msg := RunCli('legacy forward', Reply);
  if Msg <> '' then begin
    AddError('Could not retire dos-win-mcp 0.2.0 in ' + OldVenv + ': ' + Msg);
    Exit;
  end;
  AddNote('dos-win-mcp 0.2.0''s commands now start this install. Keep its folder ' +
    '(%LOCALAPPDATA%\dos-win-mcp\venv) while an SSH command or an agent setting names a file in it.');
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
  RetireVenv;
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
  { A retired 0.2.0 venv forwards to this install's Python, which may have moved (/DIR). }
  if VenvForwarded then begin
    Msg := RunCli('legacy forward', Reply);
    if Msg <> '' then AddError('Could not point dos-win-mcp 0.2.0 in ' + OldVenv + ' at this install: ' + Msg);
  end;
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
  Result := '';
  if MemoDirInfo <> '' then Result := MemoDirInfo + NewLine + NewLine;
  if IsQuietMode then
    Result := Result + 'Quiet mode:' + NewLine + Space + 'The service starts when you sign in.' + NewLine +
      Space + 'The dos-win-mcp command is added to your PATH.' + NewLine + Space + 'No app, tray icon or shortcut.'
  else
    Result := Result + 'User mode:' + NewLine + MemoTasksInfo;
  if Migrating then
    Result := Result + NewLine + NewLine + 'dos-win-mcp 0.2.0:' + NewLine + Space +
      'Its service moves to this install, and its commands start this install.' + NewLine + Space +
      'Its folder: ' + OldVenv;
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'Mode', ModeName);
  SetPreviousData(PreviousDataKey, 'Port', Port);
  if VenvPathRemoved or (GetPreviousData('VenvPathRemoved', '') = '1') then
    SetPreviousData(PreviousDataKey, 'VenvPathRemoved', '1');
end;

{ Whether the folder has anything in it. }
function HasFiles(Dir: String): Boolean;
var
  Entry: TFindRec;
begin
  Result := False;
  if FindFirst(AddBackslash(Dir) + '*', Entry) then
    try
      repeat
        if (Entry.Name <> '.') and (Entry.Name <> '..') then begin
          Result := True;
          Exit;
        end;
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
end;

{ Setup replaces the python and tray folders whole, so it installs only into an empty folder or one
  that already holds dos-win-mcp (/DIR can name any folder). }
function FolderIsOurs: Boolean;
begin
  Result := not DirExists(AppDir) or not HasFiles(AppDir) or
    FileExists(AppDir + '\bin\dos-win-mcp.cmd') or
    FileExists(AppDir + '\python\Lib\site-packages\dos_win_mcp\__init__.py');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Msg, Reply, OldPort, LeftOut: String;
begin
  Result := '';
  if not FolderIsOurs then begin
    Result := AppDir + ' already holds other files, and setup would replace its python and tray folders. ' +
      'Choose an empty folder, or the folder dos-win-mcp is installed in.';
    Log(Result);
    Exit;
  end;
  OldPort := GetPreviousData('Port', DefaultPort);
  if FileExists(PythonExe) then begin
    { Upgrade: stop what runs from the old files, on the port it was installed with. OpenCode first:
      it needs a few seconds to close the relay, which the other steps then overlap. }
    SuspendOpenCode;
    CloseTray(TrayWasRunning);
    if RunCli('service status --port ' + OldPort, Reply) = '' then
      ServiceWasRunning := JsonField(Reply, 'state') = 'running';
    Msg := RunCli('service stop --port ' + OldPort, Reply);
    if Msg <> '' then Log('Stopping the installed service before the upgrade: ' + Msg);
  end;
  Result := FilesStillInUse;
  if Result <> '' then begin
    Log(Result);
    { Leave things as they were: the service runs again, and the tray if it ran. }
    if ServiceWasRunning then begin
      Msg := RunCli('service start --port ' + OldPort, Reply);
      if Msg <> '' then Log('Could not start the service again: ' + Msg) else Log('Started the service again.');
    end;
    LeftOut := '';
    if OpenCodeAsked then LeftOut := ResumeOpenCode;
    if TrayWasRunning then RestartTray;
    if LeftOut = '' then Result := Result + #13#10 + 'Setup has not changed anything.'
    else Result := Result + #13#10 + LeftOut + ConnectOpenCodeAgain(PreviousMode = 'quiet') + ' Setup has changed nothing else.';
  end;
end;

procedure CurStepChanged(Step: TSetupStep);
var
  LeftOut: String;
begin
  if Step <> ssPostInstall then Exit;
  Log('Mode: ' + ModeName + '. Port: ' + Port + '. Autostart: ' + IntToStr(Ord(WantAutostart)) +
    '. Tray at sign-in: ' + IntToStr(Ord(WantTrayAtSignIn)) + '. PATH: ' + IntToStr(Ord(WantPath)) + '.');
  WriteInstallRecord;
  SetUserPath(WantPath, False);
  if not WantTrayAtSignIn then RegDeleteValue(HKCU, RunKey, RunValue);
  ServiceSteps;
  { OpenCode's entry goes back once the service runs again: also one that a setup which died left out.
    With nothing on record the command does nothing and cannot fail, whatever else is in the state
    folder. The entry goes back as it was, so one that started the 0.2.0 venv still does: when this run
    moved the other agents off the venv, it now moves that entry too, which ReconnectAgents could not
    see while it was out. }
  if CliPresent then begin
    LeftOut := ResumeOpenCode;
    if LeftOut <> '' then AddError(LeftOut + ConnectOpenCodeAgain(IsQuietMode))
    else if AgentsReconnected then ReconnectOpenCode;
  end;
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

{ Setup failed or was cancelled after OpenCode's entry was taken out: put it back. If the installed
  Python is gone by now, the entry stays on record and the next setup puts it back. }
procedure DeinitializeSetup;
begin
  if OpenCodeOut then ResumeOpenCode;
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
  { OpenCode's entry leaves its settings first, so the wait below is for its relay too. }
  SuspendOpenCode;
  CloseTray(TrayWasRunning);
  if RunCli(ServiceArgs('status'), Reply) = '' then begin
    ServiceWasRunning := JsonField(Reply, 'state') = 'running';
    ServiceTask := JsonField(Reply, 'task');
  end;
  Reason := RunCli(ServiceArgs('stop'), Reply);
  if Reason <> '' then Log(Reason);
  repeat
    Reason := FilesStillInUse;
    Result := Reason = '';
    if Result then Exit;
    Log(Reason);
  until SuppressibleMsgBox(Reason, mbError, MB_RETRYCANCEL, IDCANCEL) <> IDRETRY;
  { Cancelled: leave things as they were. The two flags are cleared so that DeinitializeUninstall, which
    runs after this too, does not start either a second time. }
  if ServiceWasRunning then RunCli(ServiceArgs('start'), Reply);
  ServiceWasRunning := False;
  if OpenCodeAsked then begin
    Reason := ResumeOpenCode;
    if Reason <> '' then SuppressibleMsgBox(Reason + ConnectOpenCodeAgain(UninstallingQuiet), mbError, MB_OK, IDOK);
  end;
  if TrayWasRunning then RestartTray;
  TrayWasRunning := False;
end;

{ The uninstaller asks "Are you sure" after InitializeUninstall has stopped the service, closed the
  tray and taken OpenCode's entry out. "No" must leave things as they were: the service runs again if
  it ran, the entry goes back, and the tray opens again if it was open. Once removal has begun there
  is nothing to put back, and "clients uninstall" has dealt with OpenCode. }
procedure DeinitializeUninstall;
var
  Msg, Reply: String;
begin
  if Removing then Exit;
  if ServiceWasRunning then begin
    Msg := RunCli(ServiceArgs('start'), Reply);
    if Msg <> '' then Log('Could not start the service again: ' + Msg) else Log('Started the service again.');
  end;
  if OpenCodeOut then ResumeOpenCode;
  if TrayWasRunning then RestartTray;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Msg, Reply, Report, Issues: String;
begin
  if Step = usUninstall then begin
    Removing := True;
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
    { The CLI stops the service and deletes its scheduled task. }
    Msg := RunCli(ServiceArgs('remove'), Reply);
    { A task registered from an elevated prompt needs an elevated command to delete it. }
    if (Msg <> '') and (JsonField(Reply, 'error') = 'needs_admin') and not UninstallSilent and
       (MsgBox('dos-win-mcp''s scheduled task was registered with administrator rights. To remove it, ' +
          'Windows will ask once for administrator rights.', mbConfirmation, MB_OKCANCEL) = IDOK) then begin
      Reply := RunElevated(['remove']);
      if Pos('"wrong_user"', Reply) > 0 then Msg := WrongUserText
      else if TaskCommand(ServiceTask) = '' then Msg := '';
    end;
    if Msg <> '' then begin
      Log(Msg);
      if (ServiceTask = '') or (TaskCommand(ServiceTask) <> '') then
        Issues := Issues + 'Could not remove the dos-win-mcp scheduled task ' + ServiceTask + ': ' + Msg + #13#10;
    end;
    RegDeleteValue(HKCU, RunKey, RunValue);
    SetUserPath(False, False);
    { Give a retired 0.2.0 venv back its own code, and its PATH entry if setup took it off. }
    if DirExists(OldVenv) then begin
      Msg := RunCli('legacy restore', Reply);
      if Msg <> '' then
        Issues := Issues + 'Could not restore dos-win-mcp 0.2.0 in ' + OldVenv + ': ' + Msg + #13#10
      else if RegQueryStringValue(HKCU, UninstallKey, 'Inno Setup CodeFile: VenvPathRemoved', Reply) and
              (Reply = '1') then
        RestoreVenvPath;
    end;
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
