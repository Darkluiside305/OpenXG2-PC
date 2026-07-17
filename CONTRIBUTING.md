# Contributing

Contributions to the PC Steam modernization are welcome.

## Scope

This repository covers the retail Windows/Steam version of Extreme-G 2:

- launcher and installer
- DirectDraw/D3D compatibility configuration
- window, timing, widescreen, focus, view-distance, and texture hooks
- texture extraction, review, upscaling, and pack tooling

Nintendo 64 recompilation and ROM work are outside this repository.

## Rules

1. Do not commit original game executables or proprietary game assets.
2. Do not commit extracted textures, models, audio, tracks, or user-made packs
   containing retail material.
3. Keep changes compatible with a clean Steam installation.
4. Back up and restore files modified in the retail game directory.
5. Include focused tests or verification steps for behavior changes.
6. Preserve third-party copyright and license notices.

## Testing

Useful checks include:

```powershell
.\build_openxg2_launcher.ps1
.\build_xg2_window_shim.ps1 -Force
.\build_openxg2_installer.ps1
.\tools\test_openxg2_installer.ps1
python -m unittest tools.test_texture_upscale_core -v
python -m unittest tools.test_runtime_texture_sweep -v
```

The installer integration test requires an installed Steam copy of the game
because the repository intentionally does not include retail files.

