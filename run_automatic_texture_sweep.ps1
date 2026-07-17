param(
    [string]$ExtractRoot = "",
    [switch]$OpenBrowser
)

$ErrorActionPreference = "Stop"

$sweeper = Join-Path $PSScriptRoot "tools\build_runtime_texture_sweep.py"
$profiles = Join-Path $PSScriptRoot "texture_upscale_profiles.json"
$python = Join-Path $PSScriptRoot ".tools\hd-texture-venv\Scripts\python.exe"

foreach ($required in @($sweeper, $profiles, $python)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required automatic sweep file was not found: $required"
    }
}

if ([string]::IsNullOrWhiteSpace($ExtractRoot)) {
    $pointer = Join-Path $env:LOCALAPPDATA "OpenXG2\full_texture_extract_latest.txt"
    if (-not (Test-Path -LiteralPath $pointer -PathType Leaf)) {
        throw "The latest texture extraction pointer was not found: $pointer"
    }
    $ExtractRoot = (Get-Content -LiteralPath $pointer -Raw).Trim()
}

$arguments = @(
    $sweeper,
    "--extract-root", $ExtractRoot,
    "--profiles", $profiles
)
if ($OpenBrowser) {
    $arguments += "--open-browser"
}

& $python @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Automatic texture sweep failed with exit code $LASTEXITCODE."
}

$reportPath = Join-Path $ExtractRoot "texture-sweep.json"
$report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
Write-Host ""
Write-Host "Automatic texture sweep completed."
Write-Host "  runtime-ready textures: $($report.summary.uniqueRuntimeTextures)"
Write-Host "  validated against captures: $($report.summary.observedUniqueRuntimeTextures)"
Write-Host "  browser: $(Join-Path $ExtractRoot 'texture-browser.html')"
