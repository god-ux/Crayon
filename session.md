# Freefall on Windows: session notes (index)

Written 2026-12-17 so the work survives a lost chat or a full context window.
Everything here was done in one long Claude Code session in `C:\Users\admin\Desktop\FreeFall`.
Detail lives in the `session\` folder; this file is the map and the quick restart guide.

## What this project is

**Freefall** (`walidboulanouar/freefall`, v0.2.0) is an open-source agent that watches your screen and controls
your computer by voice or text (screen capture, a model that writes command lines, an OS-level input backend,
a safety gate). It was built for macOS first. This session made it usable on **Windows 11** and built a
**Skydive-style** experience on top (Skydive = OpenAI's ChatGPT computer-control mode for Mac, launched 14 Dec 2026).

## Where things stand (end of session)

| Area | State |
|---|---|
| Freefall CLI on Windows (voice + text, live and dry-run) | Works, with Claude (`anthropic:claude-haiku-5-5`) |
| Floating window (`freefall_float.py`) | Works: dark Win11 look, continuous listening, mic level bar, auto-approve, overlay ring, global shortcut, cursor-speed setting |
| Installer `dist\FreefallSetup.exe` | Built 2026-12-17 19:42, per-user install, installs and launches the floating window. User installed an earlier build and it ran |
| Direct `open "App"` on Windows | Done (Start menu, Store apps, folders, links; shells refused) |
| Git | Branch `fix/windows-confirm-prompt` on fork `god-ux/freefall`. **Pushed up to `54e42ad`. Two commits are local only:** `b3085e3` (overlay/shortcut/speed) and `f3d81bf` (direct open, prompt caching) |
| Local model (Ollama + qwen2.5vl:3b) | Abandoned: runs on CPU only, too slow, vision part does not fit in GPU memory. Model is still downloaded (3.2 GB) |
| Antigravity MCP | Config written, server handshake works, not tried inside Antigravity itself |

## Index of detail files

1. [session/01-setup-and-environment.md](session/01-setup-and-environment.md): install, PATH fix, venv, speech model, `.env`, doctor results, Ollama and Antigravity detours
2. [session/02-bugs-and-root-causes.md](session/02-bugs-and-root-causes.md): every problem hit, the real cause, and the fix (including diagnoses I got wrong first)
3. [session/03-floating-window.md](session/03-floating-window.md): how `freefall_float.py` works
4. [session/04-installer-and-build.md](session/04-installer-and-build.md): PyInstaller + IExpress installer, install locations, build commands
5. [session/05-engine-changes.md](session/05-engine-changes.md): every change under `src/freefall` and every test added
6. [session/06-skydive-research-and-roadmap.md](session/06-skydive-research-and-roadmap.md): what Skydive is, gap analysis, Phase 1 and 2, ideas for Phase 3
7. [session/07-git-decisions-and-cheatsheet.md](session/07-git-decisions-and-cheatsheet.md): branches, commits, remotes, user decisions, commands, file locations

## Restart guide (if you come back cold)

1. Repo: `C:\Users\admin\Desktop\FreeFall`, branch `fix/windows-confirm-prompt`. `git log --oneline origin/main..HEAD` lists our 6 commits.
2. Python env: `.venv\` (Python 3.13). Run things with `.\.venv\Scripts\python.exe`.
3. Keys: `ANTHROPIC_API_KEY` lives in `.env` in the repo (git-ignored) and, for the installed app, in `%USERPROFILE%\.freefall\.env`. Never commit either. Nothing in these notes contains a key.
4. Daily use: double-click `Start-FreefallFloat.cmd` (from source) or the **Freefall Float** shortcut (installed).
5. Rebuild installer: `powershell -ExecutionPolicy Bypass -File packaging\build.ps1`.
6. Tests: `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider` (about 6 minutes). Expected: **4 known failures** (see file 05).
7. Push the two local commits to the fork: `git push fork fix/windows-confirm-prompt`.

## Open items / ideas not done

- Push `b3085e3` and `f3d81bf` to the fork (user had not asked yet).
- Phase 3 ideas in file 06 (multi-monitor overlay, annotations/answer cards, live streaming capture, faster capture, tray icon, signed installer).
- Overlay only covers the primary monitor.
- The installer is unsigned (Windows SmartScreen warns).
- The speech model is not inside the installer.
- Stale queued tasks sit in `%USERPROFILE%\.freefall\tasks.sqlite` (ids like #3, #8 appear in model context). Not harmful, not cleaned.
- `agency-agents/` (user's added agent library) is an untracked folder in the repo; never committed.
- Optional: caveman plugin status line was offered, the user declined ("leave caveman").
