#define AppName "OpenXG2 Launcher"
#define AppVersion "1.1.0"
#define AppPublisher "OpenXG2 Project"
#define AppExeName "OpenXG2 Launcher.exe"

[Setup]
AppId={{AF61925D-B75E-4C95-BC5B-B095D8596A36}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={code:GetDefaultGameDir}
UsePreviousAppDir=yes
DisableProgramGroupPage=yes
DefaultGroupName=OpenXG2
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
OutputDir=output
OutputBaseFilename=OpenXG2-Launcher-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
SetupIconFile=..\assets\icons\openxg2-launcher.ico
UninstallDisplayIcon={app}\{#AppExeName}
CloseApplications=yes
RestartApplications=no
ChangesAssociations=no
CreateUninstallRegKey=yes
Uninstallable=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "launcher-build\payload\OpenXG2 Launcher.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher-build\payload\DDraw.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher-build\payload\dxwrapper.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher-build\payload\dxwrapper.ini"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher-build\payload\openxg2_window.dll"; DestDir: "{app}"; Flags: ignoreversion
Source: "launcher-build\payload\OPENXG2_LAUNCHER.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\OpenXG2 Launcher"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\OpenXG2 Documentation"; Filename: "{app}\OPENXG2_LAUNCHER.md"
Name: "{autodesktop}\OpenXG2 Launcher"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\OpenXG2"; ValueType: string; ValueName: "GameDir"; ValueData: "{app}"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#AppExeName}"; Parameters: "--set-resolution {code:GetSelectedResolution} --game-dir ""{app}"""; StatusMsg: "Saving the OpenXG2 display resolution..."; Flags: runhidden waituntilterminated
Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Description: "Launch OpenXG2"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: files; Name: "{app}\openxg2-window.log"
Type: files; Name: "{app}\dxwrapper-xg2pc.log"
Type: files; Name: "{app}\openxg2_dxwrapper_manifest.json"
Type: files; Name: "{app}\openxg2_launcher_manifest.json"
Type: files; Name: "{app}\openxg2_full_install_manifest.json"
Type: files; Name: "{app}\openxg2_setup.ini"
Type: files; Name: "{app}\openxg2-texture-pack.flag"
Type: files; Name: "{app}\openxg2-trace-pipeline.flag"
Type: files; Name: "{app}\openxg2-trace-d3d9.flag"

[Code]
var
  BackupRoot: string;
  BackupState: string;
  ResolutionPage: TWizardPage;
  ResolutionCombo: TNewComboBox;

function NormalizePath(Value: string): string;
begin
  Result := Value;
  StringChangeEx(Result, '/', '\', True);
  Result := RemoveBackslashUnlessRoot(Result);
end;

function IsRetailGameDir(Value: string): Boolean;
begin
  Result := FileExists(AddBackslash(Value) + 'xg2pc.exe') and
    FileExists(AddBackslash(Value) + 'Play Extreme G-2.exe');
end;

function SteamCandidate(SteamRoot: string): string;
begin
  SteamRoot := NormalizePath(SteamRoot);
  Result := AddBackslash(SteamRoot) + 'steamapps\common\Extreme-G 2';
end;

function GetDefaultGameDir(Param: string): string;
var
  SavedDir: string;
  SteamRoot: string;
  Candidate: string;
begin
  if RegQueryStringValue(HKCU, 'Software\OpenXG2', 'GameDir', SavedDir) and
    IsRetailGameDir(SavedDir) then
  begin
    Result := NormalizePath(SavedDir);
    Exit;
  end;

  if RegQueryStringValue(HKCU, 'Software\Valve\Steam', 'SteamPath', SteamRoot) then
  begin
    Candidate := SteamCandidate(SteamRoot);
    if IsRetailGameDir(Candidate) then
    begin
      Result := Candidate;
      Exit;
    end;
  end;

  if RegQueryStringValue(HKLM32, 'Software\Valve\Steam', 'InstallPath', SteamRoot) then
  begin
    Candidate := SteamCandidate(SteamRoot);
    if IsRetailGameDir(Candidate) then
    begin
      Result := Candidate;
      Exit;
    end;
  end;

  Candidate := ExpandConstant('{pf32}\Steam\steamapps\common\Extreme-G 2');
  Result := Candidate;
end;

function IsResolutionValue(Value: string): Boolean;
var
  Separator: Integer;
  Width: Integer;
  Height: Integer;
begin
  StringChangeEx(Value, ' ', '', True);
  Value := Lowercase(Value);
  Separator := Pos('x', Value);
  if Separator <= 1 then
  begin
    Result := False;
    Exit;
  end;
  Width := StrToIntDef(Copy(Value, 1, Separator - 1), 0);
  Height := StrToIntDef(Copy(Value, Separator + 1, Length(Value)), 0);
  Result := (Separator > 1) and (Width >= 320) and (Width <= 7680) and
    (Height >= 200) and (Height <= 4320);
end;

function ReadLauncherSetting(Key: string): string;
var
  Lines: TArrayOfString;
  Index: Integer;
  Separator: Integer;
  Name: string;
  Path: string;
begin
  Result := '';
  Path := ExpandConstant('{localappdata}\OpenXG2\launcher.ini');
  if not LoadStringsFromFile(Path, Lines) then
    Exit;

  for Index := 0 to GetArrayLength(Lines) - 1 do
  begin
    Separator := Pos('=', Lines[Index]);
    if Separator > 1 then
    begin
      Name := Trim(Copy(Lines[Index], 1, Separator - 1));
      if CompareText(Name, Key) = 0 then
      begin
        Result := Trim(Copy(Lines[Index], Separator + 1, Length(Lines[Index])));
        Exit;
      end;
    end;
  end;
end;

procedure SelectResolution(Value: string);
var
  Index: Integer;
begin
  if not IsResolutionValue(Value) then
    Value := '1920x1080';

  for Index := 0 to ResolutionCombo.Items.Count - 1 do
  begin
    if CompareText(ResolutionCombo.Items[Index], Value) = 0 then
    begin
      ResolutionCombo.ItemIndex := Index;
      Exit;
    end;
  end;

  ResolutionCombo.Items.Add(Value);
  ResolutionCombo.ItemIndex := ResolutionCombo.Items.Count - 1;
end;

function GetSelectedResolution(Param: string): string;
begin
  if (ResolutionCombo <> nil) and (ResolutionCombo.ItemIndex >= 0) then
    Result := ResolutionCombo.Items[ResolutionCombo.ItemIndex]
  else
    Result := '1920x1080';
end;

procedure InitializeWizard;
var
  RequestedBackupRoot: string;
  RequestedResolution: string;
  SavedWidth: string;
  SavedHeight: string;
  ResolutionLabel: TNewStaticText;
begin
  RequestedBackupRoot := ExpandConstant('{param:BACKUPROOT|}');
  if RequestedBackupRoot <> '' then
    BackupRoot := NormalizePath(RequestedBackupRoot)
  else
    BackupRoot := ExpandConstant('{localappdata}\OpenXG2\LauncherInstallerBackup');
  BackupState := AddBackslash(BackupRoot) + 'backup-state.ini';
  WizardForm.SelectDirLabel.Caption :=
    'Select the existing Extreme-G 2 retail game folder. Setup verifies the original game before installing OpenXG2.';

  ResolutionPage := CreateCustomPage(
    wpSelectDir,
    'Display resolution',
    'Choose the resolution OpenXG2 should use when it launches the game.');
  ResolutionLabel := TNewStaticText.Create(ResolutionPage);
  ResolutionLabel.Parent := ResolutionPage.Surface;
  ResolutionLabel.Caption := 'Initial game resolution:';
  ResolutionLabel.Left := 0;
  ResolutionLabel.Top := 16;
  ResolutionLabel.AutoSize := True;

  ResolutionCombo := TNewComboBox.Create(ResolutionPage);
  ResolutionCombo.Parent := ResolutionPage.Surface;
  ResolutionCombo.Left := 0;
  ResolutionCombo.Top := ResolutionLabel.Top + ResolutionLabel.Height + 8;
  ResolutionCombo.Width := ScaleX(260);
  ResolutionCombo.Style := csDropDownList;
  ResolutionCombo.Items.Add('800x600');
  ResolutionCombo.Items.Add('1024x768');
  ResolutionCombo.Items.Add('1280x720');
  ResolutionCombo.Items.Add('1280x800');
  ResolutionCombo.Items.Add('1280x1024');
  ResolutionCombo.Items.Add('1366x768');
  ResolutionCombo.Items.Add('1440x900');
  ResolutionCombo.Items.Add('1600x900');
  ResolutionCombo.Items.Add('1680x1050');
  ResolutionCombo.Items.Add('1920x1080');
  ResolutionCombo.Items.Add('1920x1200');
  ResolutionCombo.Items.Add('2560x1440');
  ResolutionCombo.Items.Add('3440x1440');
  ResolutionCombo.Items.Add('3840x2160');

  RequestedResolution := ExpandConstant('{param:RESOLUTION|}');
  if RequestedResolution = '' then
  begin
    SavedWidth := ReadLauncherSetting('ResolutionWidth');
    SavedHeight := ReadLauncherSetting('ResolutionHeight');
    if (SavedWidth <> '') and (SavedHeight <> '') then
      RequestedResolution := SavedWidth + 'x' + SavedHeight;
  end;
  SelectResolution(RequestedResolution);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    if not IsRetailGameDir(WizardDirValue) then
    begin
      MsgBox(
        'This folder does not contain xg2pc.exe and Play Extreme G-2.exe.' + #13#10 + #13#10 +
        'Select the installed Extreme-G 2 retail folder. The original game is required and is not included in OpenXG2 Setup.',
        mbError,
        MB_OK);
      Result := False;
    end;
  end;
end;

procedure BackupManagedFile(Name: string);
var
  CurrentFile: string;
  LegacyBackup: string;
  BackupFile: string;
  SourceFile: string;
begin
  CurrentFile := AddBackslash(WizardDirValue) + Name;
  LegacyBackup := ExpandConstant('{localappdata}\OpenXG2\SteamGraphicsBackup\') + Name;
  BackupFile := AddBackslash(BackupRoot) + Name;

  if FileExists(LegacyBackup) then
    SourceFile := LegacyBackup
  else
    SourceFile := CurrentFile;

  if FileExists(SourceFile) then
  begin
    if not CopyFile(SourceFile, BackupFile, False) then
      RaiseException('Could not back up ' + Name + ' to ' + BackupFile);
    SetIniString('Files', Name, '1', BackupState);
  end
  else
    SetIniString('Files', Name, '0', BackupState);
end;

procedure PrepareBackup;
var
  LauncherSave: string;
  LegacyLauncherSave: string;
begin
  if FileExists(BackupState) then
    Exit;

  ForceDirectories(BackupRoot);
  BackupManagedFile('DDraw.dll');
  BackupManagedFile('D3DImm.dll');
  BackupManagedFile('dgVoodoo.conf');

  LauncherSave := AddBackslash(WizardDirValue) + 'LauncherSave.txt';
  LegacyLauncherSave := ExpandConstant('{localappdata}\OpenXG2\SteamGraphicsBackup\LauncherSave.txt');
  if FileExists(LegacyLauncherSave) then
    CopyFile(LegacyLauncherSave, AddBackslash(BackupRoot) + 'LauncherSave.txt', False)
  else if FileExists(LauncherSave) then
    CopyFile(LauncherSave, AddBackslash(BackupRoot) + 'LauncherSave.txt', False);

  SetIniString('Backup', 'GameDir', WizardDirValue, BackupState);
  SetIniString('Backup', 'Created', GetDateTimeString('yyyy-mm-dd hh:nn:ss', '-', ':'), BackupState);
end;

procedure RemoveConflictingLegacyFiles;
begin
  DeleteFile(AddBackslash(WizardDirValue) + 'D3DImm.dll');
  DeleteFile(AddBackslash(WizardDirValue) + 'dgVoodoo.conf');
  DeleteFile(AddBackslash(WizardDirValue) + 'openxg2-texture-pack.flag');
  DeleteFile(AddBackslash(WizardDirValue) + 'openxg2-trace-pipeline.flag');
  DeleteFile(AddBackslash(WizardDirValue) + 'openxg2-trace-d3d9.flag');
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    PrepareBackup;
    RemoveConflictingLegacyFiles;
  end
  else if CurStep = ssPostInstall then
  begin
    SetIniString('OpenXG2', 'Installed', GetDateTimeString('yyyy-mm-dd hh:nn:ss', '-', ':'),
      AddBackslash(WizardDirValue) + 'openxg2_setup.ini');
    SetIniString('OpenXG2', 'GameDir', WizardDirValue,
      AddBackslash(WizardDirValue) + 'openxg2_setup.ini');
    SetIniString('OpenXG2', 'BackupRoot', BackupRoot,
      AddBackslash(WizardDirValue) + 'openxg2_setup.ini');
  end;
end;

procedure RestoreManagedFile(Name: string; GameDir: string);
var
  BackupFile: string;
  Destination: string;
  Existed: Boolean;
begin
  BackupFile := AddBackslash(BackupRoot) + Name;
  Destination := AddBackslash(GameDir) + Name;
  Existed := GetIniString('Files', Name, '0', BackupState) = '1';
  if Existed and FileExists(BackupFile) then
    CopyFile(BackupFile, Destination, False)
  else
    DeleteFile(Destination);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  GameDir: string;
  LauncherSaveBackup: string;
begin
  if CurUninstallStep = usUninstall then
  begin
    BackupRoot := GetIniString(
      'OpenXG2',
      'BackupRoot',
      ExpandConstant('{localappdata}\OpenXG2\LauncherInstallerBackup'),
      AddBackslash(ExpandConstant('{app}')) + 'openxg2_setup.ini');
    BackupState := AddBackslash(BackupRoot) + 'backup-state.ini';
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    if not FileExists(BackupState) then
      Exit;

    GameDir := GetIniString('Backup', 'GameDir', ExpandConstant('{app}'), BackupState);
    RestoreManagedFile('DDraw.dll', GameDir);
    RestoreManagedFile('D3DImm.dll', GameDir);
    RestoreManagedFile('dgVoodoo.conf', GameDir);

    LauncherSaveBackup := AddBackslash(BackupRoot) + 'LauncherSave.txt';
    if FileExists(LauncherSaveBackup) then
      CopyFile(LauncherSaveBackup, AddBackslash(GameDir) + 'LauncherSave.txt', False);
  end;
end;
