param(
    [switch]$SkipTests,
    [switch]$BootstrapInnoSetup
)

$ErrorActionPreference = "Stop"

$root = [IO.Path]::GetFullPath($PSScriptRoot)
$python = Join-Path $root ".tools\hd-texture-venv\Scripts\python.exe"
$requirements = Join-Path $root "requirements-texture-upscale-build.txt"
$runtimeSource = Join-Path $root ".tools\realesrgan-ncnn-vulkan-20220424"
$icon = Join-Path $root "assets\icons\openxg2-upscaler.ico"
$installerRoot = Join-Path $root "installer"
$buildRoot = Join-Path $installerRoot "remote-build"
$payload = Join-Path $buildRoot "payload"
$workRoot = Join-Path $buildRoot "pyinstaller"
$issPath = Join-Path $installerRoot "texture_upscale_remote_server.iss"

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
    return $command.Source
}

foreach ($required in @($python, $requirements, $issPath, $icon, (Join-Path $root "remote_dashboard.html"))) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required remote server build file was not found: $required"
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $runtimeSource "realesrgan-ncnn-vulkan.exe") -PathType Leaf)) {
    throw "The verified Real-ESRGAN NCNN/Vulkan runtime was not found: $runtimeSource"
}

if (-not $SkipTests) {
    & $python tools\texture_upscale_remote_server.py --self-test
    if ($LASTEXITCODE -ne 0) {
        throw "Remote server self-test failed."
    }
}

& $python -m pip install --disable-pip-version-check -r $requirements
if ($LASTEXITCODE -ne 0) {
    throw "Could not install the pinned remote server build dependency."
}

Reset-ProjectDirectory $buildRoot

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name "OpenXG2 Remote Upscale Server" `
    --icon $icon `
    --paths (Join-Path $root "tools") `
    --distpath $payload `
    --workpath (Join-Path $workRoot "server") `
    --specpath (Join-Path $workRoot "spec") `
    (Join-Path $root "tools\texture_upscale_remote_server.py")
if ($LASTEXITCODE -ne 0) {
    throw "Could not build OpenXG2 Remote Upscale Server.exe."
}

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name "Texture Upscale Worker" `
    --icon $icon `
    --paths (Join-Path $root "tools") `
    --distpath $payload `
    --workpath (Join-Path $workRoot "worker") `
    --specpath (Join-Path $workRoot "spec") `
    (Join-Path $root "tools\texture_upscale_worker.py")
if ($LASTEXITCODE -ne 0) {
    throw "Could not build the remote Texture Upscale Worker.exe."
}

foreach ($file in @(
    "remote_dashboard.html",
    "texture_upscale_profiles.json",
    "docs\REMOTE_UPSCALE_SERVER.md",
    "setup_texture_pytorch_backend.ps1",
    "requirements-pytorch-upscale.txt"
)) {
    Copy-Item -LiteralPath (Join-Path $root $file) -Destination $payload
}

$runtimeDestination = Join-Path $payload "runtime\realesrgan-ncnn-vulkan"
New-Item -ItemType Directory -Path $runtimeDestination -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $runtimeSource "realesrgan-ncnn-vulkan.exe") -Destination $runtimeDestination
Copy-Item -LiteralPath (Join-Path $runtimeSource "vcomp140.dll") -Destination $runtimeDestination
Copy-Item -LiteralPath (Join-Path $runtimeSource "models") -Destination $runtimeDestination -Recurse

$bridgeDestination = Join-Path $payload "runtime\pytorch-bridge"
New-Item -ItemType Directory -Path $bridgeDestination -Force | Out-Null
foreach ($bridgeFile in @(
    "texture_pytorch_bridge.py",
    "texture_upscale_core.py",
    "build_hd_texture_pack.py",
    "build_texture_browser.py"
)) {
    Copy-Item -LiteralPath (Join-Path $root "tools\$bridgeFile") -Destination $bridgeDestination
}

if (-not $SkipTests) {
    $test = Start-Process -FilePath (Join-Path $payload "OpenXG2 Remote Upscale Server.exe") -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
    if ($test.ExitCode -ne 0) {
        throw "Packaged remote server self-test failed."
    }
}

$iscc = Find-InnoCompiler
if (-not $iscc -and $BootstrapInnoSetup) {
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Inno Setup is missing and winget is unavailable."
    }
    & $winget.Source install --id JRSoftware.InnoSetup -e --scope user --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "winget could not install Inno Setup."
    }
    $iscc = Find-InnoCompiler
}
if (-not $iscc) {
    throw "Inno Setup 6 is required. Rerun with -BootstrapInnoSetup."
}

& $iscc $issPath
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup could not build the remote server installer."
}

$setup = Join-Path $installerRoot "output\OpenXG2-Remote-Upscale-Server-Setup.exe"
if (-not (Test-Path -LiteralPath $setup -PathType Leaf)) {
    throw "The build completed without producing the remote server setup."
}

$hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host "OpenXG2 Remote Upscale Server installer built successfully."
Write-Host "Setup: $setup"
Write-Host "SHA256: $hash"
