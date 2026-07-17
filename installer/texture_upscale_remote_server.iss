#define AppName "OpenXG2 Remote Upscale Server"
#define AppVersion "1.0.0"
#define AppPublisher "OpenXG2 Project"
#define AppExeName "OpenXG2 Remote Upscale Server.exe"

[Setup]
AppId={{0D0D2D14-26A9-4E1D-BE54-F56734D566EA}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\OpenXG2 Remote Upscale Server
DefaultGroupName=OpenXG2 Remote Upscale Server
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=output
OutputBaseFilename=OpenXG2-Remote-Upscale-Server-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
SetupIconFile=..\assets\icons\openxg2-upscaler.ico
UninstallDisplayIcon={app}\{#AppExeName}
CloseApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "remote-build\payload\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\OpenXG2 Remote Upscale Server"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\OpenXG2 Remote - Install GPU Backend"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\setup_texture_pytorch_backend.ps1"""; WorkingDir: "{app}"
Name: "{autoprograms}\OpenXG2 Remote - Connection Info"; Filename: "{sys}\notepad.exe"; Parameters: """{localappdata}\OpenXG2\remote_upscale_server\connection-info.txt"""
Name: "{autodesktop}\OpenXG2 Remote Upscale Server"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch OpenXG2 Remote Upscale Server without a bundle"; Flags: nowait postinstall skipifsilent unchecked
