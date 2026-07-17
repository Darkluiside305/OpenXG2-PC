param(
    [string]$DumpDir = "$env:LOCALAPPDATA\OpenXG2\texture_pack\dump",
    [string]$OutputDir = "",
    [string]$ReplacementDir = "$env:LOCALAPPDATA\OpenXG2\texture_pack\replacements",
    [ValidateSet(2, 4, 8)]
    [int]$Scale = 4,
    [ValidateSet("sharp-aa", "balanced", "crisp")]
    [string]$Preset = "sharp-aa",
    [ValidateRange(64, 2048)]
    [int]$MaxDimension = 2048,
    [ValidateRange(0, 60)]
    [int]$PreviewCount = 18,
    [switch]$AI,
    [ValidateSet("hybrid", "general", "line")]
    [string]$AIStrategy = "general",
    [ValidateRange(0, 15)]
    [int]$AIGpu = 0,
    [ValidatePattern("^[1-9][0-9]*:[1-9][0-9]*:[1-9][0-9]*$")]
    [string]$AIThreads = "1:2:2",
    [ValidateRange(1, 128)]
    [int]$AIBatchSize = 16,
    [ValidateRange(16, 256)]
    [int]$AIMinInput = 32,
    [switch]$Install,
    [switch]$ForceInstall,
    [switch]$VerifyOnly,
    [switch]$Launch,
    [switch]$StopExisting,
    [ValidateRange(320, 7680)]
    [int]$Width = 1920,
    [ValidateRange(200, 4320)]
    [int]$Height = 1080
)

$ErrorActionPreference = "Stop"

$worker = Join-Path $PSScriptRoot "tools\build_hd_texture_pack.py"
$requirements = Join-Path $PSScriptRoot "requirements-hd-textures.txt"
$venvDir = Join-Path $PSScriptRoot ".tools\hd-texture-venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
$texturePackRoot = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_pack"
if ([string]::IsNullOrWhiteSpace($OutputDir)) {
    $OutputDir = Join-Path $texturePackRoot $(if ($AI) { "generated_ai_hd" } else { "generated_hd" })
}
$manifest = Join-Path $OutputDir "hd-texture-pack.json"

foreach ($required in @($worker, $requirements)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required HD texture tool was not found: $required"
    }
}

function Find-SupportedPython {
    $candidates = @(
        "C:\Program Files\Python310\python.exe",
        (Join-Path $env:LOCALAPPDATA "Python\pythoncore-3.14-64\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python314\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python313\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python310\python.exe")
    )
    foreach ($candidate in $candidates) {
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            continue
        }
        $supported = & $candidate -c "import sys; print(int((3, 10) <= sys.version_info[:2] <= (3, 14)))"
        if ($LASTEXITCODE -eq 0 -and $supported -eq "1") {
            return $candidate
        }
    }
    throw "Python 3.10 through 3.14 is required to build HD textures."
}

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $bootstrapPython = Find-SupportedPython
    Write-Host "Creating the repo-local HD texture environment with $bootstrapPython"
    & $bootstrapPython -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create the HD texture Python environment."
    }
}

$pillowReady = & $venvPython -c "import PIL; print(PIL.__version__)" 2>$null
if ($LASTEXITCODE -ne 0 -or $pillowReady -ne "12.3.0") {
    Write-Host "Installing the pinned image-processing dependency..."
    & $venvPython -m pip install --disable-pip-version-check --only-binary=:all: -r $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install the HD texture dependencies."
    }
}

if ($VerifyOnly) {
    if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) {
        throw "Generated HD texture manifest was not found: $manifest"
    }
    & $venvPython $worker verify --manifest $manifest
    if ($LASTEXITCODE -ne 0) {
        throw "HD texture verification failed."
    }
    exit 0
}

if (-not (Test-Path -LiteralPath $DumpDir -PathType Container)) {
    throw "Texture dump directory was not found: $DumpDir. Run the game once with -TexturePack first."
}

$buildArguments = @(
    $worker,
    "build",
    "--dump-dir", $DumpDir,
    "--output-dir", $OutputDir,
    "--scale", $Scale,
    "--max-dimension", $MaxDimension,
    "--preset", $Preset,
    "--preview-count", $PreviewCount
)

