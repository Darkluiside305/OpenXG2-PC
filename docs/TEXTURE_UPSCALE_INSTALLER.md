# Texture Upscale Studio Installer

The Windows installer packages the Studio, its resumable unattended worker,
the automatic Texture Asset Sweep tool, Pillow, Python, the verified
Real-ESRGAN NCNN/Vulkan executable, and all three NCNN model families. Python
and the OpenXG2 source repository are not required on the processing machine.

Spandrel-compatible PyTorch models use one shared external runtime so the large
CUDA libraries are not duplicated inside both the Studio and worker EXEs. The
Studio's **Install / Repair GPU Backend** action creates that runtime once. The
same runtime is then used by interactive previews and unattended queues.

## Server Requirements

- 64-bit Windows 10/11 or Windows Server with Desktop Experience;
- a Vulkan-capable GPU with its current vendor graphics driver;
- Python 3.10 x64 and an NVIDIA CUDA-capable GPU for the optional PyTorch path;
- internet access during the one-time PyTorch backend setup;
- enough free disk space for the copied lossless extraction and generated 4x
  PNG masters.

The installer does not include a GPU driver. Both backends perform inference
locally and do not need an internet connection after their initial setup and
model import.

## Build The Installer

From the project root:

```powershell
.\build_texture_upscale_installer.ps1 -BootstrapInnoSetup
```

The bootstrap switch installs Inno Setup 6 for the current Windows user through
`winget` when it is not already present. PyInstaller is pinned in
`requirements-texture-upscale-build.txt` and is installed into the existing
repo-local texture tools environment.

The completed installer is written to:

```text
installer\output\OpenXG2-Texture-Upscale-Studio-Setup.exe
```

## Move A Job To The Server

The easiest path is to build one portable transfer folder from the game PC:

```powershell
cd C:\path\to\OpenXG2-PC
.\export_texture_upscale_server_bundle.ps1
```

By default the exporter uses the newest browser worklist, the latest complete
texture extraction, the Studio installer, and the PyTorch models selected by
enabled profiles. It writes the bundle under `D:\openXG2` when that drive is
available. Use `-IncludeAllModels` to include every imported local model, or
pass another destination as the first argument. Copy the resulting single
`OpenXG2-Upscale-Server-*` folder to the processing server. The retail game is
not included and does not need to be installed there.

1. Install Texture Upscale Studio on the server.
2. Copy the complete swept `full_texture_extract_...` directory to the server. Keep
   `texture-index.json`, `unique`, and the other extraction folders together.
3. Copy the browser-exported worklist JSON.
4. Open the Studio and import the worklist.
5. When asked, select the copied extraction directory containing
   `texture-index.json`.
6. Confirm the GPU, model, output, and profile settings.
7. Select **Run Unattended**.

For a `.pth`, `.pt`, `.ckpt`, or `.safetensors` model, first select **Install /
Repair GPU Backend**, wait for its setup window to report success, restart the
Studio, and select **Import PyTorch Model**. The imported checkpoint is stored
under `%LOCALAPPDATA%\OpenXG2\texture_upscale_studio\models` and does not need
to be inside the copied source extraction.

The Studio writes `unattended-plan.json`, launches an independent worker, and
can then be closed. Disconnecting a Remote Desktop session does not stop the
worker. Signing out of Windows or restarting the machine does stop it.

Every completed texture is recorded atomically in `upscale-run.json`. After a
restart, use the Start Menu shortcut **Resume Last Unattended Run**. The worker
verifies existing output checksums, skips completed textures, and retries only
unfinished or failed entries.

When processing is complete, open the Studio's **Review** tab. It compares the
source and upscaled image with zoom and pan controls, and stores approval,
rejection, and notes in each run manifest. **Build Approved Pack** combines all
approved results across the server's run folders; pending and rejected results
are never copied into that final pack.

Progress and errors are available in the run directory:

```text
upscale-worker.log
upscale-run.json
masters\
```
