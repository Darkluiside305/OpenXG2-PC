param(
    [string]$SteamDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [ValidateRange(1, 300)]
    [int]$WaitSeconds = 120
)

$ErrorActionPreference = "Stop"
$deadline = (Get-Date).AddSeconds($WaitSeconds)
$verifiedProcess = $null
$verifiedModules = $null
$manifestPath = Join-Path $SteamDir "openxg2_dxwrapper_manifest.json"
$manifest = if (Test-Path -LiteralPath $manifestPath -PathType Leaf) {
    Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
} else {
    $null
}

while ((Get-Date) -lt $deadline -and -not $verifiedProcess) {
    foreach ($process in @(Get-Process xg2pc -ErrorAction SilentlyContinue)) {
        try {
            $modules = @($process.Modules)
            $process.Refresh()
            if ($modules.ModuleName -contains "dxwrapper.dll" -and
                $modules.ModuleName -contains "openxg2_window.dll" -and
                $process.MainWindowHandle -ne 0) {
                $verifiedProcess = $process
                $verifiedModules = $modules
                break
            }
        } catch {
            # The Steam bootstrap process can disappear while its replacement starts.
        }
    }
    if (-not $verifiedProcess) {
        Start-Sleep -Milliseconds 500
    }
}

$log = Join-Path $SteamDir "dxwrapper-xg2pc.log"
if (-not $verifiedProcess) {
    if (Test-Path -LiteralPath $log) {
        Get-Content -LiteralPath $log -Tail 80
    }
    throw "No running XG2 process loaded dxwrapper.dll within $WaitSeconds seconds."
}

$verifiedProcess.Refresh()
Write-Host "Verified: the Steam-launched game loaded DxWrapper."
$verifiedProcess | Select-Object Id, Responding, MainWindowTitle, MainWindowHandle, CPU | Format-List
$verifiedModules | Where-Object {
    $_.ModuleName -match "^(?i:ddraw|dxwrapper|openxg2_window|d3d9|d3dim|d3dimm)\.dll$"
} | Select-Object ModuleName, FileName | Format-Table -AutoSize

if ($verifiedModules.ModuleName -notcontains "openxg2_window.dll") {
    throw "DxWrapper loaded, but the OpenXG2 movable-window shim did not."
}

if (Test-Path -LiteralPath $log) {
    Select-String -LiteralPath $log -Pattern "Starting DxWrapper|DxWrapper loaded by stub|CreateD9Device|Created m_IDirect3DDeviceX|Error:" |
        Select-Object -Last 30
}

$windowLog = Join-Path $SteamDir "openxg2-window.log"
if (Test-Path -LiteralPath $windowLog) {
    $proofDeadline = (Get-Date).AddSeconds([Math]::Min(15, $WaitSeconds))
    do {
        $windowLogText = Get-Content -LiteralPath $windowLog -Raw
        $proofMarkers = @(
            "verified high-rate presentation / 30 Hz simulation split gate installed",
            "race worker paced at 60 Hz",
            "verified 72-to-60 Hz race worker pacing trampoline installed",
            "verified frame-rate scheduler patch installed",
            "high-frame-rate scheduler: divisor 15.000000"
        )
        $proofResolutionMatches = [regex]::Matches(
            $windowLogText,
            "requested render resolution (\d+)x(\d+)")
        if ($proofResolutionMatches.Count -gt 0) {
            $proofResolution = $proofResolutionMatches[$proofResolutionMatches.Count - 1]
            $proofWidth = [int]$proofResolution.Groups[1].Value
            $proofHeight = [int]$proofResolution.Groups[2].Value
            if ($proofWidth * 3 -gt $proofHeight * 4) {
                $proofMarkers += @(
                    "horizontal-plus projection hook installed",
                    "aspect-safe texture rectangle hook installed",
                    "projection aspect corrected",
                    "texture rectangle safe area mapped"
                )
            }
        }
        $missingProof = @($proofMarkers | Where-Object { -not $windowLogText.Contains($_) })
        if ($missingProof.Count -eq 0) {
            break
        }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $proofDeadline)

    Write-Host "--- OpenXG2 window shim ---"
    ($windowLogText -split "`r?`n") | Select-Object -Last 20

    $resolutionMatches = [regex]::Matches($windowLogText, "requested render resolution (\d+)x(\d+)")
    $requiredFrameRateMarkers = @(
        "verified high-rate presentation / 30 Hz simulation split gate installed",
        "race worker paced at 60 Hz",
        "verified 72-to-60 Hz race worker pacing trampoline installed",
        "verified frame-rate scheduler patch installed",
        "high-frame-rate scheduler: divisor 15.000000"
    )
    foreach ($marker in $requiredFrameRateMarkers) {
        if (-not $windowLogText.Contains($marker)) {
            throw "60 FPS launch is missing runtime proof: $marker"
        }
    }
    Write-Host "Verified: 60 Hz presentation is active with original simulation scheduling."

    if ($resolutionMatches.Count -gt 0) {
        $resolution = $resolutionMatches[$resolutionMatches.Count - 1]
        $width = [int]$resolution.Groups[1].Value
        $height = [int]$resolution.Groups[2].Value
        if ($width * 3 -gt $height * 4) {
            $requiredWidescreenMarkers = @(
                "horizontal-plus projection hook installed",
                "aspect-safe texture rectangle hook installed",
                "projection aspect corrected",
                "texture rectangle safe area mapped"
            )
            foreach ($marker in $requiredWidescreenMarkers) {
                if (-not $windowLogText.Contains($marker)) {
                    throw "Widescreen launch ${width}x${height} is missing runtime proof: $marker"
                }
            }
            Write-Host "Verified: horizontal-plus 3D and aspect-safe 2D are active at ${width}x${height}."
        }
    }
}

