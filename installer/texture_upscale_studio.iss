#define AppName "OpenXG2 Texture Upscale Studio"
#define AppVersion "1.1.0"
#define AppPublisher "OpenXG2 Project"
#define AppExeName "Texture Upscale Studio.exe"

[Setup]
AppId={{8B70D036-8689-4D30-9224-3D193A8A7EDB}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={localappdata}\Programs\OpenXG2 Texture Upscale Studio
DefaultGroupName=OpenXG2 Texture Upscale Studio
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=output
OutputBaseFilename=OpenXG2-Texture-Upscale-Studio-Setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
SetupIconFile=..\assets\icons\openxg2-upscaler.ico
UninstallDisplayIcon={app}\{#AppExeName}
CloseApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "build\payload\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\OpenXG2 Texture Upscale Studio"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"
Name: "{autoprograms}\Resume Last Unattended Run"; Filename: "{app}\Texture Upscale Worker.exe"; Parameters: "--resume-latest"; WorkingDir: "{app}"
Name: "{autoprograms}\Automatic Texture Sweep"; Filename: "{app}\Texture Asset Sweep.exe"; Parameters: "--open-browser"; WorkingDir: "{app}"
Name: "{autodesktop}\OpenXG2 Texture Upscale Studio"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch OpenXG2 Texture Upscale Studio"; Flags: nowait postinstall skipifsilent
