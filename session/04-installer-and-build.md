# 04. Installer and build

## Files (`packaging\`)

- `freefall_float.spec`: PyInstaller spec; one folder `dist\Freefall\` with two executables:
  `Freefall.exe` (windowed, the UI) and `FreefallWorker.exe` (console, used for `--cli` and `--listen`).
  Hidden-import warning `tzdata not found` is harmless.
- `install.ps1`: run by the installer on the user's PC.
- `build.ps1`: builds everything. Steps: PyInstaller (6.22.3, installed from PyPI into the venv; user approved with
  "full windows build"), zip the folder (retry 5x, 10 s apart because antivirus briefly locks fresh files), then
  IExpress self-extractor -> `dist\FreefallSetup.exe` (about 88 MB).
- `freefall.ico`: app icon.

## Build command

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1
```

Takes a few minutes. Output: `dist\FreefallSetup.exe` (latest build 2026-12-17 19:42, 92,495,872 bytes, includes
overlay, shortcut, cursor speed, direct open, prompt caching). `dist\` is git-ignored.

## What the installer does (per user, no admin)

- Installs to `%LOCALAPPDATA%\Programs\FreefallFloat`.
- Creates Start menu and Desktop shortcuts ("Freefall Float"), an uninstaller, and an HKCU Uninstall registry entry.
- Launches the app after install.
- On first run asks for the Anthropic key and saves it to `%USERPROFILE%\.freefall\.env`.
  I never copied the key for the user; I gave a copy command to run themselves.

## Not in the installer

- The speech model (`parakeet:v3`, about 670 MB) is read from `%USERPROFILE%\.freefall\models` (already present on this PC;
  the app would download it otherwise on first listen).
- No code signing, so SmartScreen shows "unknown publisher". Fix later with a certificate.

## Verification done on builds

- Worker `--cli run --dry-run` ran; `--listen` printed READY and LEVEL; spoken-wav test produced `HEARD Open notepad`;
  closing the window killed the listener.
- **I never ran the installer itself** (folders created in `%LOCALAPPDATA%` by this app are private to the app,
  so the user runs it). The user installed an earlier build and reported "working quite better".

## Other launchers (source, no install)

- `Start-FreefallFloat.cmd`: `pythonw freefall_float.py` (the window).
- `Start-Freefall.cmd`: terminal voice loop with Claude + `.env`.
- `Start-FreefallApp.cmd/.ps1`: the upstream installed MSI app (`C:\Program Files\Freefall`), dry-run only.
- `scripts\freefall_env.py`: loads `.env` then runs `freefall` (MCP server for Antigravity).

## To update the installed app

Run the newest `dist\FreefallSetup.exe` again (it overwrites the per-user install). Close Freefall first.