$texturePackEnabled = $manifest -and
    $manifest.PSObject.Properties.Name -contains "TexturePack" -and
    [bool]$manifest.TexturePack
if ($texturePackEnabled) {
    $texturePackFlag = Join-Path $SteamDir "openxg2-texture-pack.flag"
    if (-not (Test-Path -LiteralPath $texturePackFlag -PathType Leaf)) {
        throw "The install manifest enables the texture pack, but its activation flag is missing."
    }

    $texturePackRoot = if ($manifest.TexturePackRoot) {
        [string]$manifest.TexturePackRoot
    } else {
        Join-Path $env:LOCALAPPDATA "OpenXG2\texture_pack"
    }
    $textureDumpDir = Join-Path $texturePackRoot "dump"
    $textureReplacementDir = Join-Path $texturePackRoot "replacements"
    $textureLog = Join-Path $texturePackRoot "texture-pack.log"
    foreach ($directory in @($textureDumpDir, $textureReplacementDir)) {
        if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
            throw "Texture-pack directory is missing: $directory"
        }
    }

    $textureDeadline = (Get-Date).AddSeconds([Math]::Min(15, $WaitSeconds))
    do {
        $textureLogText = if (Test-Path -LiteralPath $textureLog -PathType Leaf) {
            Get-Content -LiteralPath $textureLog -Raw
        } else {
            ""
        }
        $dumpFiles = @(Get-ChildItem -LiteralPath $textureDumpDir -Filter "*.png" -File -ErrorAction SilentlyContinue)
        if ($textureLogText.Contains("texture pack enabled") -and $dumpFiles.Count -gt 0) {
            break
        }
        Start-Sleep -Milliseconds 250
    } while ((Get-Date) -lt $textureDeadline)

    if (-not $textureLogText.Contains("texture pack enabled")) {
        throw "The texture pack was requested, but the live shim did not initialize it."
    }
    if ($dumpFiles.Count -eq 0) {
        throw "The texture pack initialized, but no game textures reached the D3D9 dump hook."
    }

    $replacementFiles = @(Get-ChildItem -LiteralPath $textureReplacementDir -Filter "*.png" -File -ErrorAction SilentlyContinue)
    $loadedReplacementCount = ([regex]::Matches($textureLogText, "(?m)loaded replacement ")).Count
    Write-Host "Verified: texture pack intercepted and dumped $($dumpFiles.Count) game textures."
    Write-Host "Replacement PNGs: $($replacementFiles.Count); loaded this run: $loadedReplacementCount"
    Write-Host "Texture-pack root: $texturePackRoot"
    ($textureLogText -split "`r?`n") | Select-Object -Last 15
}
