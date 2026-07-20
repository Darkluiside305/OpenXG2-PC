param(
    [switch]$SkipTests,
    [switch]$BootstrapInnoSetup,
    [string]$Compiler
)

$ErrorActionPreference = "Stop"

$root = [IO.Path]::GetFullPath($PSScriptRoot)
$installerRoot = Join-Path $root "installer"
$buildRoot = Join-Path $installerRoot "launcher-build"
$payload = Join-Path $buildRoot "payload"
$issPath = Join-Path $installerRoot "openxg2_launcher.iss"
$gameDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2"

function Assert-WithinProject([string]$Path) {
    $resolved = [IO.Path]::GetFullPath($Path)
    $prefix = $root.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
    if (-not $resolved.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to modify a path outside the project: $resolved"
    }
    return $resolved
}

function Reset-ProjectDirectory([string]$Path) {
    $resolved = Assert-WithinProject $Path
    if (Test-Path -LiteralPath $resolved) {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
    New-Item -ItemType Directory -Path $resolved -Force | Out-Null
}

function Find-InnoCompiler {
    foreach ($candidate in @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    $command = Get-Command iscc -ErrorAction SilentlyContinue
    if ($command) { return $command.Source }
    return $null
}

foreach ($required in @(
    (Join-Path $root "build_openxg2_launcher.ps1"),
    (Join-Path $root "build_xg2_window_shim.ps1"),
    $issPath,
    (Join-Path $root "third_party\dxwrapper-v1.7.8400.25\Stub\ddraw.dll"),
    (Join-Path $root "third_party\dxwrapper-v1.7.8400.25\dxwrapper.dll"),
    (Join-Path $root "dxwrapper_xg2.ini")
)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required launcher installer file was not found: $required"
    }
}

if ($Compiler) {
    & (Join-Path $root "build_xg2_window_shim.ps1") -Force -Compiler $Compiler
} else {
    & (Join-Path $root "build_xg2_window_shim.ps1") -Force
}
& (Join-Path $root "build_openxg2_launcher.ps1") -GameDir $gameDir

Reset-ProjectDirectory $buildRoot
New-Item -ItemType Directory -Path $payload -Force | Out-Null

$files = [ordered]@{
    "launcher\bin\OpenXG2 Launcher.exe" = "OpenXG2 Launcher.exe"
    "third_party\dxwrapper-v1.7.8400.25\Stub\ddraw.dll" = "DDraw.dll"
    "third_party\dxwrapper-v1.7.8400.25\dxwrapper.dll" = "dxwrapper.dll"
    "dxwrapper_xg2.ini" = "dxwrapper.ini"
    "engine\openxg2_window.dll" = "openxg2_window.dll"
    "docs\OPENXG2_LAUNCHER.md" = "OPENXG2_LAUNCHER.md"
}
foreach ($entry in $files.GetEnumerator()) {
    Copy-Item -LiteralPath (Join-Path $root $entry.Key) -Destination (Join-Path $payload $entry.Value) -Force
}

if (-not $SkipTests) {
    $report = Join-Path $buildRoot "launcher-self-test.txt"
    $test = Start-Process `
        -FilePath (Join-Path $payload "OpenXG2 Launcher.exe") `
        -ArgumentList @("--self-test", "--game-dir", ('"' + $gameDir + '"'), "--self-test-output", ('"' + $report + '"')) `
        -Wait `
        -PassThru
    if ($test.ExitCode -ne 0) {
        $details = if (Test-Path -LiteralPath $report) { Get-Content -LiteralPath $report -Raw } else { "No self-test report was created." }
        throw "The packaged launcher payload failed its self-test.`n$details"
    }
}

$iscc = Find-InnoCompiler
if (-not $iscc -and $BootstrapInnoSetup) {
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) { throw "Inno Setup is missing and winget is unavailable." }
    & $winget.Source install --id JRSoftware.InnoSetup -e --scope user --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "winget could not install Inno Setup." }
    $iscc = Find-InnoCompiler
}
if (-not $iscc) { throw "Inno Setup 6 is required. Rerun with -BootstrapInnoSetup." }

& $iscc $issPath
if ($LASTEXITCODE -ne 0) { throw "Inno Setup could not build OpenXG2 Launcher Setup." }

$setup = Join-Path $installerRoot "output\OpenXG2-Launcher-Setup.exe"
if (-not (Test-Path -LiteralPath $setup -PathType Leaf)) {
    throw "The build completed without producing OpenXG2-Launcher-Setup.exe."
}

$hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host "OpenXG2 Launcher installer built successfully."
Write-Host "Setup: $setup"
Write-Host "SHA256: $hash"
