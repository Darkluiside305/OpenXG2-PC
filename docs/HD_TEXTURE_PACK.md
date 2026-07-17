# OpenXG2 HD Texture Builder

> Status (2026-07-14): upscaling is paused while the complete retail texture
> set is extracted. No generated replacement pack is currently active. See
> `TEXTURE_PIPELINE_NOTES.md` for the verified hook work and rejected visual
> experiments.

Use `TEXTURE_BROWSER.md` and `texture_upscale_profiles.json` for the current
visual review workflow and saved role-specific settings. The older Sharp-AA
defaults below document the rejected runtime-capture experiment; they are not
the settings for the newly extracted source masters.

This tool turns textures captured from the original PC game into a deterministic
HD replacement pack. It does not modify `xg2pc.exe` or the retail assets.

## What it does

- Builds replacements at 2x, 4x, or 8x resolution, capped at the runtime's
  2048x2048 texture limit.
- Uses edge-aware Scale2x supersampling for small HUD pieces, fonts, icons, and
  sprites.
- Uses premultiplied-alpha Lanczos resampling for track, bike, sky, and other
  photographic or continuously shaded textures.
- Applies a restrained unsharp mask after reconstruction so antialiased edges
  remain crisp.
- Skips fully transparent and solid-color utility textures.
- Writes a JSON manifest, CSV inventory, checksums, and a before/after contact
  sheet.
- Verifies every PNG before it can be installed.
- Preserves hand-made replacements unless `-ForceInstall` is explicitly used.

## First capture

The generator can only process textures the game has presented to Direct3D.
Capture menus, bike selection, and at least one full race before building:

```powershell
.\install_pc_dxwrapper_steam.ps1 -StopExisting -Width 1920 -Height 1080 -TexturePack
```

Click Play and then Continue in Steam. The dump grows as previously unseen game
content is rendered:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\dump
```

## Build and review

Build the default 4x Sharp AA pack without installing it:

```powershell
.\build_hd_texture_pack.ps1
```

The launcher creates a repo-local Python environment and installs the pinned
Pillow version automatically. Review:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\generated_hd\hd-texture-preview.png
%LOCALAPPDATA%\OpenXG2\texture_pack\generated_hd\hd-texture-pack.json
%LOCALAPPDATA%\OpenXG2\texture_pack\generated_hd\hd-texture-pack.csv
```

Alternative presets and scales are available:

```powershell
.\build_hd_texture_pack.ps1 -Scale 2 -Preset balanced
.\build_hd_texture_pack.ps1 -Scale 4 -Preset crisp
```

`sharp-aa` is the recommended default. `balanced` softens the sharpening pass;
`crisp` is more aggressive and can emphasize compression or source dithering.

## Install and run

Build, verify, and install the generated pack:

```powershell
.\build_hd_texture_pack.ps1 -Install
```

## Installing your own AI-upscaled textures

Keep the generated filenames unchanged, such as
`003155f5a46d2a15.png`, and replace the matching PNGs inside
`generated_hd`. Then refresh the manifest and install the edited pack:

```powershell
.\finalize_hd_texture_pack.ps1 -Install
```

The finalizer updates checksums and dimensions, rejects invalid PNGs and files
larger than 2048x2048, verifies the complete pack, and then writes the runtime
files to:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\replacements
```

Open **OpenXG2 Launcher**, select **HD Textures**, and launch the game. The
launcher enables the pack only when `installed-hd-manifest.json` and at least
one validated replacement are present.

Build, install, and launch the original game in one command:

```powershell
.\build_hd_texture_pack.ps1 -Install -Launch -StopExisting -Width 1920 -Height 1080
```

Installed files live in:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\replacements
```

The installer tracks generated checksums in `installed-hd-manifest.json`. If a
replacement was edited by hand, the next generated install reports a conflict
and leaves it untouched. Use `-ForceInstall` only when deliberately replacing
those custom files.

## Verify

Reopen and checksum every generated PNG without rebuilding:

```powershell
.\build_hd_texture_pack.ps1 -VerifyOnly
```

With the game running, verify that the original executable loaded the graphics
bridge and replacements:

```powershell
.\verify_pc_dxwrapper_steam.ps1
```

The live texture log is:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\texture-pack.log
```

The 2026-07-14 baseline was built from 598 captured source PNGs. It generated
and independently verified 597 replacements, skipped one solid utility
texture, and estimated 74.3 MiB of RGBA texture memory. The retail game then
remained responsive while binding 851 replacement instances with zero decode
or upload failures.

## Getting the complete asset set

The live hook only sees textures requested by the current menu, bike, track,
weather, and effects. A single gameplay session therefore cannot guarantee a
complete dump.

The deterministic one-shot route is an offline install crawler. It should run
the existing PC asset decoders over every shared/menu archive, bike CMP, and
track PCB/Bulk pair; convert every decoded image to the same canonical BGRA
layout as the runtime hook; and calculate the same dimension-plus-pixel hash.
Those files can seed the dump directory before this HD builder runs. Runtime
capture should remain enabled afterward as a safety net for procedural assets
or formats the offline decoder has not covered yet.

## Scope

This is an automated preservation-friendly first pass, not a replacement for
hand-authored HD art. It restores edge quality and reduces low-resolution
aliasing while retaining the original colors, alpha, UV layout, animation, and
game timing. New captures can be rebuilt at any time; stable texture hashes keep
the replacement names consistent.
