; Makes BeRightBackSetup.exe from the app folder: iscc /DVersion=2.1.0 packaging\installer.iss
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6C0D3B52-7B0E-4E53-9A52-7F0B7B1C2A60}
AppName=Be Right Back
AppVersion={#Version}
DefaultDirName={autopf}\Be Right Back
DisableProgramGroupPage=yes
DisableDirPage=yes
; Version 2.0 was called Laptop Guard and had its own folder.
UsePreviousAppDir=no
; Installs for this user only, so nobody needs an administrator password.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=..\dist
OutputBaseFilename=BeRightBackSetup
SetupIconFile=..\laptop_guard\icon.ico
UninstallDisplayIcon={app}\BeRightBack.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[Tasks]
Name: desktop; Description: "Put a shortcut on the desktop"

[InstallDelete]
; Files of the previous version that this one no longer has.
Type: filesandordirs; Name: "{app}\_internal"
; Version 2.0, under its old name.
Type: filesandordirs; Name: "{autopf}\Laptop Guard"
Type: files; Name: "{autoprograms}\Laptop Guard.lnk"
Type: files; Name: "{autodesktop}\Laptop Guard.lnk"

[Files]
Source: "..\dist\BeRightBack\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Be Right Back"; Filename: "{app}\BeRightBack.exe"
Name: "{autodesktop}\Be Right Back"; Filename: "{app}\BeRightBack.exe"; Tasks: desktop

[Registry]
; The app itself switches "Start with Windows" on and off; this only cleans it up.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Be Right Back"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\BeRightBack.exe"; Description: "Open Be Right Back"; Flags: nowait postinstall skipifsilent

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

{ Version 2.0 was called Laptop Guard. Closes it and takes over its settings, pictures and logs. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  OldData, NewData: String;
  Code, Attempt: Integer;
begin
  Result := '';
  OldData := ExpandConstant('{localappdata}\Laptop Guard');
  NewData := ExpandConstant('{localappdata}\Be Right Back');
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM LaptopGuard.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if not DirExists(OldData) or DirExists(NewData) then
    exit;
  for Attempt := 1 to 20 do begin
    if RenameFile(OldData, NewData) then
      exit;
    Sleep(500);  { Windows needs a moment to let go of the files. }
  end;
  Result := 'Your settings from Laptop Guard could not be moved. Close any window that shows its pictures or logs, then try again.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and RegValueExists(HKCU, RunKey, 'Laptop Guard') then begin
    RegWriteStringValue(HKCU, RunKey, 'Be Right Back', ExpandConstant('"{app}\BeRightBack.exe" --hidden'));
    RegDeleteValue(HKCU, RunKey, 'Laptop Guard');
  end;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Data: String;
begin
  Data := ExpandConstant('{localappdata}\Be Right Back');
  if (Step = usPostUninstall) and DirExists(Data) and not UninstallSilent then
    if MsgBox('Also delete your settings and the pictures that Be Right Back saved?', mbConfirmation, MB_YESNO) = IDYES then
      DelTree(Data, True, True, True);
end;
