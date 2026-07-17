param(
    [Parameter(Position = 0)]
    [string]$DestinationRoot,

    [switch]$IncludeAllModels
)

$ErrorActionPreference = "Stop"
$root = [IO.Path]::GetFullPath($PSScriptRoot)
$remoteInstaller = Join-Path $root "installer\output\OpenXG2-Remote-Upscale-Server-Setup.exe"
if (-not (Test-Path -LiteralPath $remoteInstaller -PathType Leaf)) {
    throw "Build the remote server installer first: .\build_texture_upscale_remote_installer.ps1"
}

if (-not $DestinationRoot) {
    $DestinationRoot = if (Test-Path -LiteralPath "D:\") { "D:\openXG2\remote" } else { Join-Path ([Environment]::GetFolderPath("Desktop")) "OpenXG2 Remote Server Transfer" }
}

$started = Get-Date
$exportParameters = @{ DestinationRoot = $DestinationRoot }
if ($IncludeAllModels) {
    $exportParameters.IncludeAllModels = $true
}
& (Join-Path $root "export_texture_upscale_server_bundle.ps1") @exportParameters

$bundle = Get-ChildItem -LiteralPath $DestinationRoot -Directory -Filter "OpenXG2-Upscale-Server-*" |
    Where-Object { $_.CreationTime -ge $started.AddMinutes(-1) } |
    Sort-Object CreationTime -Descending |
    Select-Object -First 1
if (-not $bundle) {
    throw "Could not locate the newly exported server bundle under $DestinationRoot"
}

$studioInstaller = Join-Path $bundle.FullName "OpenXG2-Texture-Upscale-Studio-Setup.exe"
if (Test-Path -LiteralPath $studioInstaller -PathType Leaf) {
    Remove-Item -LiteralPath $studioInstaller -Force
}
Copy-Item -LiteralPath $remoteInstaller -Destination $bundle.FullName -Force

$studioSettings = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_upscale_studio\settings.json"
if (Test-Path -LiteralPath $studioSettings -PathType Leaf) {
    Copy-Item -LiteralPath $studioSettings -Destination (Join-Path $bundle.FullName "remote-settings.json") -Force
}

$launcher = @'
@echo off
set "SERVER=%LOCALAPPDATA%\Programs\OpenXG2 Remote Upscale Server\OpenXG2 Remote Upscale Server.exe"
if not exist "%SERVER%" (
  echo Install OpenXG2-Remote-Upscale-Server-Setup.exe first.
  pause
  exit /b 1
)
"%SERVER%" --bundle "%~dp0"
'@
Set-Content -LiteralPath (Join-Path $bundle.FullName "Start Remote Upscale Server.cmd") -Value $launcher -Encoding ascii

Write-Host "Remote-only server bundle ready: $($bundle.FullName)" -ForegroundColor Green
