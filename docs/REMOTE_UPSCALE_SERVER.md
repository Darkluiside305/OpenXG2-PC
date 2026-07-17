# OpenXG2 Remote Upscale Server

This is a separate LAN control program for Texture Upscale Studio's processing
engine. It does not replace or modify the existing Studio. The server owns the
GPU, models, source extraction, worklist, previews, and resumable run folders;
another PC controls it through the included browser dashboard.

## Install On The Processing Server

1. Copy an `OpenXG2-Upscale-Server-*` remote bundle to the server.
2. Run `OpenXG2-Remote-Upscale-Server-Setup.exe` inside that bundle.
3. Run `Start Remote Upscale Server.cmd` from the same bundle.
4. Allow the program on **Private networks** if Windows Firewall asks.
5. The console prints a LAN dashboard URL containing a private access token.
6. Open that URL on the game PC.

The server requires no retail game installation. Do not expose port 8765 to
the public internet or configure router port forwarding. The token protects API
calls, but the service is intended for a trusted home LAN or VPN.

## Dashboard

The dashboard can:

- display the active server, worker PID, queue counts, progress, and errors;
- search, filter, include, or exclude individual texture jobs;
- configure NCNN and PyTorch models per texture profile;
- upload a new browser worklist or local PyTorch checkpoint over the LAN;
- generate source/result previews on the server GPU;
- start, stop, and resume checkpointed unattended runs;
- display the combined server and worker log;
- change server-side extraction, worklist, model, and output paths.

Closing the browser does not stop a run. The remote server launches the
existing `Texture Upscale Worker.exe` as a separate process, and the worker
checkpoints `upscale-run.json` after every texture.

## PyTorch Models

NCNN support is included in the remote installer. For `.pth`, `.pt`, `.ckpt`,
or `.safetensors` models, use the Start Menu shortcut **OpenXG2 Remote - Install
GPU Backend** once. The remote server shares the same external PyTorch runtime
location as Texture Upscale Studio, avoiding a second CUDA installation.

## Connection Information

The current LAN URL and token are stored on the server at:

```text
%LOCALAPPDATA%\OpenXG2\remote_upscale_server\connection-info.txt
```

The browser remembers the token locally after the first successful connection.
Remote server settings live separately under
`%LOCALAPPDATA%\OpenXG2\remote_upscale_server`.

A remote bundle also carries a snapshot of the current PC's profile settings in
`remote-settings.json`. The remote server imports that snapshot once when the
bundle is first connected, then keeps later remote edits in its own settings.

## Build

```powershell
cd C:\path\to\OpenXG2-PC
.\build_texture_upscale_remote_installer.ps1
.\export_remote_upscale_server_bundle.ps1
```

Use `-IncludeAllModels` on the export command to send the complete imported
model library instead of only models selected by enabled profiles.
