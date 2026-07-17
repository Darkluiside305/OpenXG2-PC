# OpenXG2 Texture Upscale Studio

Texture Upscale Studio is the local-model GUI for the lossless PC texture
crawl. It imports the JSON worklist exported by `texture-browser.html`, resolves
each stable texture ID back to its source PNG, and creates reviewable HD master
images. It never modifies the retail game, source crawl, or active replacement
directory.

## Launch

Double-click:

```text
<repository>\Open Texture Upscale Studio.cmd
```

An exported worklist JSON can also be dragged onto that `.cmd` file to import
it immediately.

Or run it from PowerShell:

```powershell
cd C:\path\to\OpenXG2-PC
.\open_texture_upscale_studio.ps1
```

The launcher uses the existing repo-local Python/Pillow environment. Saved GUI
settings live at:

```text
%LOCALAPPDATA%\OpenXG2\texture_upscale_studio\settings.json
```

For another Windows machine or processing server, use the installer described
in `TEXTURE_UPSCALE_INSTALLER.md`. Its NCNN backend is self-contained. Optional
PyTorch models use one shared GPU runtime installed from inside the Studio.

## Workflow

1. Run **Automatic Sweep** from OpenXG2 Launcher, then choose `Tracks`, `Bikes`,
   or `Runtime` in the refreshed browser and mark wanted green Ready textures
   `Queued`.
2. Select `Export Worklist` in the browser.
3. Open Texture Upscale Studio and select `Import Worklist`.
4. Select a queue row. Its category profile opens automatically.
5. Choose the profile's NCNN or PyTorch backend, adjust its settings, and select
   `Preview`.
6. Compare the original and result, then select `Run Queue`.
7. Review the completed textures and approve only the versions ready for the
   final HD pack.

For a long batch, select `Run Unattended`. It launches a separate background
worker, so the Studio can be closed and a Remote Desktop session can be
disconnected. The worker checkpoints after every texture. Its run can be
continued with the installed **Resume Last Unattended Run** Start Menu shortcut.

Browser entries marked `Queued` are included automatically. The queue buttons
can include or exclude individual rows without changing the browser worklist.

## Review And Approval

Every successfully generated texture starts as `Pending`. When a normal queue
finishes, the Studio opens its `Review` tab automatically. `Load Run` can open
any earlier `upscale-run.json` manually.

The Review tab provides the original and upscaled images side by side. Use the
zoom control to inspect edges and transparency, then drag either image to pan.
Each result can be marked `Approved`, `Rejected`, or returned to `Pending`.
Notes and decisions are written atomically into that run's
`upscale-run.json`, so a review can be stopped and resumed later. Approving or
rejecting advances to the next pending texture.

`Build Approved Pack` scans all timestamped runs in the configured output
folder and includes only approved results. This supports small iterative
batches: approvals accumulate across runs. If the same runtime texture hash is
approved more than once, the most recently approved run version wins. Rejected
and pending results are excluded.

Approved packs are versioned under:

```text
%LOCALAPPDATA%\OpenXG2\approved_texture_packs\approved_YYYYMMDD_HHMMSS
```

After a pack is built, the Studio can select it in OpenXG2 Launcher for the
next game launch. Each pack contains `approved-texture-pack.json`,
`installed-hd-manifest.json`, and the approved hash-named PNG replacements.

When the review is finished, select **Finalize & Install Pack** in the bottom
toolbar. It performs the approved-pack build, installs/selects the resulting
pack in OpenXG2 Launcher, and opens the launcher. The launcher will show
**HD Textures** as available for the next game launch.

## Test Small Batches

The game does not need a complete HD pack. Its texture hook replaces only the
verified runtime hashes present in the active `replacements` directory and
leaves every other texture original.

1. Use `Clear Included`, then include one texture or a small related group.
2. Select `Run Queue` and review the generated result.
3. Select `Test Last Run` in the bottom toolbar.
4. The Studio creates a separate sparse pack and opens OpenXG2 Launcher with
   HD mode selected.
5. Launch the game and visit the menu, bike, or track that uses those textures.
6. Select `Use Original` when the test is finished.

