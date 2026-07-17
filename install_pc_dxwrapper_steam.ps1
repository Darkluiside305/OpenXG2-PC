param(
    [string]$SteamDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [string]$BackupDir = "$env:LOCALAPPDATA\OpenXG2\SteamGraphicsBackup",
    [ValidateRange(320, 7680)]
    [int]$Width = 800,
    [ValidateRange(200, 4320)]
    [int]$Height = 600,
    [switch]$TexturePack,
    [switch]$TracePipeline,
    [switch]$StopExisting,
    [switch]$NoLaunch
)

$ErrorActionPreference = "Stop"

$version = "v1.7.8400.25"
$packageDir = Join-Path $PSScriptRoot "third_party\dxwrapper-$version"
$launcher = Join-Path $SteamDir "Play Extreme G-2.exe"
$game = Join-Path $SteamDir "xg2pc.exe"
$stub = Join-Path $packageDir "Stub\ddraw.dll"
$wrapper = Join-Path $packageDir "dxwrapper.dll"
$config = Join-Path $PSScriptRoot "dxwrapper_xg2.ini"
$shimBuild = Join-Path $PSScriptRoot "build_xg2_window_shim.ps1"
$windowShim = Join-Path $PSScriptRoot "engine\openxg2_window.dll"
$backupManifest = Join-Path $BackupDir "backup_manifest.json"
$launcherSave = Join-Path $SteamDir "LauncherSave.txt"
$launcherSaveBackup = Join-Path $BackupDir "LauncherSave.txt"
$texturePackRoot = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_pack"
$textureDumpDir = Join-Path $texturePackRoot "dump"
$textureReplacementDir = Join-Path $texturePackRoot "replacements"
$managedOriginals = @("DDraw.dll", "D3DImm.dll", "dgVoodoo.conf")
$supportedResolutions = @(
    "800x600",
    "1024x768",
    "1280x720",
    "1280x800",
    "1280x960",
    "1280x1024",
    "1440x900",
    "1600x1200",
    "1680x1050",
    "1920x1080"
)

if (-not (Test-Path -LiteralPath $shimBuild -PathType Leaf)) {
    throw "Required window-shim build script was not found: $shimBuild"
}
& $shimBuild

foreach ($required in @($launcher, $game, $stub, $wrapper, $config, $windowShim)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required file was not found: $required"
    }
}

$requestedResolution = "${Width}x${Height}"
if ($requestedResolution -notin $supportedResolutions) {
    throw "Unsupported XG2 launcher resolution '$requestedResolution'. Supported modes: $($supportedResolutions -join ', ')"
}

if ($StopExisting) {
    Get-Process xg2pc, "Play Extreme G-2" -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500
}

New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null
if (-not (Test-Path -LiteralPath $backupManifest -PathType Leaf)) {
    $entries = foreach ($name in $managedOriginals) {
        $source = Join-Path $SteamDir $name
        $exists = Test-Path -LiteralPath $source -PathType Leaf
        if ($exists) {
            Copy-Item -LiteralPath $source -Destination (Join-Path $BackupDir $name) -Force
        }
        [ordered]@{
            Name = $name
            Existed = $exists
            Sha256 = if ($exists) { (Get-FileHash -Algorithm SHA256 -LiteralPath $source).Hash } else { $null }
        }
    }
    [ordered]@{
        Created = Get-Date -Format o
        SteamDir = $SteamDir
        Files = @($entries)
    } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $backupManifest -Encoding Ascii
}

if ((Test-Path -LiteralPath $launcherSave -PathType Leaf) -and
    -not (Test-Path -LiteralPath $launcherSaveBackup -PathType Leaf)) {
    Copy-Item -LiteralPath $launcherSave -Destination $launcherSaveBackup -Force
}

if (Test-Path -LiteralPath $launcherSave -PathType Leaf) {
    $launcherConfig = Get-Content -LiteralPath $launcherSave
    $launcherConfig = $launcherConfig -replace '^Resolution W:.*$', "Resolution W: $Width"
    $launcherConfig = $launcherConfig -replace '^Resolution H:.*$', "Resolution H: $Height"
    Set-Content -LiteralPath $launcherSave -Value $launcherConfig -Encoding Ascii
}

Copy-Item -LiteralPath $stub -Destination (Join-Path $SteamDir "DDraw.dll") -Force
Copy-Item -LiteralPath $wrapper -Destination (Join-Path $SteamDir "dxwrapper.dll") -Force
Copy-Item -LiteralPath $config -Destination (Join-Path $SteamDir "dxwrapper.ini") -Force
Copy-Item -LiteralPath $windowShim -Destination (Join-Path $SteamDir "openxg2_window.dll") -Force
$texturePackFlag = Join-Path $SteamDir "openxg2-texture-pack.flag"
if ($TexturePack) {
    New-Item -ItemType Directory -Force -Path $textureDumpDir, $textureReplacementDir | Out-Null
    New-Item -ItemType File -Force -Path $texturePackFlag | Out-Null
    Remove-Item -LiteralPath (Join-Path $texturePackRoot "texture-pack.log") -Force -ErrorAction SilentlyContinue
} else {
    Remove-Item -LiteralPath $texturePackFlag -Force -ErrorAction SilentlyContinue
}
$traceFlag = Join-Path $SteamDir "openxg2-trace-pipeline.flag"
if ($TracePipeline) {
    New-Item -ItemType File -Force -Path $traceFlag | Out-Null
} else {
    Remove-Item -LiteralPath $traceFlag -Force -ErrorAction SilentlyContinue
}
Remove-Item -LiteralPath (Join-Path $SteamDir "D3DImm.dll") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $SteamDir "dgVoodoo.conf") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $SteamDir "dxwrapper-xg2pc.log") -Force -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $SteamDir "openxg2-window.log") -Force -ErrorAction SilentlyContinue

[ordered]@{
    Installed = Get-Date -Format o
    DxWrapperVersion = $version
    SteamDir = $SteamDir
    BackupDir = $BackupDir
    RequestedWidth = $Width
    RequestedHeight = $Height
    TargetFPS = 60
    TexturePack = [bool]$TexturePack
    TexturePackRoot = if ($TexturePack) { $texturePackRoot } else { $null }
    TextureDumpDir = if ($TexturePack) { $textureDumpDir } else { $null }
    TextureReplacementDir = if ($TexturePack) { $textureReplacementDir } else { $null }
    PipelineTrace = [bool]$TracePipeline
    WidescreenHooks = ($Width * 3 -gt $Height * 4)
    DDrawSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $SteamDir "DDraw.dll")).Hash
    DxWrapperSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $SteamDir "dxwrapper.dll")).Hash
    WindowShimSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $SteamDir "openxg2_window.dll")).Hash
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $SteamDir "openxg2_dxwrapper_manifest.json") -Encoding Ascii

if (-not $NoLaunch) {
    Start-Process -FilePath $launcher -WorkingDirectory $SteamDir | Out-Null
}

Write-Host "Official DxWrapper is installed in the Steam game directory."
Write-Host "Backup: $BackupDir"
Write-Host "Window resolution: ${Width}x${Height}"
if ($TexturePack) {
    Write-Host "Texture dumping and replacement loading: enabled"
    Write-Host "Texture dumps: $textureDumpDir"
    Write-Host "Texture replacements: $textureReplacementDir"
}
if ($NoLaunch) {
    Write-Host "Original launcher was not opened (-NoLaunch)."
} else {
    Write-Host "Launcher opened: $launcher"
    Write-Host "Click Play, then click Continue in Steam's custom-arguments dialog."
}
