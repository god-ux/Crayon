# 01. Setup and environment

## Machine

- Windows 11 Pro (10.0.26300), PowerShell primary, Git Bash also available.
- GPU: AMD Radeon RX 9060 XT (16 GB), 32 GB RAM, 1920x1080 display at 100% scale.
- Default microphone: **Headset (JLab GO Work 2)**. Its input is very quiet when idle (peak about 100 of 32767),
  so a mic level meter was added to the window.
- GitHub account on this PC: `god-ux` (id 66837703). No write access to the upstream repo.

## Claude Code CLI install (start of session)

- The user ran `irm https://claude.ai/install.ps1 | iex`. It installed `C:\Users\admin\.local\bin\claude.exe` (v2.1.348).
- The `claude` command was "not recognized" only because the already-open PowerShell window had the old PATH.
  The user PATH had been updated correctly (`C:\Users\admin\.local\bin` is the last entry, no duplicates
  with the machine PATH). Fix: open a new terminal, or `$env:Path += ";$env:USERPROFILE\.local\bin"` for the current one.
- The caveman plugin (terse replies) was active all session. A status-line badge was offered; the user said to leave it.

## The project folder (already prepared before this chat's coding work)

`C:\Users\admin\Desktop\FreeFall` is a clone of `https://github.com/walidboulanouar/freefall.git` at v0.2.0 with:

- `.venv\` Python 3.13.17, `freefall` installed editable with extras `dev`, `voice` (sounddevice), `local-stt`
  (onnx-asr, onnxruntime).
- `.env` (git-ignored) with `ANTHROPIC_API_KEY` and `OPENROUTER_API_KEY`, default `FREEFALL_PROVIDER` an OpenRouter free model.
  **Freefall does not auto-load `.env`.** This caused the first "no Anthropic API key" failures (see file 02).
- Offline speech model `parakeet:v3` (about 670 MB) in `%USERPROFILE%\.freefall\models\parakeet-tdt-0.6b-v3-int8`.
- Rust Windows client `clients\target\release\freefall-windows.exe` (built with `cargo build --locked ... --release`).
- `WINDOWS_SETUP.md` (written by an earlier session): what was installed, verification, how to run. We extended it
  with sections 4 (launchers) and 5 (installer).
- Earlier-session verification: `freefall doctor --stt parakeet:v3` all good (screen capture ok, microphone ok,
  input injection "limited": elevated windows need an admin terminal). Provider pings for Anthropic and OpenRouter ok.

## Installed Freefall MSI (separate from our work)

`C:\Program Files\Freefall` holds the upstream installer's output: `freefall-brain.cmd` (starts the brain on
`ws://127.0.0.1:8765`) and `bin\freefall-windows.exe` (text client). **There is no Start menu launcher in this build.**
Its brain defaults to an OpenRouter Gemini model, so it printed "needs OPENROUTER_API_KEY". The client is **dry-run
only** (it refuses `--mode drive`) so it never types or clicks. We made `Start-FreefallApp.cmd` / `.ps1` to start it
with Claude and the `.env` keys; the user then confirmed it could "open notepad" only via other tools, and the
brain window is just a log window (you cannot type in it; the `Task:` prompt is in the launcher window).

## Local-model detour (Ollama), for the record

Goal: copy a YouTuber's setup (Antigravity MCP + `qwen2.5vl:3b` via Ollama).

- Ollama 0.23.2 was installed but had no models. `ollama pull qwen2.5vl:3b` downloaded 3.2 GB.
- Test dry run with that model: 28 to 48 seconds per step and it got stuck repeating "press win" (CPU only).
- Ollama saw no GPU by default. Setting `OLLAMA_VULKAN=1` (temporary) made it see the RX 9060 XT, but the vision part
  tried to allocate a 6.9 GB single Vulkan buffer and failed ("ErrorOutOfDeviceMemory"), falling back to CPU. A newer
  Ollama (0.40.22) was offered; the user did not ask for it, so it was never installed.
- Decision (user): **stick with Claude.** The local model is unused. To reclaim 3.2 GB: `ollama rm qwen2.5vl:3b`.
- I stopped the Ollama processes my test started; nothing persistent was set.

## Antigravity MCP config

File: `C:\Users\admin\.gemini\config\mcp_config.json` (it existed but was empty).
Current content (no secrets in it):

```json
{
  "mcpServers": {
    "freefall": {
      "command": "C:\\Users\\admin\\Desktop\\FreeFall\\.venv\\Scripts\\python.exe",
      "args": ["C:\\Users\\admin\\Desktop\\FreeFall\\scripts\\freefall_env.py"],
      "env": {
        "FREEFALL_PROVIDER": "anthropic:claude-haiku-5-5",
        "FREEFALL_RUNS_DIR": "C:\\Users\\admin\\Desktop\\FreeFall\\runs"
      }
    }
  }
}
```

`scripts\freefall_env.py` loads the repo `.env` itself, then runs `freefall` (default argument `mcp`), so no key is
copied into Antigravity's config. A handshake test returned the 9 `freefall_*` tools, and a dry-run task over MCP
worked. Per the README, MCP without the Mac app only previews (dry-run) and never clicks. Not tested inside Antigravity.

## Keys and privacy notes

- Screenshots go to Anthropic when using the Claude provider. Microphone audio is transcribed on the PC (parakeet).
- No API key value appears in this repo's tracked files or in these notes.
- The user's GitHub no-reply address (`66837703+god-ux@users.noreply.github.com`) is used for commits. A local-only
  branch `backup/before-email-rewrite` still has the old commits with a personal email: do not push it.

## `%USERPROFILE%\.freefall` (runtime data folder)

`.env` (key for the installed app), `float.json` (cursor speed), `models\`, `runs\` (per-task JSONL logs),
`tasks.sqlite`, `acting.lock`, `control-*.json`, `catalog\`.