The game must be closed before `Test Last Run` is used because replacements
are loaded when Direct3D creates each texture. Test packs are versioned under:

```text
%LOCALAPPDATA%\OpenXG2\texture_test_packs\batch_YYYYMMDD_HHMMSS
```

This does not edit or empty the normal full pack at
`%LOCALAPPDATA%\OpenXG2\texture_pack`. Each test batch includes a manifest and
only the hash-named PNGs from that Studio run.

## Local Models

The verified local NCNN/Vulkan runtime is detected automatically:

```text
<repository>\.tools\realesrgan-ncnn-vulkan-20220424
```

Included models:

| Model | Default use |
| --- | --- |
| `realesrgan-x4plus` | Tracks, environments, bikes, and characters |
| `realesrgan-x4plus-anime` | Fonts and hard-edged UI textures |
| `realesr-animevideov3` | Optional 2x/3x/4x local model |

The model directory control accepts other NCNN models when matching `.param`
and `.bin` files are present. No model is downloaded by the GUI.

The Studio also supports Spandrel-compatible PyTorch checkpoints with these
extensions:

```text
.pth  .pt  .ckpt  .safetensors
```

Select **Install / Repair GPU Backend** once to create the shared CUDA runtime
under `%LOCALAPPDATA%\OpenXG2\texture_upscale_studio\pytorch-runtime`. This is a
large one-time download. Then select **Import PyTorch Model** to copy a model
into the persistent `models` directory and choose `PyTorch / Spandrel` on the
category profile. The model remains loaded while a preview or queue runs, so it
is not reloaded for every texture.

`4x-PBRify_UpscalerV4.pth` is detected as a 4x DAT model. Use it first on the
Track / Environment profile. Keep Font / UI Edge on the NCNN anime model;
PBR-oriented models are not intended for text and HUD glyphs.

## Category Settings

Every category has independent persistent settings:

- backend, model, and 2x/3x/4x scale;
- GPU, loader/processor/saver threads, tile size, and TTA;
- minimum padded input and maximum output dimension;
- AI mix strength;
- Lanczos or nearest-neighbor base/alpha resizing;
- source-alpha preservation;
- post-sharpen amount, radius, and threshold.

`AI mix` is the main anti-smear control. At 100%, color comes entirely from the
local model. Lower values blend the model result with a clean deterministic
resize. Source alpha is restored after inference, so model artifacts cannot
change HUD or glyph silhouettes.

`Source Review` and `Candidate Hold` are disabled by default. They must be
enabled deliberately before those uncertain images can run.

PyTorch DAT inference defaults to CUDA FP32 because this architecture does not
support FP16 safely in Spandrel. Tile size `0` selects an automatic starting
size and retries smaller tiles after a CUDA memory error. An explicit tile size
of `64` or `32` is useful on GPUs with less memory. Tile overlap provides model
context at each seam; `16` is the default.

## Outputs

Preview images are written under:

```text
%LOCALAPPDATA%\OpenXG2\texture_upscale_studio\runs\preview
```

Each queue run gets a timestamped directory containing:

```text
masters\                 generated PNG RGBA8 images grouped by category
upscale-run.json         sources, checksums, settings, models, and results
upscale-worker.log       unattended worker progress and diagnostics
unattended-plan.json     resumable unattended job definition
```

`upscale-run.json` is updated atomically after every texture. A resumed worker
validates each completed output checksum, skips valid masters, and retries only
unfinished or failed textures.

The runner verifies every PNG, dimensions, RGBA mode, and checksum. It also
treats Vulkan device-loss messages as failures even when the old NCNN program
incorrectly returns exit code zero. A device-loss error stops the remaining
queue rather than producing a batch of corrupted files.

The queue outputs remain source-oriented HD masters. `Test Last Run` copies
only results with a captured or automatically swept runtime identity into a
separate runtime-ready pack and renames each master to its exact 16-digit
Direct3D texture hash. Ordinary offline-only results are skipped instead of
producing a silent no-op pack. Use this sparse test path for quick experiments;
use `Build Approved Pack` for the curated HD pack.
