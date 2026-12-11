; Sidenote installer (Inno Setup 6). Built by build.ps1, which passes /DAppVersion=<VERSION from sidenote.py>.
; Packs the PyInstaller one-folder build in build\dist\Sidenote.

#ifndef AppVersion
  #error Build with build.ps1 (it passes /DAppVersion)
#endif

[Setup]
AppId={{6F1B2C7E-3A54-4D0B-9E21-5B7A8C4D1F36}
AppName=Sidenote
AppVersion={#AppVersion}
AppVerName=Sidenote {#AppVersion}
AppPublisher=AARROWdev
AppPublisherURL=https://github.com/AARROWdev/sidenote
DefaultDirName={autopf}\Sidenote
DefaultGroupName=Sidenote
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=force
RestartApplications=no
SetupIconFile=..\sidenote.ico
UninstallDisplayIcon={app}\Sidenote.exe
UninstallDisplayName=Sidenote
OutputDir=..\dist
OutputBaseFilename=SidenoteSetup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Start Sidenote when I sign in to Windows (so the capture key always works)"; GroupDescription: "Startup:"; Flags: unchecked

[InstallDelete]
; the program's own files from an earlier version are removed first, so a file the new version dropped does not stay
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\build\dist\Sidenote\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; THIRD-PARTY-NOTICES.md (the licenses of the bundled components) is in the program folder beside LICENSE

[Icons]
Name: "{autoprograms}\Sidenote"; Filename: "{app}\Sidenote.exe"; AppUserModelID: "Sidenote.Sidenote"
Name: "{autoprograms}\Sidenote Editor"; Filename: "{app}\Sidenote.exe"; Parameters: "--editor"; AppUserModelID: "Sidenote.Editor"
Name: "{autodesktop}\Sidenote"; Filename: "{app}\Sidenote.exe"; Tasks: desktopicon; AppUserModelID: "Sidenote.Sidenote"
Name: "{autodesktop}\Sidenote Editor"; Filename: "{app}\Sidenote.exe"; Parameters: "--editor"; Tasks: desktopicon; AppUserModelID: "Sidenote.Editor"

[Registry]
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Sidenote"; ValueData: """{app}\Sidenote.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Sidenote.exe"; Description: "{cm:LaunchProgram,Sidenote}"; Flags: nowait postinstall skipifsilent

[Code]
// The Run value (start when signed in) is removed when the task is not ticked, so a reinstall without it does not leave it in place.
procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and (not WizardIsTaskSelected('startup')) then
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Sidenote');
end;

// Sidenote holds "SidenoteAppMutex" while it runs. Setup does not use it as AppMutex (that would stop Setup and ask the person
// to close Sidenote by hand, before CloseApplications could do it, and abort a silent upgrade): Setup closes it through
// CloseApplications. The uninstaller does not, so it refuses to start until Sidenote is closed instead of leaving a half-removed folder. Captures in
// %LOCALAPPDATA%\Sidenote are the person's own files and are left in place.
function InitializeUninstall(): Boolean;
begin
  Result := True;
  while Result and CheckForMutexes('SidenoteAppMutex,Global\SidenoteAppMutex') do
    if UninstallSilent or (MsgBox('Sidenote is running. Close it (right-click its icon near the clock, Quit), then click OK to uninstall.',
                                  mbError, MB_OKCANCEL) <> IDOK) then
      Result := False;
end;
