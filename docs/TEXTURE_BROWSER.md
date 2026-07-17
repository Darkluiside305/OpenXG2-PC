# OpenXG2 Texture Browser

The texture browser combines the complete PC texture crawl, verified final
D3D9 captures, and the progression-independent retail-loader sweep. It shows
each runtime-ready image once and lists every source use.

Open the newest catalog from the repository root:

```powershell
.\build_texture_browser.ps1 -Open
```

The current catalog is:

```text
%LOCALAPPDATA%\OpenXG2\full_texture_extract_<timestamp>\texture-browser.html
```

The browser is self-contained except for the lossless PNGs beside it. Search
by track, bike, source file, runtime hash, or decoded format. Click a texture
to see its exact settings and all source usages. Work status and notes are
saved locally in the browser. `Export Worklist` creates a JSON backup that can
be imported later.

## Ownership Filters

Use `Asset group` for the simple first split:

| Asset group | Contents |
| --- | --- |
| Runtime | Final D3D9 upload captures whose hashes are verified to replace in-game |
| Bikes | Bike, rider, enemy, and showcase textures decoded from `BIKES/*.cmp` |
| Tracks | Road, wall, scenery, sign, sky, and effect textures from `TRACKS/*.pcb` |
| General | Shared banks, fonts/UI, archive candidates, and loose retail images |

The adjacent `Source file` list updates to match the selected asset group. It
contains every exact source, such as `BIKES/Bike1.cmp` or
`TRACKS/aqua1.pcb`, with the number of unique textures contributed by that
file. Select `All asset groups` and `All source files` to return to the full
catalog.

Deduplicated images can belong to more than one file or asset group. The
browser records ownership per usage, so a shared image remains visible under
each correct group instead of being assigned only to its first source.

## What The Groups Mean

| Group | Contents | Upscale state |
| --- | --- | --- |
| Runtime Captures | Final uploaded pixels used by the replacement hook | Ready |
| Tracks | Swept roads, walls, scenery, signs, skies, and track effects | Ready when marked `AUTO SWEEP` |
| Bikes & Characters | Swept bike skins, riders, and character/showcase art | Ready when marked `AUTO SWEEP` |
| Fonts & UI | Decoded font glyphs and hard-edged interface art | Review until runtime-mapped |
| Loose Sources | Original image files whose in-game role needs identification | Review |
| Shared Banks | Heuristic decodes from shared resource banks | Hold |
| Archive Candidates | Possible images without fully decoded metadata | Hold |

`HOLD` does not mean the file is useless. It means the dimensions, palette, or
role must be confirmed before an AI model is allowed to reinterpret it.

## Saved Upscale Profiles

The settings live in:

```text
<repository>\texture_upscale_profiles.json
```

| Profile | Model class | Scale | Denoise | Deblur | Sharpen |
| --- | --- | ---: | --- | --- | --- |
| Track / Environment | General texture/detail | 4x | 0-10% | Off | Off during upscale |
| Bike / Character | General detail | 4x | 0-5% | 0-5% | Off during upscale |
| Font / UI Edge | Line-art or pixel-edge | 4x | Off | Off | Off |
| Source Image Review | Choose after identifying role | Do not batch | Unset | Unset | Unset |
| Candidate - Hold | None | Do not upscale | Unset | Unset | Unset |

All profiles output PNG RGBA8 in sRGB, preserve alpha, and stop at 2048 pixels
on either axis. Upscaling never installs a texture automatically.

## Format Key

The format shown on a card describes the original decoded pixels, not the PNG
you will edit:

| Label | Meaning |
| --- | --- |
| `PCB-CI8`, `CI8_*` | 8-bit indexed color plus a palette |
| `PCB-CI4`, `CI4_*` | 4-bit indexed color plus a palette |
| `FONT-CI4-A8` | Indexed font glyph decoded with its alpha coverage |
| `i8`, `PCB-I8-RAW` | 8-bit intensity/luminance |
| `ia8` | Packed intensity and alpha |
| `rgba5551le` | 16-bit color with one alpha bit, little-endian |
| `RGB565LE` | 16-bit opaque color, little-endian |
| `.bmp` | Original loose bitmap from the retail install |

`RUNTIME MATCH` means the exact upload was captured from the running game.
`AUTO SWEEP` means the identity was produced by replaying the recovered retail
PCB/CMP palette and surface rules. Swept previews come from `runtime-sweep\`;
their original logical decodes remain under `unique\` and in each record's
`decoded*` provenance fields.

## Safe Workflow

1. Choose `Tracks`, `Bikes`, or `Runtime`, then filter `Ready to upscale`.
2. Open a card and use the settings shown for that texture.
3. Mark it `Queued` and add any seam, alpha, or animation notes.
4. Upscale the file listed as `Unique PNG` into a separate output directory.
5. Compare at 100%, mark the card `Done` or `Skip`, and export the worklist.

`Queue Filtered Ready` marks only the green Ready textures matching the current
search, asset-group, source-file, profile, readiness, and work-status filters.
`Clear Filtered Ready` reverses only the matching queued Ready entries while
preserving notes and leaving Done or Skip decisions unchanged. Each button
shows how many textures it will change; the total queued count remains beside
the result count before export.

The exported JSON opens directly in `Open Texture Upscale Studio.cmd`. The v2
worklist stores stable texture snapshots and its catalog location; the studio
also accepts earlier v1 exports by resolving their IDs against the newest
texture extraction. See `TEXTURE_UPSCALE_STUDIO.md`.

Do not overwrite the source crawl. Green Ready cards have either a captured or
retail-swept runtime identity and can enter a test or approved pack. Amber
decoded-source cards remain references until an identity is established.
