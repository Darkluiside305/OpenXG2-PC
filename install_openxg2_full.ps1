param(
    [string]$GameDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [string]$SourceGameDir = "",
    [ValidateSet("800x600", "1024x768", "1280x720", "1280x800", "1280x960", "1280x1024", "1440x900", "1600x1200", "1680x1050", "1920x1080")]
    [string]$Resolution = "1920x1080",
    [switch]$TexturePack,
    [switch]$TracePipeline,
    [switch]$CreateShortcuts = $true,
    [switch]$Launch,
    [switch]$StopExisting
)

$ErrorActionPreference = "Stop"

function Require-File([string]$Path, [string]$Description) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "$Description was not found: $Path"
    }
}

$GameDir = [IO.Path]::GetFullPath($GameDir)
if ($SourceGameDir) {
    $SourceGameDir = [IO.Path]::GetFullPath($SourceGameDir)
}
$width, $height = $Resolution -split 'x' | ForEach-Object { [int]$_ }

Require-File (Join-Path $PSScriptRoot "install_pc_dxwrapper_steam.ps1") "DxWrapper installer"
Require-File (Join-Path $PSScriptRoot "install_openxg2_launcher.ps1") "OpenXG2 launcher installer"
Require-File (Join-Path $PSScriptRoot "third_party\dxwrapper-v1.7.8400.25\Stub\ddraw.dll") "DxWrapper DirectDraw stub"
Require-File (Join-Path $PSScriptRoot "third_party\dxwrapper-v1.7.8400.25\dxwrapper.dll") "DxWrapper runtime"

if ($SourceGameDir -and ((Resolve-Path $SourceGameDir).Path -ne (Resolve-Path $GameDir -ErrorAction SilentlyContinue).Path)) {
    Require-File (Join-Path $SourceGameDir "xg2pc.exe") "source game executable"
    Require-File (Join-Path $SourceGameDir "Play Extreme G-2.exe") "source game launcher"
    New-Item -ItemType Directory -Force -Path $GameDir | Out-Null

    Write-Host "Copying the user's original Steam game files to $GameDir ..."
    $excludedFiles = @(
        "DDraw.dll", "D3DImm.dll", "dgVoodoo.conf", "dxwrapper.dll",
        "dxwrapper.ini", "openxg2_window.dll", "OpenXG2 Launcher.exe",
        "openxg2_dxwrapper_manifest.json", "openxg2_launcher_manifest.json"
    )
    & robocopy $SourceGameDir $GameDir /E /R:1 /W:1 /XF $excludedFiles
    if ($LASTEXITCODE -ge 8) {
        throw "Copying the original game files failed with robocopy exit code $LASTEXITCODE."
    }
}

Require-File (Join-Path $GameDir "xg2pc.exe") "target game executable"
Require-File (Join-Path $GameDir "Play Extreme G-2.exe") "target game launcher"

$dxArgs = @{
    SteamDir = $GameDir
    Width = $width
    Height = $height
    StopExisting = $StopExisting
    NoLaunch = $true
}
if ($TexturePack) { $dxArgs.TexturePack = $true }
if ($TracePipeline) { $dxArgs.TracePipeline = $true }
& (Join-Path $PSScriptRoot "install_pc_dxwrapper_steam.ps1") @dxArgs

& (Join-Path $PSScriptRoot "install_openxg2_launcher.ps1") `
    -GameDir $GameDir `
    -StopExisting

if ($CreateShortcuts) {
    $shell = New-Object -ComObject WScript.Shell
    $desktop = [Environment]::GetFolderPath("Desktop")
    $launcherShortcut = $shell.CreateShortcut((Join-Path $desktop "OpenXG2 Launcher.lnk"))
    $launcherShortcut.TargetPath = Join-Path $GameDir "OpenXG2 Launcher.exe"
    $launcherShortcut.WorkingDirectory = $GameDir
    $launcherShortcut.IconLocation = "$(Join-Path $GameDir 'OpenXG2 Launcher.exe'),0"
    $launcherShortcut.Description = "Launch Extreme-G 2 with OpenXG2 modernization"
    $launcherShortcut.Save()
}

$manifest = [ordered]@{
    Installed = Get-Date -Format o
    GameDir = $GameDir
    OriginalGameFiles = [bool]$SourceGameDir
    Resolution = $Resolution
    TexturePack = [bool]$TexturePack
    TracePipeline = [bool]$TracePipeline
    Launcher = Join-Path $GameDir "OpenXG2 Launcher.exe"
    GameExecutable = Join-Path $GameDir "xg2pc.exe"
    BackupDir = Join-Path $env:LOCALAPPDATA "OpenXG2\SteamGraphicsBackup"
}
$manifest | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $GameDir "openxg2_full_install_manifest.json") -Encoding Ascii

Write-Host "OpenXG2 installation complete."
Write-Host "Game directory: $GameDir"
Write-Host "Launcher: $(Join-Path $GameDir 'OpenXG2 Launcher.exe')"
if ($CreateShortcuts) { Write-Host "Desktop shortcut: OpenXG2 Launcher.lnk" }

if ($Launch) {
    Start-Process -FilePath (Join-Path $GameDir "OpenXG2 Launcher.exe") -WorkingDirectory $GameDir | Out-Null
    Write-Host "OpenXG2 Launcher opened."
}
