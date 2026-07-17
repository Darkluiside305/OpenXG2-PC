[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$DestinationRoot,

    [string]$WorklistPath,

    [string]$ExtractRoot,

    [switch]$IncludeAllModels
)

$ErrorActionPreference = "Stop"

function Get-LatestWorklist {
    $downloads = Join-Path $env:USERPROFILE "Downloads"
    if (-not (Test-Path -LiteralPath $downloads)) {
        throw "Downloads folder was not found: $downloads"
    }

    $candidates = Get-ChildItem -LiteralPath $downloads -File -Filter "*.json" |
        Sort-Object LastWriteTime -Descending

    foreach ($candidate in $candidates) {
        if ($candidate.Length -gt 20MB) {
            continue
        }

        if (Select-String -LiteralPath $candidate.FullName -SimpleMatch "openxg2.texture-worklist" -Quiet) {
            return $candidate.FullName
        }
    }

    throw "No OpenXG2 texture worklist was found in $downloads. Export one from the Texture Browser first."
}

function Get-CurrentExtractRoot {
    $pointer = Join-Path $env:LOCALAPPDATA "OpenXG2\full_texture_extract_latest.txt"
    if (-not (Test-Path -LiteralPath $pointer)) {
        throw "The latest extraction pointer was not found: $pointer"
    }

    $path = (Get-Content -LiteralPath $pointer -Raw).Trim()
    if (-not (Test-Path -LiteralPath (Join-Path $path "texture-index.json"))) {
        throw "The extraction is incomplete or missing texture-index.json: $path"
    }

    return $path
}

function Get-SelectedPyTorchModels {
    param([string]$SettingsPath)

    if (-not (Test-Path -LiteralPath $SettingsPath)) {
        return @()
    }

    $settings = Get-Content -LiteralPath $SettingsPath -Raw | ConvertFrom-Json
    $models = foreach ($profile in $settings.profiles.PSObject.Properties.Value) {
        if ($profile.enabled -and $profile.backend -eq "pytorch" -and $profile.model) {
            [string]$profile.model
        }
    }

    return @($models | Sort-Object -Unique)
}

if (-not $DestinationRoot) {
    $DestinationRoot = if (Test-Path -LiteralPath "D:\") {
        "D:\openXG2"
    }
    else {
        Join-Path ([Environment]::GetFolderPath("Desktop")) "OpenXG2 Server Transfer"
    }
}

if (-not $WorklistPath) {
    $WorklistPath = Get-LatestWorklist
}
if (-not $ExtractRoot) {
    $ExtractRoot = Get-CurrentExtractRoot
}

$WorklistPath = (Resolve-Path -LiteralPath $WorklistPath).Path
$ExtractRoot = (Resolve-Path -LiteralPath $ExtractRoot).Path
$repoRoot = $PSScriptRoot
$installer = Join-Path $repoRoot "installer\output\OpenXG2-Texture-Upscale-Studio-Setup.exe"
$settingsPath = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_upscale_studio\settings.json"
$modelsRoot = Join-Path $env:LOCALAPPDATA "OpenXG2\texture_upscale_studio\models"

if (-not (Test-Path -LiteralPath $installer)) {
    throw "Texture Upscale Studio installer was not found: $installer"
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$bundleRoot = Join-Path $DestinationRoot "OpenXG2-Upscale-Server-$stamp"
$extractDestination = Join-Path $bundleRoot "source-textures"
$modelsDestination = Join-Path $bundleRoot "models"
$runsDestination = Join-Path $bundleRoot "completed-runs"

New-Item -ItemType Directory -Path $bundleRoot, $extractDestination, $modelsDestination, $runsDestination -Force | Out-Null

Write-Host "Copying Texture Upscale Studio installer..."
Copy-Item -LiteralPath $installer -Destination (Join-Path $bundleRoot "OpenXG2-Texture-Upscale-Studio-Setup.exe") -Force

Write-Host "Copying worklist..."
Copy-Item -LiteralPath $WorklistPath -Destination (Join-Path $bundleRoot "openxg2-texture-worklist.json") -Force

Write-Host "Copying lossless source texture extraction..."
Get-ChildItem -LiteralPath $ExtractRoot -Force | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination $extractDestination -Recurse -Force
}

$modelNames = if ($IncludeAllModels) {
    if (Test-Path -LiteralPath $modelsRoot) {
        @(Get-ChildItem -LiteralPath $modelsRoot -File | Select-Object -ExpandProperty Name)
    }
    else {
        @()
    }
}
else {
    Get-SelectedPyTorchModels -SettingsPath $settingsPath
}

foreach ($modelName in $modelNames) {
    $modelPath = Join-Path $modelsRoot $modelName
    if (Test-Path -LiteralPath $modelPath) {
        Write-Host "Copying selected model: $modelName"
        Copy-Item -LiteralPath $modelPath -Destination $modelsDestination -Force
    }
    else {
        Write-Warning "Selected model was not found and was not bundled: $modelName"
    }
}

$readme = @"
OPENXG2 TEXTURE UPSCALE SERVER BUNDLE
=====================================

This bundle does not contain or require the retail game.

SERVER SETUP
1. Run OpenXG2-Texture-Upscale-Studio-Setup.exe.
2. If this bundle contains .pth/.pt/.safetensors files in models, open the
   Studio and install its PyTorch backend once. Then copy those model files to:
   %LOCALAPPDATA%\OpenXG2\texture_upscale_studio\models
3. Open Texture Upscale Studio and select Import Worklist.
4. Select openxg2-texture-worklist.json from this folder.
5. When the Studio asks for the extraction directory, select source-textures.
6. Set Output root to the completed-runs folder in this bundle.
7. Check the profile/model settings, then use Run Unattended.

RETURN TO THE GAME PC
1. Copy the completed-runs folder back to the game PC.
2. Open Texture Upscale Studio on the game PC.
3. Use Load Run and select each upscale-run.json under completed-runs.
4. Review and approve the results.
5. Use Finalize & Install Pack to install all approved textures in the launcher.

SOURCE DETAILS
Worklist: $WorklistPath
Extraction: $ExtractRoot
Bundled models: $($modelNames -join ", ")
Created: $(Get-Date -Format "yyyy-MM-dd HH:mm:ss K")
"@
Set-Content -LiteralPath (Join-Path $bundleRoot "SERVER-README.txt") -Value $readme -Encoding utf8

$totalBytes = (Get-ChildItem -LiteralPath $bundleRoot -File -Recurse | Measure-Object Length -Sum).Sum
Write-Host ""
Write-Host "Server bundle ready: $bundleRoot" -ForegroundColor Green
Write-Host ("Bundle size: {0:N2} MB" -f ($totalBytes / 1MB))
Write-Host "Copy this one folder to the server. The game does not need to be installed there."

Start-Process explorer.exe -ArgumentList ('/select,"{0}"' -f $bundleRoot)
