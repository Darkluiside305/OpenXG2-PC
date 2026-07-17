param(
    [string]$GameRoot = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [string]$OutputRoot = "",
    [string]$DecoderExe = "",
    [string]$RuntimeDump = "$env:LOCALAPPDATA\OpenXG2\texture_pack\dump",
    [switch]$IndexOnly,
    [switch]$CopyOriginalFiles,
    [switch]$SkipRuntimeSweep
)

$ErrorActionPreference = "Stop"

$indexer = Join-Path $PSScriptRoot "tools\index_pc_texture_extract.py"
$browserBuilder = Join-Path $PSScriptRoot "tools\build_texture_browser.py"
$runtimeSweeper = Join-Path $PSScriptRoot "tools\build_runtime_texture_sweep.py"
$upscaleProfiles = Join-Path $PSScriptRoot "texture_upscale_profiles.json"
$requirements = Join-Path $PSScriptRoot "requirements-hd-textures.txt"
$venvDir = Join-Path $PSScriptRoot ".tools\hd-texture-venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if ([string]::IsNullOrWhiteSpace($OutputRoot)) {
    $stamp = Get-Date -Format "yyyyMMdd_HHmmss"
    $OutputRoot = Join-Path $env:LOCALAPPDATA "OpenXG2\full_texture_extract_$stamp"
}

foreach ($required in @($indexer, $browserBuilder, $runtimeSweeper, $upscaleProfiles, $requirements)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required texture extraction file was not found: $required"
    }
}
if (-not (Test-Path -LiteralPath $GameRoot -PathType Container)) {
    throw "Extreme-G 2 install was not found: $GameRoot"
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
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $candidate
        }
    }
    throw "Python 3.10 or newer is required to index the extracted textures."
}

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    $bootstrapPython = Find-SupportedPython
    Write-Host "Creating the repo-local texture indexing environment..."
    & $bootstrapPython -m venv $venvDir
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to create the texture indexing environment."
    }
}

$pillowReady = & $venvPython -c "import PIL; print(PIL.__version__)" 2>$null
if ($LASTEXITCODE -ne 0 -or $pillowReady -ne "12.3.0") {
    Write-Host "Installing the pinned lossless image dependency..."
    & $venvPython -m pip install --disable-pip-version-check --only-binary=:all: -r $requirements
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to install the texture indexing dependency."
    }
}

if (-not $IndexOnly) {
    if (Test-Path -LiteralPath $OutputRoot) {
        $existing = @(Get-ChildItem -LiteralPath $OutputRoot -Force -ErrorAction SilentlyContinue)
        if ($existing.Count -ne 0) {
            throw "Output directory is not empty. Use a new path or -IndexOnly: $OutputRoot"
        }
    }

    if ([string]::IsNullOrWhiteSpace($DecoderExe)) {
        $decoderCandidates = @((Join-Path $PSScriptRoot ".tools\xg2_remaster_extract.exe"))
        $DecoderExe = $decoderCandidates |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
            Select-Object -First 1
    }
    if ([string]::IsNullOrWhiteSpace($DecoderExe) -or
        -not (Test-Path -LiteralPath $DecoderExe -PathType Leaf)) {
        throw "xg2_remaster_extract.exe was not found. Build the OpenXG2 asset tools or pass -DecoderExe."
    }

    $decodeArguments = @($GameRoot, $OutputRoot)
    if (-not $CopyOriginalFiles) {
        $decodeArguments += "--no-copy-originals"
    }
    Write-Host "Decoding every supported PC asset from $GameRoot"
    & $DecoderExe @decodeArguments
    if ($LASTEXITCODE -ne 0) {
        throw "The offline texture decoder failed with exit code $LASTEXITCODE."
    }
}

$manifest = Join-Path $OutputRoot "manifest.json"
if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) {
    throw "Extraction manifest was not found: $manifest"
}

$indexArguments = @(
    $indexer,
    "--extract-root", $OutputRoot,
    "--game-root", $GameRoot
)
if (Test-Path -LiteralPath $RuntimeDump -PathType Container) {
    $indexArguments += @("--runtime-dump", $RuntimeDump)
}

Write-Host "Converting decoded images to lossless PNG and building the coverage index..."
& $venvPython @indexArguments
if ($LASTEXITCODE -ne 0) {
    throw "Texture indexing failed with exit code $LASTEXITCODE."
}

if (-not $SkipRuntimeSweep) {
    Write-Host "Cooking locked track and bike assets into retail runtime texture identities..."
    & $venvPython $runtimeSweeper `
        --extract-root $OutputRoot `
        --profiles $upscaleProfiles
    if ($LASTEXITCODE -ne 0) {
        throw "Automatic runtime texture sweep failed with exit code $LASTEXITCODE."
    }
}

Write-Host "Building the visual texture catalog and saved upscale profiles..."
& $venvPython $browserBuilder `
    --extract-root $OutputRoot `
    --profiles $upscaleProfiles
if ($LASTEXITCODE -ne 0) {
    throw "Texture browser generation failed with exit code $LASTEXITCODE."
}

$latestPointer = Join-Path $env:LOCALAPPDATA "OpenXG2\full_texture_extract_latest.txt"
Set-Content -LiteralPath $latestPointer -Value ([IO.Path]::GetFullPath($OutputRoot)) -Encoding UTF8

$report = Get-Content -Raw -LiteralPath (Join-Path $OutputRoot "texture-index.json") | ConvertFrom-Json
Write-Host ""
Write-Host "Full PC texture collection is ready:"
Write-Host "  $OutputRoot"
Write-Host "  instances: $($report.summary.indexedTextureInstances)"
Write-Host "  unique decoded images: $($report.summary.uniqueDecodedImages)"
Write-Host "  matched to current runtime dump: $($report.summary.offlineUniqueHashesObservedAtRuntime)"
Write-Host "  automatic runtime sweep: $($report.summary.runtimeSweptUniqueHashes) unique textures"
Write-Host "  extractor warnings: $($report.summary.extractorWarnings)"
Write-Host "  visual browser: $(Join-Path $OutputRoot 'texture-browser.html')"
