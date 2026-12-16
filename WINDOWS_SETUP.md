# Freefall Windows Setup & Usage Guide

This document summarizes everything set up and verified in `c:\Users\admin\Desktop\FreeFall` on Windows.

## 1. What Was Installed & Built

1. **Cloned Repository**: `https://github.com/walidboulanouar/freefall.git` (`v0.2.0`) into `c:\Users\admin\Desktop\FreeFall`.
2. **Python Virtual Environment (`.venv`)**:
   - Python `3.13.17` virtual environment at `.venv\`.
   - Installed `freefall` in editable mode with `dev`, `voice` (`sounddevice==0.5.6`), and `local-stt` (`onnx-asr==0.13.0`, `onnxruntime==1.23.2`, etc.):
     ```powershell
     .\.venv\Scripts\python.exe -m pip install -e ".[dev,voice,local-stt]"
     ```
3. **Offline Speech Model (`parakeet:v3`)**:
   - Downloaded and verified (~670 MB) for on-device speech-to-text (no OpenAI key required):
     ```powershell
     .\.venv\Scripts\freefall.exe speech-model install parakeet:v3
     ```
4. **Windows Rust Client (`freefall-windows.exe`)**:
   - Built in release mode with Rust `1.98.1` (`x86_64-pc-windows-msvc`):
     ```powershell
     cargo build --locked --manifest-path clients/Cargo.toml -p freefall-windows --release
     ```
   - Binary location: `clients\target\release\freefall-windows.exe`.
5. **Environment File (`.env`)**:
   - Created `.env` from `.env.example` (git-ignored).
   - Configured with `OPENROUTER_API_KEY`, `ANTHROPIC_API_KEY`, and `FREEFALL_PROVIDER=openrouter:nvidia/nemotron-3.5-super-vl:free`.

## 2. Verification Summary

- **`freefall doctor --stt parakeet:v3`**: Passed (`All good`) — Screen capture `ok`, Microphone `ok`, Input injection `limited` (elevated targets require administrator), `parakeet:v3` ready on-device.
- **Provider Pings**:
  - `anthropic:claude-haiku-5-5`: `ok` (748 ms)
  - `openrouter:nvidia/nemotron-3.5-super-vl:free`: `ok` (472 ms)
  - `openrouter:openrouter/free` & `openrouter:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`: `ok`
  - `openrouter:google/gemma-4-31b-it:free` & `openrouter:google/gemma-4-26b-a4b-it:free`: returned upstream `HTTP 429` (rate-limited).
- **End-to-End Dry-Run & Voice Runs**:
  - `freefall.exe run --dry-run --provider anthropic:claude-haiku-5-5 --text "show me what is on my screen"`: Passed.
  - `freefall.exe run --voice --live --provider anthropic:claude-haiku-5-5 --stt parakeet:v3`: Transcribed voice via `parakeet:v3` and responded via `anthropic:claude-haiku-5-5`.
  - `freefall-windows.exe --text "show me what is on my screen"` against `freefall.exe serve`: Passed.
- **Test Suites**:
  - Rust workspace (`cargo test --locked --manifest-path clients/Cargo.toml`): Passed (`freefall-client-core`, `freefall-windows`, `freefall-gate`, `freefall-lines`, `freefall-protocol`, `freefall-pycompat`, `freefall-linux`, `brain_e2e`, `brain_platform`, `e2e_windows`, `session_fake`).
  - Python (`pytest -p no:cacheprovider`): `3655 passed, 83 skipped, 9 failed` (5 `test_install_script.py` failures due to no POSIX `sh`, 3 local-whisper tests expecting `ConnectError` where Windows raised `ConnectTimeout`, and 1 `test_acting_lock.py` lock-release test).

## 3. How to Run Freefall on Windows

### Step 1: Load `.env` into PowerShell
Freefall does not auto-load `.env`, so run this once per PowerShell window:

```powershell
Get-Content .env | Where-Object { $_ -match '^\s*[^#]\S+=\S+' } | ForEach-Object {
  $k, $v = $_ -split '=', 2
  [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), 'Process')
}
```

### Step 2: Run Voice Commands (Continuous Loop)
`freefall run --voice` exits after completing one spoken task. To keep listening continuously for voice commands and acting on them:

```powershell
while ($true) {
  .\.venv\Scripts\freefall.exe run --voice --live --yes-live --provider anthropic:claude-haiku-5-5 --stt parakeet:v3
}
```

- **Dry-run (safe preview, no clicks/typing):** omit `--live --yes-live`.
- **Use free OpenRouter model instead of Claude:** omit `--provider anthropic:claude-haiku-5-5` (uses `FREEFALL_PROVIDER` from `.env`).
- **Stop at any time:** Press **Esc twice** within 1 second to stop the current action; press **Ctrl+C** in PowerShell to exit the loop.

### Alternative: Brain Server + Windows Client (Text Mode)

```powershell
# Terminal 1: Start the brain server (after loading .env)
.\.venv\Scripts\freefall.exe serve

# Terminal 2: Run the Windows client
.\clients\target\release\freefall-windows.exe --text "show me what is on my screen"

# Background UI Automation mode bound to a running app (e.g. Notepad)
.\clients\target\release\freefall-windows.exe --mode background --private notepad --text "type hello"
```

### Useful Diagnostics
- `.\.venv\Scripts\freefall.exe doctor --stt parakeet:v3` — check permissions, keys, brain status, and voice readiness.
- `.\.venv\Scripts\freefall.exe replay runs/` — inspect timing and logs from recent runs.

## 4. Launchers

Each one reads `.env` itself, so Step 1 is not needed.

| File | What it does |
|---|---|
| `Start-FreefallFloat.cmd` | Small always-on-top window: listens continuously or takes typed tasks, auto-approves safety prompts until 4 actions fail, Stop. Live mode. |
| `Start-Freefall.cmd` | Voice loop in a console. Live mode. |
| `Start-FreefallApp.cmd` | The installed app in `C:\Program Files\Freefall`. Dry-run only. |

## 5. Installer

Build `dist\FreefallSetup.exe` (needs `pip install pyinstaller` in `.venv`):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

The installed app reads `%USERPROFILE%\.freefall\.env`. The speech model is not bundled: install it with `freefall speech-model install parakeet:v3`.
