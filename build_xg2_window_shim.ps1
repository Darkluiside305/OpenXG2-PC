param(
    [switch]$Force,
    [string]$Compiler
)

$ErrorActionPreference = "Stop"
$source = Join-Path $PSScriptRoot "engine\xg2_window_shim.c"
$textureSource = Join-Path $PSScriptRoot "engine\xg2_texture_pack.c"
$textureHeader = Join-Path $PSScriptRoot "engine\xg2_texture_pack.h"
$minHookDir = Join-Path $PSScriptRoot "third_party\minhook-v1.3.4"
$minHookInclude = Join-Path $minHookDir "include"
$minHookSources = @(
    (Join-Path $minHookDir "src\buffer.c"),
    (Join-Path $minHookDir "src\hook.c"),
    (Join-Path $minHookDir "src\trampoline.c"),
    (Join-Path $minHookDir "src\hde\hde32.c")
)
$minHookHeaders = @(
    (Join-Path $minHookDir "include\MinHook.h"),
    (Join-Path $minHookDir "src\buffer.h"),
    (Join-Path $minHookDir "src\trampoline.h"),
    (Join-Path $minHookDir "src\hde\hde32.h"),
    (Join-Path $minHookDir "src\hde\pstdint.h"),
    (Join-Path $minHookDir "src\hde\table32.h")
)
$output = Join-Path $PSScriptRoot "engine\openxg2_window.dll"
$compiler = $Compiler
if (-not $compiler) {
    $localCompiler = Join-Path $PSScriptRoot "tools\mingw32\bin\i686-w64-mingw32-gcc.exe"
    if (Test-Path -LiteralPath $localCompiler -PathType Leaf) {
        $compiler = $localCompiler
    } else {
        $siblingCompiler = Join-Path $PSScriptRoot "..\openxg2\tools\mingw32\bin\i686-w64-mingw32-gcc.exe"
        if (Test-Path -LiteralPath $siblingCompiler -PathType Leaf) {
            $compiler = $siblingCompiler
        } else {
            $command = Get-Command i686-w64-mingw32-gcc -ErrorAction SilentlyContinue
            if ($command) {
                $compiler = $command.Source
            }
        }
    }
}
$buildInputs = @($source, $textureSource, $textureHeader) + $minHookSources + $minHookHeaders

if (-not $compiler) {
    throw "A 32-bit MinGW-w64 compiler is required. Install i686-w64-mingw32-gcc or pass -Compiler with its full path."
}

foreach ($required in ($buildInputs + @($compiler))) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required window-shim build file was not found: $required"
    }
}

if (-not $Force -and (Test-Path -LiteralPath $output -PathType Leaf) -and
    (Get-Item -LiteralPath $output).LastWriteTimeUtc -ge
        ($buildInputs | Get-Item | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1).LastWriteTimeUtc) {
    Write-Host "OpenXG2 window shim is up to date: $output"
    return
}

& $compiler `
    -std=c11 `
    -O2 `
    -Wall `
    -Wextra `
    -Werror `
    -Wno-unused-parameter `
    -I $minHookInclude `
    -shared `
    -static-libgcc `
    -o $output `
    $source `
    $textureSource `
    $minHookSources `
    -luser32 `
    -lole32 `
    -lwindowscodecs `
    -luuid `
    -ldxguid
if ($LASTEXITCODE -ne 0) {
    throw "The 32-bit OpenXG2 window shim build failed with exit code $LASTEXITCODE."
}

Write-Host "Built 32-bit OpenXG2 window shim: $output"
