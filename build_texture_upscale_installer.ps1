param(
    [switch]$SkipTests,
    [switch]$BootstrapInnoSetup
)

$ErrorActionPreference = "Stop"

$root = [IO.Path]::GetFullPath($PSScriptRoot)
$python = Join-Path $root ".tools\hd-texture-venv\Scripts\python.exe"
$buildRequirements = Join-Path $root "requirements-texture-upscale-build.txt"
$runtimeSource = Join-Path $root ".tools\realesrgan-ncnn-vulkan-20220424"
$upscalerIcon = Join-Path $root "assets\icons\openxg2-upscaler.ico"
$installerRoot = Join-Path $root "installer"
$buildRoot = Join-Path $installerRoot "build"
$payload = Join-Path $buildRoot "payload"
$workRoot = Join-Path $buildRoot "pyinstaller"
$issPath = Join-Path $installerRoot "texture_upscale_studio.iss"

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
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe"
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    $command = Get-Command iscc -ErrorAction SilentlyContinue
    if ($command) {
        return $command.Source
    }
    return $null
}

foreach ($required in @($python, $buildRequirements, $issPath, $upscalerIcon)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required installer build file was not found: $required"
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $runtimeSource "realesrgan-ncnn-vulkan.exe") -PathType Leaf)) {
    throw "The verified Real-ESRGAN NCNN/Vulkan runtime was not found: $runtimeSource"
}

if (-not $SkipTests) {
    & $python -m unittest tools.test_texture_upscale_core -v
    if ($LASTEXITCODE -ne 0) {
        throw "Texture Upscale Studio tests failed."
    }
    & $python tools\texture_upscale_studio.py --self-test
    if ($LASTEXITCODE -ne 0) {
        throw "Texture Upscale Studio GUI self-test failed."
    }
}

& $python -m pip install --disable-pip-version-check -r $buildRequirements
if ($LASTEXITCODE -ne 0) {
    throw "Could not install the pinned installer build dependency."
}

Reset-ProjectDirectory $buildRoot

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "Texture Upscale Studio" `
    --icon $upscalerIcon `
    --paths (Join-Path $root "tools") `
    --distpath $payload `
    --workpath (Join-Path $workRoot "studio") `
    --specpath (Join-Path $workRoot "spec") `
    (Join-Path $root "tools\texture_upscale_studio.py")
if ($LASTEXITCODE -ne 0) {
    throw "Could not build Texture Upscale Studio.exe."
}

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name "Texture Upscale Worker" `
    --icon $upscalerIcon `
    --paths (Join-Path $root "tools") `
    --distpath $payload `
    --workpath (Join-Path $workRoot "worker") `
    --specpath (Join-Path $workRoot "spec") `
    (Join-Path $root "tools\texture_upscale_worker.py")
if ($LASTEXITCODE -ne 0) {
    throw "Could not build Texture Upscale Worker.exe."
}

& $python -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name "Texture Asset Sweep" `
    --icon $upscalerIcon `
    --paths (Join-Path $root "tools") `
    --add-data ((Join-Path $root "texture_upscale_profiles.json") + ";.") `
    --distpath $payload `
    --workpath (Join-Path $workRoot "sweep") `
    --specpath (Join-Path $workRoot "spec") `
    (Join-Path $root "tools\build_runtime_texture_sweep.py")
if ($LASTEXITCODE -ne 0) {
    throw "Could not build Texture Asset Sweep.exe."
}

Copy-Item -LiteralPath (Join-Path $root "texture_upscale_profiles.json") -Destination $payload
Copy-Item -LiteralPath (Join-Path $root "docs\TEXTURE_UPSCALE_STUDIO.md") -Destination $payload
Copy-Item -LiteralPath (Join-Path $root "docs\TEXTURE_UPSCALE_INSTALLER.md") -Destination $payload
Copy-Item -LiteralPath (Join-Path $root "setup_texture_pytorch_backend.ps1") -Destination $payload
Copy-Item -LiteralPath (Join-Path $root "requirements-pytorch-upscale.txt") -Destination $payload

$runtimeDestination = Join-Path $payload "runtime\realesrgan-ncnn-vulkan"
New-Item -ItemType Directory -Path $runtimeDestination -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $runtimeSource "realesrgan-ncnn-vulkan.exe") -Destination $runtimeDestination
Copy-Item -LiteralPath (Join-Path $runtimeSource "vcomp140.dll") -Destination $runtimeDestination
Copy-Item -LiteralPath (Join-Path $runtimeSource "models") -Destination $runtimeDestination -Recurse

$pytorchBridgeDestination = Join-Path $payload "runtime\pytorch-bridge"
New-Item -ItemType Directory -Path $pytorchBridgeDestination -Force | Out-Null
foreach ($bridgeFile in @(
    "texture_pytorch_bridge.py",
    "texture_upscale_core.py",
    "build_hd_texture_pack.py",
    "build_texture_browser.py"
)) {
    Copy-Item -LiteralPath (Join-Path $root "tools\$bridgeFile") -Destination $pytorchBridgeDestination
}

if (-not $SkipTests) {
    $packagedSelfTest = Start-Process `
        -FilePath (Join-Path $payload "Texture Upscale Studio.exe") `
        -ArgumentList "--self-test" `
        -WindowStyle Hidden `
        -Wait `
        -PassThru
    if ($packagedSelfTest.ExitCode -ne 0) {
        throw "Packaged Texture Upscale Studio GUI self-test failed."
    }
    $packagedSweepTest = Start-Process `
        -FilePath (Join-Path $payload "Texture Asset Sweep.exe") `
        -ArgumentList "--help" `
        -WindowStyle Hidden `
        -Wait `
        -PassThru
    if ($packagedSweepTest.ExitCode -ne 0) {
        throw "Packaged Texture Asset Sweep CLI self-test failed."
    }
}

$iscc = Find-InnoCompiler
if (-not $iscc -and $BootstrapInnoSetup) {
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Inno Setup is missing and winget is unavailable. Install Inno Setup 6 and rerun this script."
    }
    & $winget.Source install --id JRSoftware.InnoSetup -e --scope user --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "winget could not install Inno Setup."
    }
    $iscc = Find-InnoCompiler
}
if (-not $iscc) {
    throw "Inno Setup 6 is required. Rerun with -BootstrapInnoSetup to install it through winget."
}

& $iscc $issPath
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup could not build the installer."
}

$setup = Join-Path $installerRoot "output\OpenXG2-Texture-Upscale-Studio-Setup.exe"
if (-not (Test-Path -LiteralPath $setup -PathType Leaf)) {
    throw "The installer build completed without producing the expected setup file: $setup"
}

$hash = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
Write-Host "Texture Upscale Studio installer built successfully."
Write-Host "Setup: $setup"
Write-Host "SHA256: $hash"
