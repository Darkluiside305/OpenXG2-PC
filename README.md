# OpenXG2 PC

OpenXG2 PC is an open-source modernization layer for the **retail Windows/Steam
version of Extreme-G 2**. It keeps the original `xg2pc.exe`, game assets, boot
sequence, menus, physics, AI, and race code while improving how the game runs
on current versions of Windows.

This repository is only for the PC Steam version. It does not contain the N64
recompilation project, ROM code, RT64 work, or any Nintendo 64 assets.

> [!IMPORTANT]
> This is a work in progress. A legally installed copy of Extreme-G 2 is
> required. No game executable, game data, textures, models, music, or other
> proprietary assets are included.

## Current features

- Native OpenXG2 Windows launcher with Original and HD texture modes
- Windowed operation on modern Windows
- Widescreen projection correction
- Selectable resolutions from 800x600 through 4K and ultrawide modes
- Launcher control presets using the original game's DirectInput registry format
- 30 FPS, 60 FPS, and experimental 120 FPS presentation modes
- Original game timing preserved at 60 FPS
- Input filtering when the game window is not focused
- Extended draw-distance and fog presets
- Runtime texture dumping and hash-based texture replacement
- HD Texture Upscale Studio with review, approval, and pack creation
- Optional remote upscale server for unattended GPU processing
- Native installers and clean uninstall/restore support

The project uses [DxWrapper](https://github.com/elishacloud/dxwrapper) for the
DirectDraw/legacy Direct3D compatibility layer and an OpenXG2 32-bit shim for
game-specific window, timing, widescreen, input, view-distance, and texture
hooks.

## Version 1.3.1

- Adds AMD and Intel GPU compatibility handling for invalid legacy transformed
  vertex depth and reciprocal-W values.
- Enables DxWrapper's full `0..1` depth clamp and reciprocal-W repair before
  converted Direct3D 9 draw calls reach the graphics driver.
- Uses software vertex processing on AMD and Intel D3D9 devices so the full
  legacy RAMP-style geometry follows the older transform path. It also enables
  the 60 Hz effect cadence by default to keep plasma trails and weapons smooth.
  NVIDIA devices keep the existing path unchanged.
- Fixes screen-sized black polygons and missing geometry reported on affected
  AMD and Intel systems. The full path was validated on an AMD Radeon RX 580
  system with the Test F compatibility build.

## Version 1.3.0

- Fixed the retail race worker running at roughly 72 Hz on modern PCs by
  pacing the complete race update to 60 Hz.
- Fixed the in-game race and lap timers running faster than real time.
- Kept AI racers, weapons, effects, damage, and other race systems synchronized
  with the corrected timer instead of updating at different rates.
- Preserved smooth 60 FPS menu and race presentation without changing the
  retail executable on disk.
- Added controller preset configuration and automatic mapping backup/restore
  to the OpenXG2 launcher.
- Updated the installer self-test to verify the corrected frame-timing profile
  and controller files.

## Install

### Requirements

- Windows 10 or Windows 11
- The Steam release of Extreme-G 2 installed locally
- A clean or Steam-verified game installation is recommended

### Launcher and modernization layer

1. Close Extreme-G 2 and its original launcher.
2. Download `OpenXG2-Launcher-Setup.exe` from [Releases](../../releases) or
   from the repository's [`dist`](dist) folder.
3. Run Setup and select the existing Extreme-G 2 Steam directory. The normal
   path is:

   ```text
   C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2
   ```

4. Choose the initial game resolution.
5. Start **OpenXG2 Launcher** from the desktop or Start menu.
6. Select Original or HD textures, view distance, frame rate, and resolution,
   then click **Launch Game**.

Setup backs up graphics files that it replaces. Uninstalling OpenXG2 restores
the original files. User settings and approved HD packs are retained in
`%LOCALAPPDATA%\OpenXG2`.

### Texture tools

- `OpenXG2-Texture-Upscale-Studio-Setup.exe` installs the local texture
  browser, queue, review workflow, upscaler, automatic asset sweep, and pack
  builder.
- `OpenXG2-Remote-Upscale-Server-Setup.exe` installs the optional server-side
  worker used to process texture queues on another Windows machine.

The launcher works without either texture-tool installer.

## Build from source

### Launcher

The launcher uses the .NET Framework C# compiler included with Windows:

```powershell
.\build_openxg2_launcher.ps1
```

### 32-bit game shim

Install a 32-bit MinGW-w64 compiler that provides
`i686-w64-mingw32-gcc.exe`, then run:

```powershell
.\build_xg2_window_shim.ps1 -Force
```

The MinHook source required by the shim is included under `third_party`.

### Launcher installer

Install [Inno Setup 6](https://jrsoftware.org/isinfo.php), then run:

```powershell
.\build_openxg2_installer.ps1
```

The resulting installer is written to `installer\output`.

### Texture tools

The texture tools use Python 3, Pillow, NumPy, PyInstaller, and an optional
PyTorch backend. The packaged installers also contain the Real-ESRGAN
NCNN/Vulkan runtime. See:

- [Texture Upscale Studio](docs/TEXTURE_UPSCALE_STUDIO.md)
- [Texture installer](docs/TEXTURE_UPSCALE_INSTALLER.md)
- [Remote upscale server](docs/REMOTE_UPSCALE_SERVER.md)
- [HD texture pack format](docs/HD_TEXTURE_PACK.md)

The checked-in installers are provided for users who do not need to rebuild
the Python and NCNN/Vulkan packaging environment.

## Repository layout

```text
launcher/       OpenXG2 launcher source and application manifest
engine/         32-bit Steam game shim and texture replacement hook
installer/      Inno Setup definitions
tools/          Texture pipeline, upscaler, remote server, and tests
third_party/    MinHook source and required DxWrapper runtime files
assets/icons/   OpenXG2 application icons
docs/           Installation, texture pipeline, and technical notes
dist/           Ready-to-run Windows installers
```

## What is not included

- `xg2pc.exe` or the original launcher
- Extreme-G 2 game files or extracted assets
- HD texture packs derived from retail assets
- Ghidra, JDK, MinGW, RenderDoc, or other downloaded toolchains
- N64 recompilation source, ROM data, or RT64 components

## Project status

The 60 FPS, widescreen, resolution, input-focus, launcher, view-distance, and
runtime texture replacement paths are working on the Steam release. The
120 FPS option remains experimental because the original game simulation and
legacy renderer were designed around a 30 Hz cadence.

Bug reports should include the OpenXG2 version, Windows version, GPU, selected
settings, and the relevant log files from the game directory.

## Legal

OpenXG2 is an independent fan-made compatibility project. It is not affiliated
with or endorsed by Acclaim Entertainment, Probe Entertainment, Throwback
Entertainment, Nintendo, or Valve. Extreme-G, Extreme-G 2, and related names
and assets belong to their respective owners.

Original OpenXG2 code is released under the [MIT License](LICENSE). Bundled
third-party components retain their own licenses; see
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
