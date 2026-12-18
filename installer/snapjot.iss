; Snapjot installer (Inno Setup 6). Built by build.ps1, which passes /DAppVersion=<VERSION from snapjot.py>.
; Packs the PyInstaller one-folder build in build\dist\Snapjot.
; Snapjot was called Sidenote before 0.2.0. The AppId is the same, so installing it over Sidenote is an upgrade: one entry in Installed apps, the
; old program folder, shortcuts and startup entry are removed, and the program itself moves the data folder at its first start (store.move_old_folder).

#ifndef AppVersion
  #error Build with build.ps1 (it passes /DAppVersion)
#endif

#define AppIdText "{6F1B2C7E-3A54-4D0B-9E21-5B7A8C4D1F36}"
#define TaskbarPins "{userappdata}\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"

[Setup]
AppId={{6F1B2C7E-3A54-4D0B-9E21-5B7A8C4D1F36}
AppName=Snapjot
AppVersion={#AppVersion}
AppVerName=Snapjot {#AppVersion}
AppPublisher=AARROWdev
AppPublisherURL=https://github.com/AARROWdev/snapjot
; the folder of an earlier Snapjot install (a folder the person chose is kept), but not Sidenote's: that one is removed after the upgrade (DefaultDir)
DefaultDirName={code:DefaultDir}
UsePreviousAppDir=no
DefaultGroupName=Snapjot
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=force
RestartApplications=no
ChangesAssociations=yes
SetupIconFile=..\snapjot.ico
UninstallDisplayIcon={app}\Snapjot.exe
UninstallDisplayName=Snapjot
OutputDir=..\dist
OutputBaseFilename=SnapjotSetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Start Snapjot when I sign in to Windows (so the capture key always works)"; GroupDescription: "Startup:"; Flags: unchecked

[InstallDelete]
; the program's own files from an earlier version are removed first, so a file the new version dropped does not stay
Type: filesandordirs; Name: "{app}\_internal"
; the shortcuts of the program under its old name (Sidenote, before 0.2.0)
Type: files; Name: "{autoprograms}\Sidenote.lnk"
Type: files; Name: "{autoprograms}\Sidenote Editor.lnk"
Type: files; Name: "{autodesktop}\Sidenote.lnk"
Type: files; Name: "{autodesktop}\Sidenote Editor.lnk"

[Files]
Source: "..\build\dist\Snapjot\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; THIRD-PARTY-NOTICES.md (the licenses of the bundled components) is in the program folder beside LICENSE

[Icons]
Name: "{autoprograms}\Snapjot"; Filename: "{app}\Snapjot.exe"; AppUserModelID: "Snapjot.Snapjot"
Name: "{autoprograms}\Snapjot Editor"; Filename: "{app}\Snapjot.exe"; Parameters: "--editor"; AppUserModelID: "Snapjot.Editor"
Name: "{autodesktop}\Snapjot"; Filename: "{app}\Snapjot.exe"; Tasks: desktopicon; AppUserModelID: "Snapjot.Snapjot"
Name: "{autodesktop}\Snapjot Editor"; Filename: "{app}\Snapjot.exe"; Parameters: "--editor"; Tasks: desktopicon; AppUserModelID: "Snapjot.Editor"
; a taskbar pin of the program under its old name keeps working: its shortcut (same file, so the pin stays) now starts Snapjot, with its icon. It was the
; person's own pin before, so uninstalling leaves the file (as for the pin of any program that was uninstalled; a reinstall makes it work again)
Name: "{#TaskbarPins}\Sidenote"; Filename: "{app}\Snapjot.exe"; IconFilename: "{app}\Snapjot.exe"; AppUserModelID: "Snapjot.Snapjot"; Flags: uninsneveruninstall; Check: OldPinExists('Sidenote.lnk')
Name: "{#TaskbarPins}\Sidenote Editor"; Filename: "{app}\Snapjot.exe"; Parameters: "--editor"; IconFilename: "{app}\Snapjot.exe"; AppUserModelID: "Snapjot.Editor"; Flags: uninsneveruninstall; Check: OldPinExists('Sidenote Editor.lnk')

[Registry]
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Snapjot"; ValueData: """{app}\Snapjot.exe"""; Flags: uninsdeletevalue; Tasks: startup
; a double-clicked project file opens in Snapjot: .snapjot, and .sidenote (a project file saved before the rename)
Root: HKA; Subkey: "Software\Classes\Snapjot.Project"; ValueType: string; ValueName: ""; ValueData: "Snapjot project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Snapjot.Project\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\Snapjot.exe"",0"
Root: HKA; Subkey: "Software\Classes\Snapjot.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\Snapjot.exe"" --open ""%1"""
Root: HKA; Subkey: "Software\Classes\.snapjot"; ValueType: string; ValueName: ""; ValueData: "Snapjot.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.snapjot\OpenWithProgids"; ValueType: string; ValueName: "Snapjot.Project"; ValueData: ""; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.sidenote"; ValueType: string; ValueName: ""; ValueData: "Snapjot.Project"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\.sidenote\OpenWithProgids"; ValueType: string; ValueName: "Snapjot.Project"; ValueData: ""; Flags: uninsdeletevalue

[Run]
Filename: "{app}\Snapjot.exe"; Description: "{cm:LaunchProgram,Snapjot}"; Flags: nowait postinstall skipifsilent

[Code]
#define SetupKey "Software\Snapjot\Setup"
#define UninstallKey "Software\Microsoft\Windows\CurrentVersion\Uninstall\" + AppIdText + "_is1"
#define OldRunning "SidenoteAppMutex,Global\SidenoteAppMutex"

var
  OldDir: string; // the folder of an earlier install (Sidenote's, before the rename), with a trailing backslash; '' when there is none or it is {app}
  PrevDir: string; // the folder of an earlier Snapjot install; '' when there is none

function OldPinExists(Name: string): Boolean;
begin
  Result := FileExists(ExpandConstant('{#TaskbarPins}\') + Name);
end;

function InitializeSetup(): Boolean;
var
  Where: string;
begin
  Result := True;
  OldDir := '';
  PrevDir := '';
  if RegQueryStringValue(HKEY_CURRENT_USER, '{#UninstallKey}', 'InstallLocation', Where) and (Where <> '') then
    if FileExists(AddBackslash(Where) + 'Sidenote.exe') then
      OldDir := AddBackslash(Where)
    else if not SameText(ExtractFileName(RemoveBackslash(Where)), 'Sidenote') then  // (Sidenote's own folder, its program deleted by hand: not kept)
      PrevDir := RemoveBackslash(Where);
  // Sidenote's folder that an earlier upgrade had to leave (Sidenote was still running then: RemoveOldProgram)
  if (OldDir = '') and RegQueryStringValue(HKEY_CURRENT_USER, '{#SetupKey}', 'OldProgramFolder', Where) and FileExists(AddBackslash(Where) + 'Sidenote.exe') then
    OldDir := AddBackslash(Where);
end;

function DefaultDir(Param: string): string;
begin
  if PrevDir <> '' then
    Result := PrevDir
  else
    Result := ExpandConstant('{autopf}\Snapjot');
end;

// The program under its old name may be running from its own folder: Restart Manager is told about it too, so CloseApplications closes it like Snapjot.
procedure RegisterExtraCloseApplicationsResources();
begin
  if OldDir <> '' then
    RegisterExtraCloseApplicationsResource(False, OldDir + 'Sidenote.exe');
end;

// The old program folder: only the files an install of Sidenote put there are deleted (never the whole folder, in case the person keeps something of
// their own in it), then the folder itself if that left it empty. While Sidenote still runs (the person chose not to close it) nothing of it is touched:
// the folder is remembered, and the next Setup or the uninstaller removes it.
procedure RemoveOldProgram();
begin
  if (OldDir = '') or SameText(RemoveBackslash(OldDir), ExpandConstant('{app}')) then
    exit;
  if CheckForMutexes('{#OldRunning}') then
  begin
    RegWriteStringValue(HKEY_CURRENT_USER, '{#SetupKey}', 'OldProgramFolder', RemoveBackslash(OldDir));
    exit;
  end;
  RegDeleteValue(HKEY_CURRENT_USER, '{#SetupKey}', 'OldProgramFolder');
  RegDeleteKeyIfEmpty(HKEY_CURRENT_USER, '{#SetupKey}');
  RegDeleteKeyIfEmpty(HKEY_CURRENT_USER, 'Software\Snapjot');
  DelTree(OldDir + '_internal', True, True, True);
  DelTree(OldDir + 'LICENSES', True, True, True);
  DeleteFile(OldDir + 'Sidenote.exe');
  DeleteFile(OldDir + 'README.md');
  DeleteFile(OldDir + 'LICENSE');
  DeleteFile(OldDir + 'THIRD-PARTY-NOTICES.md');
  DeleteFile(OldDir + 'Inter-OFL-LICENSE.txt');
  DeleteFile(OldDir + 'unins000.exe');
  DeleteFile(OldDir + 'unins000.dat');
  RemoveDir(RemoveBackslash(OldDir));
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    // the startup entry of the old name goes; the new one is written by the startup task (ticked again on an upgrade if it was ticked before)
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Sidenote');
    // the Run value (start when signed in) is removed when the task is not ticked, so a reinstall without it does not leave it in place
    if not WizardIsTaskSelected('startup') then
      RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Snapjot');
    RemoveOldProgram();
  end;
end;

// Snapjot holds "SnapjotAppMutex" while it runs. Setup does not use it as AppMutex (that would stop Setup and ask the person
// to close Snapjot by hand, before CloseApplications could do it, and abort a silent upgrade): Setup closes it through
// CloseApplications. The uninstaller does not, so it refuses to start until Snapjot is closed instead of leaving a half-removed folder. Captures in
// %LOCALAPPDATA%\Snapjot are the person's own files and are left in place.
function InitializeUninstall(): Boolean;
begin
  Result := True;
  while Result and CheckForMutexes('SnapjotAppMutex,Global\SnapjotAppMutex') do
    if UninstallSilent or (MsgBox('Snapjot is running. Close it (right-click its icon near the clock, Quit), then click OK to uninstall.',
                                  mbError, MB_OKCANCEL) <> IDOK) then
      Result := False;
end;

// Sidenote's folder that an upgrade had to leave (RemoveOldProgram) goes with the program; if Sidenote runs even now, its folder stays and is forgotten,
// so nothing of Snapjot is left in the registry.
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Where: string;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    OldDir := '';
    if RegQueryStringValue(HKEY_CURRENT_USER, '{#SetupKey}', 'OldProgramFolder', Where) and FileExists(AddBackslash(Where) + 'Sidenote.exe') then
      OldDir := AddBackslash(Where);
    if OldDir <> '' then
      RemoveOldProgram();
    RegDeleteValue(HKEY_CURRENT_USER, '{#SetupKey}', 'OldProgramFolder');
    RegDeleteKeyIfEmpty(HKEY_CURRENT_USER, '{#SetupKey}');
    RegDeleteKeyIfEmpty(HKEY_CURRENT_USER, 'Software\Snapjot');
  end;
end;
