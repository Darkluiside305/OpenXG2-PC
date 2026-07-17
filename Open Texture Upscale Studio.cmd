@echo off
if "%~1"=="" (
    start "OpenXG2 Texture Upscale Studio" powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0open_texture_upscale_studio.ps1"
) else (
    start "OpenXG2 Texture Upscale Studio" powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0open_texture_upscale_studio.ps1" -Worklist "%~1"
)
