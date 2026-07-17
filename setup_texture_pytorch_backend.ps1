param(
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$runtimeRoot = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_upscale_studio\pytorch-runtime"
$runtimePython = Join-Path $runtimeRoot "Scripts\python.exe"
$requirements = Join-Path $PSScriptRoot "requirements-pytorch-upscale.txt"
$torchIndex = "https://download.pytorch.org/whl/cu130"

if (-not (Test-Path -LiteralPath $requirements -PathType Leaf)) {
    throw "PyTorch backend requirements were not found: $requirements"
}

function Find-Python310 {
    $candidates = @(
        "C:\Program Files\Python310\python.exe",
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe")
    )
    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $version = & $candidate -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
            if ($LASTEXITCODE -eq 0 -and $version -eq "3.10") {
                return $candidate
            }
        }
    }
    throw "Python 3.10 x64 is required for the shared PyTorch backend."
}

if (-not $Force -and (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
    $ready = & $runtimePython -c "import torch, spandrel; print(torch.__version__); raise SystemExit(0 if torch.cuda.is_available() else 2)" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "OpenXG2 PyTorch backend is already ready: $($ready -join ' / ')" -ForegroundColor Green
        exit 0
    }
}

$bootstrapPython = Find-Python310
if (-not (Test-Path -LiteralPath $runtimePython -PathType Leaf)) {
    Write-Host "Creating the shared OpenXG2 PyTorch runtime..." -ForegroundColor Cyan
    & $bootstrapPython -m venv $runtimeRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create the PyTorch runtime at $runtimeRoot"
    }
}

Write-Host "Updating pip..." -ForegroundColor Cyan
& $runtimePython -m pip install --disable-pip-version-check --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "Could not update pip in the PyTorch runtime."
}

Write-Host "Installing the CUDA 13.0 PyTorch runtime. This is a large one-time download..." -ForegroundColor Cyan
& $runtimePython -m pip install `
    --disable-pip-version-check `
    --extra-index-url $torchIndex `
    "torch==2.12.1+cu130" `
    "torchvision==0.27.1+cu130"
if ($LASTEXITCODE -ne 0) {
    throw "Could not install the CUDA PyTorch packages."
}

Write-Host "Installing Spandrel model support..." -ForegroundColor Cyan
& $runtimePython -m pip install --disable-pip-version-check -r $requirements
if ($LASTEXITCODE -ne 0) {
    throw "Could not install the Spandrel model runtime."
}

Write-Host "Verifying CUDA, Spandrel, and DAT model support..." -ForegroundColor Cyan
& $runtimePython -c "import torch, spandrel; assert torch.cuda.is_available(), 'CUDA GPU unavailable'; print('PyTorch', torch.__version__); print('GPU', torch.cuda.get_device_name(0)); print('Spandrel', spandrel.__version__)"
if ($LASTEXITCODE -ne 0) {
    throw "PyTorch installed, but GPU verification failed. Update the NVIDIA driver and rerun this setup."
}

Write-Host "OpenXG2 PyTorch backend is ready." -ForegroundColor Green
Write-Host "Runtime: $runtimeRoot"
