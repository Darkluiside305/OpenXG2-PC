param(
    [string]$OutputDir = "$PSScriptRoot\launcher\bin",
    [string]$GameDir = "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2"
)

$ErrorActionPreference = "Stop"

$compiler = "C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"
$source = Join-Path $PSScriptRoot "launcher\OpenXG2Launcher.cs"
$manifest = Join-Path $PSScriptRoot "launcher\OpenXG2Launcher.manifest"
$icon = Join-Path $PSScriptRoot "assets\icons\openxg2-launcher.ico"
$output = Join-Path $OutputDir "OpenXG2 Launcher.exe"
$selfTestReport = Join-Path $OutputDir "launcher-self-test.txt"

foreach ($required in @($compiler, $source, $manifest, $icon)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required launcher build file was not found: $required"
    }
}

New-Item -ItemType Directory -Force -Path $OutputDir | Out-Null

& $compiler `
    /nologo `
    /target:winexe `
    /platform:x86 `
    /optimize+ `
    /warn:4 `
    "/win32manifest:$manifest" `
    "/win32icon:$icon" `
    "/reference:System.dll" `
    "/reference:System.Core.dll" `
    "/reference:System.Drawing.dll" `
    "/reference:System.Windows.Forms.dll" `
    "/out:$output" `
    $source
if ($LASTEXITCODE -ne 0) {
    throw "The OpenXG2 launcher build failed with exit code $LASTEXITCODE."
}

if (Test-Path -LiteralPath $GameDir -PathType Container) {
    Remove-Item -LiteralPath $selfTestReport -Force -ErrorAction SilentlyContinue
    $argumentList = @(
        "--self-test",
        "--game-dir", ('"' + $GameDir + '"'),
        "--self-test-output", ('"' + $selfTestReport + '"')
    )
    $test = Start-Process `
        -FilePath $output `
        -ArgumentList $argumentList `
        -Wait `
        -PassThru
    if ($test.ExitCode -ne 0) {
        $details = if (Test-Path -LiteralPath $selfTestReport -PathType Leaf) {
            Get-Content -LiteralPath $selfTestReport -Raw
        } else {
            "The launcher did not create a self-test report."
        }
        throw "The OpenXG2 launcher self-test failed with exit code $($test.ExitCode).`n$details"
    }
}

Write-Host "Built OpenXG2 launcher: $output"
if (Test-Path -LiteralPath $selfTestReport -PathType Leaf) {
    Write-Host "Self-test: $selfTestReport"
}
