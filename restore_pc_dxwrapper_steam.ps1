param(
    [string]$SteamDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [string]$BackupDir = "$env:LOCALAPPDATA\OpenXG2\SteamGraphicsBackup",
    [switch]$StopExisting
)

$ErrorActionPreference = "Stop"
$backupManifest = Join-Path $BackupDir "backup_manifest.json"
$launcherSaveBackup = Join-Path $BackupDir "LauncherSave.txt"
if (-not (Test-Path -LiteralPath $backupManifest -PathType Leaf)) {
    throw "Backup manifest was not found: $backupManifest"
}

if ($StopExisting) {
    Get-Process xg2pc, "Play Extreme G-2" -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500
}

$manifest = Get-Content -LiteralPath $backupManifest -Raw | ConvertFrom-Json
foreach ($entry in $manifest.Files) {
    $destination = Join-Path $SteamDir $entry.Name
    if ($entry.Existed) {
        $backup = Join-Path $BackupDir $entry.Name
        if (-not (Test-Path -LiteralPath $backup -PathType Leaf)) {
            throw "Backup file is missing: $backup"
        }
        Copy-Item -LiteralPath $backup -Destination $destination -Force
    } else {
        Remove-Item -LiteralPath $destination -Force -ErrorAction SilentlyContinue
    }
}

if (Test-Path -LiteralPath $launcherSaveBackup -PathType Leaf) {
    Copy-Item -LiteralPath $launcherSaveBackup -Destination (Join-Path $SteamDir "LauncherSave.txt") -Force
}

@(
    "dxwrapper.dll",
    "dxwrapper.ini",
    "openxg2_window.dll",
    "openxg2-window.log",
    "openxg2-texture-pack.flag",
    "openxg2-trace-pipeline.flag",
    "openxg2-trace-d3d9.flag",
    "openxg2_dxwrapper_manifest.json"
) | ForEach-Object {
    Remove-Item -LiteralPath (Join-Path $SteamDir $_) -Force -ErrorAction SilentlyContinue
}

Write-Host "Restored the original Steam graphics files from $BackupDir"
Write-Host "Texture-pack content under $env:LOCALAPPDATA\OpenXG2\texture_pack was preserved."
