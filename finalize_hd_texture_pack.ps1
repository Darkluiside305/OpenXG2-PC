param(
    [string]$Manifest = "$env:LOCALAPPDATA\OpenXG2\texture_pack\generated_hd\hd-texture-pack.json",
    [string]$ReplacementDir = "$env:LOCALAPPDATA\OpenXG2\texture_pack\replacements",
    [switch]$Install,
    [switch]$ForceInstall
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Drawing

if (-not (Test-Path -LiteralPath $Manifest -PathType Leaf)) {
    throw "HD texture manifest was not found: $Manifest"
}

$document = Get-Content -LiteralPath $Manifest -Raw | ConvertFrom-Json
$outputDir = [IO.Path]::GetFullPath([string]$document.output_dir)
$changed = 0

foreach ($entry in @($document.entries)) {
    if ([string]$entry.status -ne "generated") {
        continue
    }
    $outputPath = Join-Path $outputDir ([string]$entry.output_file)
    if (-not (Test-Path -LiteralPath $outputPath -PathType Leaf)) {
        throw "Generated texture is missing: $outputPath"
    }
    $image = [Drawing.Image]::FromFile($outputPath)
    try {
        if ($image.RawFormat.Guid -ne [Drawing.Imaging.ImageFormat]::Png.Guid) {
            throw "Texture is not a PNG: $outputPath"
        }
        if ($image.Width -gt 2048 -or $image.Height -gt 2048) {
            throw "Texture exceeds the runtime 2048x2048 limit: $outputPath"
        }
        if ($image.PixelFormat.ToString() -notmatch "Alpha|PArgb|Argb") {
            throw "Texture has no alpha-capable pixel format: $outputPath"
        }
        $newWidth = $image.Width
        $newHeight = $image.Height
    }
    finally {
        $image.Dispose()
    }

    $newHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $outputPath).Hash.ToLowerInvariant()
    if ([int]$entry.output_width -ne $newWidth -or
        [int]$entry.output_height -ne $newHeight -or
        [string]$entry.output_sha256 -ne $newHash) {
        $entry.output_width = $newWidth
        $entry.output_height = $newHeight
        $entry.output_sha256 = $newHash
        $changed++
    }
}

$document | ConvertTo-Json -Depth 12 | Set-Content -LiteralPath $Manifest -Encoding UTF8
Write-Host "Refreshed $changed edited texture records in $Manifest"

$builder = Join-Path $PSScriptRoot "build_hd_texture_pack.ps1"
& $builder -OutputDir $outputDir -VerifyOnly
if ($LASTEXITCODE -ne 0) {
    throw "The finalized HD texture pack failed verification."
}

if ($Install) {
    $arguments = @(
        "-OutputDir", $outputDir,
        "-ReplacementDir", $ReplacementDir,
        "-Install"
    )
    if ($ForceInstall) {
        $arguments += "-ForceInstall"
    }
    & $builder @arguments
    if ($LASTEXITCODE -ne 0) {
        throw "The finalized HD texture pack could not be installed."
    }
}

Write-Host "HD texture pack is ready for the OpenXG2 Launcher."
