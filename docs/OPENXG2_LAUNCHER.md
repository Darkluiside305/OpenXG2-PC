# OpenXG2 Switch Launcher

## Purpose

`OpenXG2 Launcher.exe` is the user-facing entry point for the modern PC
compatibility build. It starts the original Steam game with the existing
DxWrapper/window-shim path and selects whether the runtime texture hook is
disabled or pointed at the installed HD pack.

The original game executable, assets, copyright sequence, menus, and gameplay
remain unchanged.

## Installed layout

The launcher and files that Windows must load beside the game are installed in:

```text
C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2\
  OpenXG2 Launcher.exe
  xg2pc.exe
  DDraw.dll
  dxwrapper.dll
  dxwrapper.ini
  openxg2_window.dll
```

Writable settings and texture-pack data remain outside `Program Files`:

```text
%LOCALAPPDATA%\OpenXG2\launcher.ini
%LOCALAPPDATA%\OpenXG2\texture_pack\installed-hd-manifest.json
%LOCALAPPDATA%\OpenXG2\texture_pack\replacements\*.png
```

The complete offline source extraction is not a runtime pack and stays in its
timestamped extraction directory.

## Texture modes

### Original Textures

The launcher passes:

```text
OPENXG2_TEXTURE_PACK=0
```

An explicit zero now overrides the old `openxg2-texture-pack.flag` fallback.
The installer removes that legacy global flag as well, so the original retail
launcher cannot accidentally turn replacement loading back on.

### HD Textures

The HD choice is enabled only when both of these conditions are true:

1. `%LOCALAPPDATA%\OpenXG2\texture_pack\installed-hd-manifest.json` exists.
2. `%LOCALAPPDATA%\OpenXG2\texture_pack\replacements` contains at least one
   PNG.

The launcher then passes:

```text
OPENXG2_TEXTURE_PACK=1
OPENXG2_TEXTURE_PACK_DIR=%LOCALAPPDATA%\OpenXG2\texture_pack
```

## Frame rate

The **Frame rate** selector controls the retail window shim without changing
the original executable or its gameplay clock. It offers:

- `30 FPS (original)`: original presentation cadence.
- `60 FPS (smooth)`: 60 Hz presentation with the complete retail race worker
  paced to 60 Hz so timers, racers, weapons, and effects remain synchronized.
- `120 FPS (experimental)`: four presentation pulses per original simulation
  step; use only for testing because the legacy DirectDraw path and monitor
  refresh may limit or destabilize it.

The choice is saved in `%LOCALAPPDATA%\OpenXG2\launcher.ini` as
`TargetFps=30`, `TargetFps=60`, or `TargetFps=120` and is passed only to the launched game as
`OPENXG2_FPS`.

## AMD and Intel geometry compatibility

The shipped DxWrapper profile uses `DdrawClampVertexZDepth = 2`. This repairs
invalid reciprocal-W values and clamps transformed vertex depth to the Direct3D
`0..1` range before submitting legacy geometry to Direct3D 9. The compatibility
setting targets screen-sized black polygons and missing geometry seen on some
AMD and Intel drivers while leaving the retail executable unchanged.

The OpenXG2 shim also detects AMD (`0x1002`) and Intel (`0x8086`) adapters and
forces D3D9 software vertex processing for the complete legacy RAMP-style
render path. It enables the 60 Hz effect cadence by default when the
presentation rate is 60 Hz. NVIDIA adapters keep the existing hardware path.
Activation is recorded in `openxg2-window.log`.

## Resolution

The **Resolution** selector controls the `-w` and `-h` arguments passed to the
original game. Common 4:3, 16:9, 16:10, ultrawide, 1440p, and 4K modes are
included, and the current Windows desktop mode is identified in the list.

OpenXG2 saves the choice independently in:

```text
%LOCALAPPDATA%\OpenXG2\launcher.ini
```

This keeps the selected resolution after Steam verifies, uninstalls, or
reinstalls the retail game. On launch, OpenXG2 also synchronizes the two
resolution lines in `LauncherSave.txt` so the original retail launcher agrees.

## Controller configuration

Open **Configure Controls...** in the launcher to use the controller profiles
already included with the Steam release. The launcher detects these files below
the game directory:

```text
Control Configs\Original Keyboard.reg
Control Configs\Updated Keyboard.reg
Control Configs\Xbox.reg
Control Configs\PS4.reg
```

Selecting a profile imports the original game's DirectInput registry format.
Before importing, OpenXG2 saves the current mapping to:

```text
%LOCALAPPDATA%\OpenXG2\controller-backup.reg
```

Use **Restore Backup** in the same dialog to return to the last mapping that
was active before a preset was imported.

The original game still owns the actual input behavior. For a fully custom
keyboard layout, use **Original Launcher** or the game's in-game key redefine
screen from the bike-select menu. This keeps custom mappings compatible with
the retail input code instead of translating them through a second input layer.

## View distance

The launcher exposes the original race renderer's draw-distance multiplier and
fog-distance scale as one preset:

| Preset | Draw multiplier | Fog scale |
| --- | ---: | ---: |
| Original (1x) | 1.0 | 0.2 |
| Extended (2x) | 2.0 | 0.15 |
| Maximum (3x) | 3.0 | 0.1 |

The runtime hook changes the arguments at the verified race-camera boundary.
Those arguments feed the original projection and track bounding-box tests, so
the feature does not replace the game's visibility logic. The corresponding
environment variables are `OPENXG2_DRAW_DISTANCE` (`6000`, `12000`, or
`18000`) and `OPENXG2_FOG_SCALE`.

## Steam handoff

The Steam build exits with code `53` when `xg2pc.exe` is started outside its
Steam environment. The launcher supplies the retail app identity before
starting the game directly:

```text
SteamAppId=582260
SteamGameId=582260
```

This avoids opening two launchers while preserving the working Steam build.
The **Original Launcher** button remains available for soundtrack, custom
controller, or other retail configuration changes.

## Automatic texture sweep

The **Automatic Sweep** button starts the installed `Texture Asset Sweep.exe`.
It cooks every supported track and bike asset in the newest extraction,
refreshes the browser, and opens the result. The process does not launch or
control the game and does not depend on unlocked races.

The helper is installed with Texture Upscale Studio at:

```text
%LOCALAPPDATA%\Programs\OpenXG2 Texture Upscale Studio\Texture Asset Sweep.exe
```

## Build and install

From the repository root:

```powershell
.\build_openxg2_launcher.ps1
.\build_openxg2_installer.ps1
```

Run `installer\output\OpenXG2-Launcher-Setup.exe` after the build. Setup asks
for the initial game resolution, rebuilds the 32-bit window shim, installs the
launcher and compatibility files beside the retail game, and removes the
legacy texture flag. The same resolution remains changeable in the launcher.

Verification reports are written to:

```text
<repository>\launcher\bin\launcher-self-test.txt
%LOCALAPPDATA%\OpenXG2\launcher-self-test.txt
```

## Verified behavior

The installed launcher was exercised through its real **Launch Game** button
in Original mode. The resulting `XG2 PC` process remained responsive and
loaded the expected local `DDRAW.dll`, `dxwrapper.dll`, and
`openxg2_window.dll`. The window shim recorded 1920x1080, 60 Hz presentation,
the 30 Hz original scheduler, and widescreen projection correction. The
texture-pack log timestamp did not change, confirming that Original mode kept
the replacement hook disabled.

The launcher installer rebuilds and copies the corrected window shim on every
install. Its self-test reports the paced 60 Hz retail race worker. This prevents
the uncapped worker from running at roughly 72 Hz on modern systems without
changing the retail executable on disk.
