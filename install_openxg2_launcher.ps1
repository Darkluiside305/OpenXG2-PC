param(
    [string]$GameDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [switch]$StopExisting,
    [switch]$Launch
)

$ErrorActionPreference = "Stop"

$buildLauncher = Join-Path $PSScriptRoot "build_openxg2_launcher.ps1"
$buildShim = Join-Path $PSScriptRoot "build_xg2_window_shim.ps1"
$launcherSource = Join-Path $PSScriptRoot "launcher\bin\OpenXG2 Launcher.exe"
$shimSource = Join-Path $PSScriptRoot "engine\openxg2_window.dll"
$launcherDestination = Join-Path $GameDir "OpenXG2 Launcher.exe"
$shimDestination = Join-Path $GameDir "openxg2_window.dll"
$legacyTextureFlag = Join-Path $GameDir "openxg2-texture-pack.flag"
$manifestPath = Join-Path $GameDir "openxg2_launcher_manifest.json"
$selfTestReport = Join-Path $env:LOCALAPPDATA "OpenXG2\launcher-self-test.txt"

foreach ($required in @($buildLauncher, $buildShim)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required OpenXG2 build script was not found: $required"
    }
}

foreach ($requiredName in @(
    "xg2pc.exe",
    "Play Extreme G-2.exe",
    "DDraw.dll",
    "dxwrapper.dll",
    "dxwrapper.ini"
)) {
    $required = Join-Path $GameDir $requiredName
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required game or compatibility file was not found: $required"
    }
}

$running = Get-Process xg2pc, "OpenXG2 Launcher" -ErrorAction SilentlyContinue
if ($running) {
    if (-not $StopExisting) {
        throw "Extreme-G 2 or the OpenXG2 launcher is running. Close it or use -StopExisting."
    }
    $running | Stop-Process -Force
    Start-Sleep -Milliseconds 500
}

& $buildShim -Force
& $buildLauncher -GameDir $GameDir

Copy-Item -LiteralPath $shimSource -Destination $shimDestination -Force
Copy-Item -LiteralPath $launcherSource -Destination $launcherDestination -Force

# Mode selection is now process-local. Remove the old global flag so launching
# the retail configuration utility cannot accidentally force HD mode.
Remove-Item -LiteralPath $legacyTextureFlag -Force -ErrorAction SilentlyContinue

$manifest = [ordered]@{
    Installed = Get-Date -Format o
    GameDir = $GameDir
    Launcher = $launcherDestination
    LauncherSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $launcherDestination).Hash
    WindowShimSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $shimDestination).Hash
    FrameTimingProfile = "Retail30HzSimulation"
    FrameTimingNote = "High-rate presentation uses a 60 Hz race worker with alternating full/interpolated updates."
    Settings = Join-Path $env:LOCALAPPDATA "OpenXG2\launcher.ini"
    TexturePackRoot = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_pack"
}
$manifest | ConvertTo-Json | Set-Content -LiteralPath $manifestPath -Encoding Ascii

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $selfTestReport) | Out-Null
Remove-Item -LiteralPath $selfTestReport -Force -ErrorAction SilentlyContinue
$argumentList = @(
    "--self-test",
    "--game-dir", ('"' + $GameDir + '"'),
    "--self-test-output", ('"' + $selfTestReport + '"')
)
$test = Start-Process `
    -FilePath $launcherDestination `
    -ArgumentList $argumentList `
    -Wait `
    -PassThru
if ($test.ExitCode -ne 0) {
    $details = if (Test-Path -LiteralPath $selfTestReport -PathType Leaf) {
        Get-Content -LiteralPath $selfTestReport -Raw
    } else {
        "The installed launcher did not create a self-test report."
    }
    throw "The installed OpenXG2 launcher failed its self-test.`n$details"
}

Write-Host "Installed OpenXG2 Launcher: $launcherDestination"
Write-Host "Updated window shim: $shimDestination"
Write-Host "Self-test: $selfTestReport"

if ($Launch) {
    Start-Process -FilePath $launcherDestination -WorkingDirectory $GameDir | Out-Null
    Write-Host "OpenXG2 Launcher opened."
}
