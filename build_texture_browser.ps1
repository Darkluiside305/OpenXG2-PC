param(
    [string]$ExtractRoot = "",
    [switch]$Open
)

$ErrorActionPreference = "Stop"

$builder = Join-Path $PSScriptRoot "tools\build_texture_browser.py"
$profiles = Join-Path $PSScriptRoot "texture_upscale_profiles.json"
$venvPython = Join-Path $PSScriptRoot ".tools\hd-texture-venv\Scripts\python.exe"

if ([string]::IsNullOrWhiteSpace($ExtractRoot)) {
    $latestPointer = Join-Path $env:LOCALAPPDATA "OpenXG2\full_texture_extract_latest.txt"
    if (-not (Test-Path -LiteralPath $latestPointer -PathType Leaf)) {
        throw "The latest texture extraction pointer was not found: $latestPointer"
    }
    $ExtractRoot = (Get-Content -LiteralPath $latestPointer -Raw).Trim()
}

foreach ($required in @($builder, $profiles, $venvPython)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required texture browser file was not found: $required"
    }
}
if (-not (Test-Path -LiteralPath $ExtractRoot -PathType Container)) {
    throw "Texture extraction directory was not found: $ExtractRoot"
}

$index = Join-Path $ExtractRoot "texture-index.json"
if (-not (Test-Path -LiteralPath $index -PathType Leaf)) {
    throw "Texture index was not found: $index"
}

& $venvPython $builder `
    --extract-root $ExtractRoot `
    --profiles $profiles
if ($LASTEXITCODE -ne 0) {
    throw "Texture browser generation failed with exit code $LASTEXITCODE."
}

$browser = Join-Path $ExtractRoot "texture-browser.html"
Write-Host "OpenXG2 texture browser: $browser"
if ($Open) {
    Start-Process -FilePath $browser | Out-Null
}
