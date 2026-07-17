# Full PC Texture Extraction

## Status

The complete offline crawl of the fresh Steam install finished successfully on
2026-07-14. It is a lossless source extraction: no image was resized, filtered,
sharpened, or upscaled.

Latest output:

```text
%LOCALAPPDATA%\OpenXG2\full_texture_extract_<timestamp>
```

The stable pointer to the newest run is:

```text
%LOCALAPPDATA%\OpenXG2\full_texture_extract_latest.txt
```

Verified counts:

| Item | Count |
| --- | ---: |
| Decoded texture instances | 2,728 |
| Exact-pixel unique images | 1,949 |
| Duplicate instances | 779 |
| Track textures | 1,823 |
| CMP bike/character textures | 393 |
| Bank texture decodes/candidates | 281 |
| `Font.bin` glyphs | 216 |
| Whole-archive image candidates | 14 |
| Loose original images | 1 |
| Decoded archive entries | 248 |
| Extracted raw bank records | 526 |
| Decoder warnings/failures | 0 / 0 |
| PNG indexing errors/hash collisions | 0 / 0 |
| Automatic track/bike runtime identities | 1,518 |
| Sweep identities confirmed by live captures | 181 |

The 248 archive entries comprise all 219 entries in `Bulk.bin` plus 29
single-entry `.bin`/`.cmp` wrappers. All 19 PCB files now decode. `TK99.pcb`
uses an older uncompressed texture-table layout and contributes 15 additional
pages: 12 CI8, two little-endian RGBA5551, and one I8 page.

## Run It Again

From the repository root:

```powershell
.\extract_all_pc_textures.ps1
```

The full command now runs the automatic runtime sweep after decoding. It does
not use the save file, progression flags, menu input, or race automation, so
locked tracks and alternate routes are included from their PCB/CMP assets.

The command reads the user-owned install at:

```text
C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2
```

It creates a new timestamped output instead of overwriting an earlier crawl.
To rebuild only the PNG/index layer for an existing extraction:

```powershell
.\extract_all_pc_textures.ps1 `
  -IndexOnly `
  -OutputRoot "$env:LOCALAPPDATA\OpenXG2\full_texture_extract_<timestamp>"
```

## Output Layout

```text
manifest.json              decoder provenance and source records
texture-index.json         complete machine-readable PNG/runtime index
texture-index.csv          spreadsheet-friendly texture index
texture-browser.html       visual catalog, saved profiles, notes, and work status
textures\                  original decoder output (TGA/BMP)
png\                       lossless PNGs, preserving source folders
unique\                    one PNG per exact decoded pixel image
runtime-sweep\             retail X1R5G5B5/power-of-two upload surfaces
texture-sweep.json         decoded-source to runtime-hash provenance map
texture-index.pre-sweep.json  one-time unswept index backup
raw\decoded_banks\         all decoded archive payloads
raw\bank_records\          every recognized resource-bank record
```

`texture-index.json` and `texture-index.csv` record the source archive,
relative install path, source format, dimensions, decoded RGBA checksum,
runtime FNV hash, confidence, PNG path, and whether the same final pixel hash
was observed by the D3D9 hook.

Open the visual catalog for the newest extraction with:

```powershell
.\build_texture_browser.ps1 -Open
```

It groups textures by in-game role, explains the decoded format, and displays
the saved upscale settings for each image. See `TEXTURE_BROWSER.md` for the
category, format, profile, and worklist workflow.

## Decoder Fixes

The earlier remaster extractor was not actually traversing all of `Bulk.bin`.
Its table parser treated each record's next-payload pointer as the current
entry's offset. The corrected parser starts entry 0 at the archive header's
first-payload offset and advances using each record's next offset.

The shared compression library now decodes both archive codecs:

- `SSZL` / LZSS
- `FUHL` / adaptive LHUF

The extractor also now:

- visits every entry of multi-entry archives;
- preserves every decoded payload and resource record;
- decodes all 216 variable-height CI4 coverage glyphs in `Font.bin`;
- handles the uncompressed texture table in `TK99.pcb`;
- exports source-oriented texture pages and clearly labels heuristic image
  candidates.

## Automatic Runtime Sweep

Run the sweep alone against the newest extraction with:

```powershell
.\run_automatic_texture_sweep.ps1 -OpenBrowser
```

The decompiled retail palette loader showed the missing mapping exactly. Track
and bike palettes are converted to `X1R5G5B5`, opaque colors with zero red and
blue receive the original bit-zero guard, channels are expanded with the PC
rounding rule, and logical pages are placed in power-of-two surfaces filled
with their final logical texel. `tools\build_runtime_texture_sweep.py` replays
that path for every supported PCB/CMP texture.

The current sweep cooks 2,215 source instances into 1,518 unique runtime-ready
textures. Of those, 181 unique hashes match the existing 652-file live dump
byte-for-byte. Live captures remain the authority for generated UI/effect
textures; the sweep removes the need to unlock and visit every race for static
track and bike assets.

Use `png\`/`unique\` as decoded references and `runtime-sweep\` as the actual
upscale inputs for swept entries. Every transformed record preserves its
`decoded*` fields in `texture-index.json`, so provenance is not lost.

## Confidence Labels

- `decoded`: structurally decoded PCB, CMP, font, or known bank texture data.
- `original-file`: an image copied directly from the install.
- `candidate`: a coherence-scored interpretation of a record whose exact image
  metadata is not fully decoded yet.
- `runtime-swept`: a decoded PCB/CMP texture cooked through the recovered
  retail upload rules and assigned its replacement hash.

The latest set has 2,432 decoded images, one original-file image, and 295
explicit candidates. Candidates are retained for research but should be
reviewed before use in an HD pack.

Original game assets and generated extracts remain under `%LOCALAPPDATA%` and
must not be committed or redistributed.
