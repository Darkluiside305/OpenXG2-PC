param(
    [string]$SourceDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2",
    [string]$RuntimeDir = "$env:LOCALAPPDATA\OpenXG2\DxWrapperRuntime",
    [ValidateSet("Minimal", "Compat")]
    [string]$Profile = "Minimal",
    [ValidateRange(320, 7680)]
    [int]$Width = 640,
    [ValidateRange(200, 4320)]
    [int]$Height = 480,
    [ValidateRange(0, 9)]
    [int]$Device = 1,
    [switch]$StopExisting
)

$ErrorActionPreference = "Stop"

$dxVersion = "v1.7.8400.25"
$packageDir = Join-Path $PSScriptRoot "third_party\dxwrapper-$dxVersion"
$sourceExe = Join-Path $SourceDir "xg2pc.exe"
$runtimeExe = Join-Path $RuntimeDir "xg2pc.exe"
$configTemplate = Join-Path $PSScriptRoot "dxwrapper_xg2.ini"
$dxwrapperDll = Join-Path $packageDir "dxwrapper.dll"
$ddrawStub = Join-Path $packageDir "Stub\ddraw.dll"
$runtimeConfig = Join-Path $RuntimeDir "dxwrapper.ini"
$runtimeLog = Join-Path $RuntimeDir "dxwrapper-xg2pc.log"

foreach ($required in @($sourceExe, $configTemplate, $dxwrapperDll, $ddrawStub)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required file was not found: $required"
    }
}

if ($StopExisting) {
    Get-Process xg2pc -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Milliseconds 500
}

New-Item -ItemType Directory -Force -Path $RuntimeDir | Out-Null

Copy-Item -Path (Join-Path $SourceDir "*") -Destination $RuntimeDir -Recurse -Force

# Remove only compatibility files managed by this launcher. Game assets and saves remain intact.
@(
    "DDraw.dll",
    "D3DIM.dll",
    "D3DImm.dll",
    "dgVoodoo.conf",
    "dxwrapper.dll",
    "dxwrapper.ini",
    "dxwrapper-xg2pc.log"
) | ForEach-Object {
    Remove-Item -LiteralPath (Join-Path $RuntimeDir $_) -Force -ErrorAction SilentlyContinue
}

Copy-Item -LiteralPath $ddrawStub -Destination (Join-Path $RuntimeDir "DDraw.dll") -Force
Copy-Item -LiteralPath $dxwrapperDll -Destination (Join-Path $RuntimeDir "dxwrapper.dll") -Force
Copy-Item -LiteralPath $configTemplate -Destination $runtimeConfig -Force

if ($Profile -eq "Compat") {
    $config = Get-Content -LiteralPath $runtimeConfig -Raw
    $config = $config.Replace("DdrawEmulateSurface        = 0", "DdrawEmulateSurface        = 1")
    $config = $config.Replace("DdrawEmulateLock           = 0", "DdrawEmulateLock           = 1")
    $config = $config.Replace("DdrawUseShadowSurface      = 0", "DdrawUseShadowSurface      = 1")
    $config = $config.Replace("DdrawKeepAllInterfaceCache = 0", "DdrawKeepAllInterfaceCache = 1")
    $config = $config.Replace("DdrawLimitTextureFormats   = 0", "DdrawLimitTextureFormats   = 1")
    $config = $config.Replace("DdrawLimitDisplayModeCount = 0", "DdrawLimitDisplayModeCount = 1")
    Set-Content -LiteralPath $runtimeConfig -Value $config -Encoding Ascii
}

$manifest = [ordered]@{
    Created = Get-Date -Format o
    Profile = $Profile
    Source = $SourceDir
    Runtime = $RuntimeDir
    Arguments = "-d$Device -i1 -w$Width -h$Height -s90"
    DxWrapperVersion = $dxVersion
    DxWrapperBuild = "Official release"
    GameSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $runtimeExe).Hash
    DDrawSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $RuntimeDir "DDraw.dll")).Hash
    DxWrapperSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $RuntimeDir "dxwrapper.dll")).Hash
}
$manifest | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $RuntimeDir "openxg2_dxwrapper_manifest.json") -Encoding Ascii

$arguments = "-d$Device -i1 -w$Width -h$Height -s90"
$game = Start-Process -FilePath $runtimeExe -ArgumentList $arguments -WorkingDirectory $RuntimeDir -PassThru

Start-Sleep -Seconds 4
$game.Refresh()
if ($game.HasExited) {
    $logTail = if (Test-Path -LiteralPath $runtimeLog) {
        (Get-Content -LiteralPath $runtimeLog -Tail 40) -join [Environment]::NewLine
    } else {
        "DxWrapper did not create a log."
    }
    throw "XG2 exited during startup with code $($game.ExitCode).`n$logTail"
}

Write-Host "XG2 is running through the isolated DxWrapper runtime."
Write-Host "PID: $($game.Id)"
Write-Host "Profile: $Profile"
Write-Host "Runtime: $RuntimeDir"
Write-Host "Log: $runtimeLog"

$game.Modules | Where-Object {
    $_.ModuleName -match "^(?i:ddraw|dxwrapper|d3d9|d3dim|d3dimm)\.dll$"
} | Select-Object ModuleName, FileName | Format-Table -AutoSize
