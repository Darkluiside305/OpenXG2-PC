# OpenXG2 Launcher Setup

The normal end-user installer is now a native Windows Setup executable:

```text
installer\output\OpenXG2-Launcher-Setup.exe
```

It detects the default Steam installation, verifies the retail game, installs
the launcher and modernization DLLs, creates Windows shortcuts, and registers
an uninstaller. Setup also asks for an initial display resolution; the choice
can be changed later from the launcher's **Resolution** list. It does not run
PowerShell on the user's machine.

The installer does not include the original game executable or assets. The
user must install Extreme-G 2 first. Existing graphics DLLs are backed up under
`%LOCALAPPDATA%\OpenXG2\LauncherInstallerBackup` and restored by uninstall.
Launcher settings, approved HD packs, and texture work are intentionally kept.
Resolution is stored in `%LOCALAPPDATA%\OpenXG2\launcher.ini`, so a clean Steam
reinstall does not silently reset OpenXG2 to the retail default.

Build it with:

```powershell
cd C:\path\to\OpenXG2-PC
.\build_openxg2_installer.ps1
```

`install_openxg2_full.ps1` remains a developer automation path but is no longer
needed for normal installation.

## Developer Script

`install_openxg2_full.ps1` installs the complete local PC modernization layer:

- OpenXG2 Launcher
- 32-bit OpenXG2 window shim
- DxWrapper DirectDraw-to-D3D9 compatibility files
- widescreen and 60 FPS support
- optional HD texture hook and pipeline tracing
- backups and a desktop shortcut

The original `xg2pc.exe`, `Play Extreme G-2.exe`, and game assets are not
embedded in this project. They remain the user's Steam files. To deploy to a
different folder, provide the user's own Steam installation as the source:

```powershell
cd C:\path\to\OpenXG2-PC
.\install_openxg2_full.ps1 `
  -SourceGameDir "C:\Program Files (x86)\Steam\steamapps\common\Extreme-G 2" `
  -GameDir "D:\Games\Extreme-G 2" `
  -Resolution 1920x1080 `
  -Launch
```

For the normal Steam installation:

```powershell
.\install_openxg2_full.ps1 -Resolution 1920x1080 -Launch
```

Add `-TexturePack` to enable the runtime texture replacement hook or
`-TracePipeline` for timing diagnostics. Restore the original graphics files
with `restore_pc_dxwrapper_steam.ps1` using the same `-SteamDir`.