if ($AI) {
    if ($Scale -ne 4) {
        throw "The pinned Real-ESRGAN models require -Scale 4."
    }
    $aiRelease = "20220424"
    $aiArchiveUrl = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-$aiRelease-windows.zip"
    $aiArchiveHash = "ABC02804E17982A3BE33675E4D471E91EA374E65B70167ABC09E31ACB412802D"
    $aiDownloadDir = Join-Path $PSScriptRoot ".tools\downloads"
    $aiArchive = Join-Path $aiDownloadDir "realesrgan-ncnn-vulkan-$aiRelease-windows.zip"
    $aiRoot = Join-Path $PSScriptRoot ".tools\realesrgan-ncnn-vulkan-$aiRelease"
    $aiExecutable = Join-Path $aiRoot "realesrgan-ncnn-vulkan.exe"
    $aiModels = Join-Path $aiRoot "models"
    $aiExpectedFiles = [ordered]@{
        "realesrgan-ncnn-vulkan.exe" = "07E49F7CBB4EDE01AE4DD4C399D3A7E5846E3D2085C3128EFF881E55CB7B1A0C"
        "vcomp140.dll" = "8F72EF2E483465444B2059FC6744D6CB22CD8D8A27F6FA56BEFD2A42DCD0F78B"
        "models\realesrgan-x4plus.bin" = "713EE713B0353AFAA27976F0563A64A5043BD70B9BD8936C2E26E25EBCDBCDDF"
        "models\realesrgan-x4plus.param" = "35330ECECCEA33B6C397A72548E788D5D53BECEE4734C50B7FADA36E89F10A86"
        "models\realesrgan-x4plus-anime.bin" = "FE01C269CFD10CDEF8E018AB66EBE750CF79C7AF4D1F9C16C737E1295229BACC"
        "models\realesrgan-x4plus-anime.param" = "2B8FB6E0AE4D2D85704CA08C119A2F5EA40ADD4F2ECD512EB7F4CD44B6127ED4"
    }

    New-Item -ItemType Directory -Force -Path $aiDownloadDir, $aiRoot | Out-Null
    if (-not (Test-Path -LiteralPath $aiArchive -PathType Leaf)) {
        Write-Host "Downloading the pinned official Real-ESRGAN NCNN release..."
        Invoke-WebRequest -UseBasicParsing -Uri $aiArchiveUrl -OutFile $aiArchive
    }
    $actualArchiveHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $aiArchive).Hash
    if ($actualArchiveHash -ne $aiArchiveHash) {
        throw "Real-ESRGAN archive checksum mismatch. Expected $aiArchiveHash, got $actualArchiveHash."
    }

    $extractRequired = $false
    foreach ($relativePath in $aiExpectedFiles.Keys) {
        $file = Join-Path $aiRoot $relativePath
        if (-not (Test-Path -LiteralPath $file -PathType Leaf) -or
            (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $aiExpectedFiles[$relativePath]) {
            $extractRequired = $true
            break
        }
    }
    if ($extractRequired) {
        Write-Host "Extracting the verified Real-ESRGAN runtime and models..."
        Expand-Archive -LiteralPath $aiArchive -DestinationPath $aiRoot -Force
    }
    foreach ($relativePath in $aiExpectedFiles.Keys) {
        $file = Join-Path $aiRoot $relativePath
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            throw "Real-ESRGAN file was not extracted: $file"
        }
        $actualHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash
        if ($actualHash -ne $aiExpectedFiles[$relativePath]) {
            throw "Real-ESRGAN file checksum mismatch: $file"
        }
    }
    $buildArguments += @(
        "--backend", "real-esrgan",
        "--ai-executable", $aiExecutable,
        "--ai-model-path", $aiModels,
        "--ai-strategy", $AIStrategy,
        "--ai-gpu", $AIGpu,
        "--ai-threads", $AIThreads,
        "--ai-batch-size", $AIBatchSize,
        "--ai-min-input", $AIMinInput
    )
}

& $venvPython @buildArguments
if ($LASTEXITCODE -ne 0) {
    throw "HD texture generation failed."
}

if ($Install) {
    $installArguments = @(
        $worker,
        "install",
        "--manifest", $manifest,
        "--replacement-dir", $ReplacementDir
    )
    if ($ForceInstall) {
        $installArguments += "--force"
    }
    & $venvPython @installArguments
    if ($LASTEXITCODE -ne 0) {
        throw "HD texture installation failed."
    }
}

if ($Launch) {
    $launcher = Join-Path $PSScriptRoot "install_pc_dxwrapper_steam.ps1"
    $launcherArguments = @{
        Width = $Width
        Height = $Height
        TexturePack = $true
    }
    if ($StopExisting) {
        $launcherArguments.StopExisting = $true
    }
    & $launcher @launcherArguments
}

Write-Host "HD texture build complete."
Write-Host "Generated pack: $OutputDir"
Write-Host "Verification manifest: $manifest"
if (-not $Install) {
    Write-Host "The generated pack was not installed. Add -Install after reviewing the preview."
}
