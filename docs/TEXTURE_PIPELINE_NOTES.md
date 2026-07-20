# Texture Pipeline Notes - 2026-07-15

## Current state

- The original Steam `xg2pc.exe` runs through official DxWrapper and the
  OpenXG2 window shim.
- The runtime D3D9 hook can dump and replace textures without changing game
  logic or retail assets.
- The current runtime dump contains 652 unique hash-named PNGs.
- The active replacement directory is empty. The game is back to original
  textures until a new pack is deliberately installed.
- The complete retail texture crawl is available as 2,728 source instances /
  1,949 unique decoded images, alongside 652 verified final-upload identities.
  See `FULL_PC_TEXTURE_EXTRACTION.md`.
- The automatic PCB/CMP sweep now produces 1,518 unique runtime-ready track and
  bike textures without unlocking or entering races. 181 swept hashes are
  confirmed byte-for-byte by the current live capture set.
- The newest crawl includes `texture-browser.html`: a visual, searchable
  catalog with stable image IDs, source usages, saved upscale profiles, notes,
  work status, and JSON worklist import/export. See `TEXTURE_BROWSER.md`.
- `Open Texture Upscale Studio.cmd` imports that JSON, discovers local NCNN
  models, saves independent category settings, produces side-by-side previews,
  and writes verified non-installing batch manifests. See
  `TEXTURE_UPSCALE_STUDIO.md`.

Runtime paths:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\dump
%LOCALAPPDATA%\OpenXG2\texture_pack\replacements
%LOCALAPPDATA%\OpenXG2\texture_pack\texture-pack.log
```

## Original / HD switch launcher

The standalone switch launcher is installed beside the Steam game as:

```text
C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2\OpenXG2 Launcher.exe
```

It launches `xg2pc.exe` directly with Steam app identity `582260`, the current
`LauncherSave.txt` resolution/GPU/speed values, and an explicit texture mode.
Original mode sends `OPENXG2_TEXTURE_PACK=0`; HD mode sends `1` plus
`OPENXG2_TEXTURE_PACK_DIR`. The runtime hook now treats an explicit environment
selection as authoritative over the legacy flag file.

HD remains disabled until the pack root contains both
`installed-hd-manifest.json` and at least one PNG under `replacements`. The
current empty replacement directory therefore produces the expected
`HD pack not installed` state. See `OPENXG2_LAUNCHER.md` for build, install,
and verification details.

## Verified runtime texture hook

`engine/xg2_texture_pack.c` intercepts the final D3D9 texture boundary with
MinHook. It converts supported source formats to canonical BGRA, hashes the
dimensions plus pixels, writes `<hash>_<width>x<height>.png`, and loads optional
`<hash>.png` replacements.

Supported source formats currently include 32-bit RGB/A, 24-bit RGB, RGB565,
ARGB1555, ARGB4444, L8, A8, and A8L8. Render targets and depth surfaces are
filtered out. Replacement images may have different dimensions up to
2048x2048.

The first large replacement test exposed an access violation at DLL offset
`0x4376`, inside `IWICImagingFactory::CreateDecoderFromFilename`. The hook had
cached one COM/WIC factory globally and reused it from later render calls. The
fix creates and releases a WIC factory per call and balances COM initialization
on the calling thread.

After that fix, the retail process remained responsive at 1920x1080 while the
log recorded 851 replacement bindings and zero replacement decode/upload
failures. Widescreen and the 60 Hz presentation / paced 60 Hz race worker also
remained active.

## Deterministic HD experiment

`build_hd_texture_pack.ps1` and `tools/build_hd_texture_pack.py` provide a
repeatable Pillow-based builder with manifests, checksums, alpha validation,
preview sheets, and non-destructive installation.

The first 4x Sharp-AA build generated 597 replacements from 598 captures,
skipped one solid utility texture, and passed structural/runtime checks. It was
visually rejected because HUD and other assets looked smeared in the game.
Those 597 files were disabled and preserved here:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\disabled_sharp_aa_20260714_160545
```

They are not active.

## AI upscale experiment

An optional Real-ESRGAN NCNN/Vulkan backend was started but is not ready for
use. The pinned official package is:

```text
Real-ESRGAN v0.2.5.0 portable Windows NCNN release
Archive: realesrgan-ncnn-vulkan-20220424-windows.zip
SHA256: ABC02804E17982A3BE33675E4D471E91EA374E65B70167ABC09E31ACB412802D
```

Single-image tests on the RTX 3060 produced promising RGBA HUD and texture
results. A full batch exposed an old NCNN failure mode: it printed
`vkQueueSubmit failed -4` / `vkWaitForFences failed -4` after device loss but
still returned process exit code zero and wrote corrupted PNGs. The builder now
scans NCNN output for those errors and rejects the run even if the executable
claims success. Small 16x8 inputs were identified as one trigger, and minimum
dimension edge-padding was added, but that change was not fully retested before
the upscale work was paused.

The failed output was never installed and is quarantined here:

```text
%LOCALAPPDATA%\OpenXG2\texture_pack\failed_ai_hd_device_lost_20260714
```

Do not use that folder as a replacement pack.

## Complete texture extraction

The runtime hook only captures textures requested by the current menu, bike,
track, weather, and effects. The offline crawler now covers the retail install:

```text
C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2
```

The final verified run is:

```text
%LOCALAPPDATA%\OpenXG2\full_texture_extract_20260714_170735
```

It decoded all 219 `Bulk.bin` entries, 29 single-entry archives, 19 PCB files,
37 CMP files, and all 216 `Font.bin` glyph descriptors. The PNG index completed
with zero errors or hash collisions. `extract_all_pc_textures.ps1` repeats the
entire crawl into a new timestamped directory.

The decompiled palette conversion at the original loader boundary explained
the earlier mismatch: assets are uploaded as `X1R5G5B5`, use a color-key-zero
guard, and are padded to power-of-two surfaces with the final texel. The
automatic sweep reproduces those operations and records every mapping in
`texture-sweep.json`.

The refreshed catalog contains 1,989 green Ready entries: 652 captured uploads
plus swept track/bike identities after deduplication. Another 183 decoded
references remain under review and 236 heuristic decodes remain on hold. Test
and approved packs accept `runtimeReady` entries from either source while still
rejecting ordinary offline-only hashes.
