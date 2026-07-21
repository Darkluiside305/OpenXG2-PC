param(
    [string]$SetupPath = "$PSScriptRoot\..\installer\output\OpenXG2-Launcher-Setup.exe"
)

$ErrorActionPreference = "Stop"

$project = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$testRoot = [IO.Path]::GetFullPath((Join-Path $project "installer\launcher-install-test"))
$projectPrefix = $project.TrimEnd([IO.Path]::DirectorySeparatorChar) + [IO.Path]::DirectorySeparatorChar
if (-not $testRoot.StartsWith($projectPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Refusing to use a test root outside the project: $testRoot"
}

if (Test-Path -LiteralPath $testRoot) {
    Remove-Item -LiteralPath $testRoot -Recurse -Force
}

$game = Join-Path $testRoot "Extreme-G 2"
$backup = Join-Path $testRoot "backup"
$steam = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2"
$legacy = Join-Path $env:LOCALAPPDATA "OpenXG2\SteamGraphicsBackup"
$setup = [IO.Path]::GetFullPath($SetupPath)

New-Item -ItemType Directory -Path $game, $backup -Force | Out-Null
foreach ($name in @("xg2pc.exe", "Play Extreme G-2.exe")) {
    Copy-Item -LiteralPath (Join-Path $steam $name) -Destination $game
}
foreach ($name in @("DDraw.dll", "D3DImm.dll", "dgVoodoo.conf", "LauncherSave.txt")) {
    Copy-Item -LiteralPath (Join-Path $legacy $name) -Destination $game
}
$controlConfigs = Join-Path $steam "Control Configs"
if (Test-Path -LiteralPath $controlConfigs -PathType Container) {
    Copy-Item -LiteralPath $controlConfigs -Destination $game -Recurse
}

$before = @{}
foreach ($name in @(
    "xg2pc.exe",
    "Play Extreme G-2.exe",
    "DDraw.dll",
    "D3DImm.dll",
    "dgVoodoo.conf",
    "LauncherSave.txt"
)) {
    $before[$name] = (Get-FileHash -LiteralPath (Join-Path $game $name) -Algorithm SHA256).Hash
}

$install = Start-Process `
    -FilePath $setup `
    -ArgumentList @(
        "/VERYSILENT",
        "/SUPPRESSMSGBOXES",
        "/NORESTART",
        "/CURRENTUSER",
        "/TASKS=!desktopicon",
        "/RESOLUTION=1920x1080",
        ('/DIR="' + $game + '"'),
        ('/BACKUPROOT="' + $backup + '"')
    ) `
    -Wait `
    -PassThru
if ($install.ExitCode -ne 0) {
    throw "Setup failed with exit code $($install.ExitCode)"
}

$installedFiles = @(
    "OpenXG2 Launcher.exe",
    "DDraw.dll",
    "dxwrapper.dll",
    "dxwrapper.ini",
    "openxg2_window.dll",
    "unins000.exe"
)
$missing = @($installedFiles | Where-Object {
    -not (Test-Path -LiteralPath (Join-Path $game $_) -PathType Leaf)
})
if ($missing) {
    throw "Installed files are missing: $($missing -join ', ')"
}

$installedConfig = Get-Content -LiteralPath (Join-Path $game "dxwrapper.ini") -Raw
if ($installedConfig -notmatch '(?m)^DdrawClampVertexZDepth\s*=\s*2\s*$') {
    throw "Installed DxWrapper profile is missing the AMD/Intel vertex-depth compatibility fix"
}

$report = Join-Path $testRoot "installed-launcher-self-test.txt"
$launcherTest = Start-Process `
    -FilePath (Join-Path $game "OpenXG2 Launcher.exe") `
    -ArgumentList @(
        "--self-test",
        "--game-dir", ('"' + $game + '"'),
        "--self-test-output", ('"' + $report + '"')
    ) `
    -Wait `
    -PassThru
if ($launcherTest.ExitCode -ne 0) {
    throw "Installed launcher self-test failed with exit code $($launcherTest.ExitCode)"
}
$reportText = Get-Content -LiteralPath $report -Raw
if ($reportText -notmatch '(?m)^Resolution: 1920 x 1080\r?$' -or
    $reportText -notmatch '(?m)^Arguments: .* -w1920 -h1080 ' -or
    $reportText -notmatch '(?m)^Controller presets found: 4/4\r?$') {
    throw "Setup did not apply the selected 1920x1080 resolution"
}

$uninstall = Start-Process `
    -FilePath (Join-Path $game "unins000.exe") `
    -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") `
    -Wait `
    -PassThru
if ($uninstall.ExitCode -ne 0) {
    throw "Uninstall failed with exit code $($uninstall.ExitCode)"
}
Start-Sleep -Milliseconds 700

$restored = @{}
foreach ($name in $before.Keys) {
    $path = Join-Path $game $name
    $restored[$name] = (Test-Path -LiteralPath $path -PathType Leaf) -and
        ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq $before[$name])
}
$modernFilesRemoved = @(
    "OpenXG2 Launcher.exe",
    "dxwrapper.dll",
    "dxwrapper.ini",
    "openxg2_window.dll"
) | ForEach-Object {
    -not (Test-Path -LiteralPath (Join-Path $game $_))
}

$failedRestores = @($restored.GetEnumerator() | Where-Object { -not $_.Value })
$failedRemovals = @($modernFilesRemoved | Where-Object { -not $_ })
if ($failedRestores) {
    throw "Uninstall did not restore: $($failedRestores.Name -join ', ')"
}
if ($failedRemovals) {
    throw "Uninstall left one or more modernization files behind"
}

[pscustomobject]@{
    SetupExit = $install.ExitCode
    LauncherSelfTest = $launcherTest.ExitCode
    UninstallExit = $uninstall.ExitCode
    RetailFilesRestored = $true
    ModernFilesRemoved = $true
    BackupFiles = (Get-ChildItem -LiteralPath $backup -File | Measure-Object).Count
    SelfTestReport = $report
}

Write-Host "OpenXG2 Launcher Setup integration test passed." -ForegroundColor Green
Get-Content -LiteralPath $report
