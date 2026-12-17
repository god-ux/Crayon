# 02. Bugs and root causes (chronological)

Format: symptom, real cause, fix. "Wrong first" marks diagnoses I stated that later proved incomplete.

## 1. `claude` not recognized after install
Old PowerShell window had the old PATH. New window works. (File 01.)

## 2. "no Anthropic API key" on the voice loop
**Cause:** a fresh PowerShell window does not have `.env` loaded; Freefall never loads it.
**Fix:** launchers that read `.env` themselves (`Start-Freefall.cmd`, `scripts\freefall_env.py`, the window).

## 3. Voice run does nothing: stuck at `[confirm] press return ... Run it? [y/N]`
First run (user's log): Win key and typing worked, then the Enter key asked for confirmation and the action was
`SKIPPED ... stopped before it was sent`. A later prompt was never answered and timed out.

- **Why it asks:** on Windows the CLI has no accessibility data, so for Space/Return the gate says
  "the focused element is unknown" and always confirms (it cannot tell a search box from a Send button).
- **Wrong first:** I said typing `y` counted as a takeover. The code already ignores keys pressed while the prompt is open.
- **Real cause 1:** clicking the terminal to answer is a `mouse_down` takeover, which cancels the line.
- **Real cause 2 (found later in the installed app's run log):** *moving the mouse* to the Approve button produced
  thousands of `user mouse_move` interrupts, which also cancel the line.
- **Real cause 3:** the Start menu closes when focus moves away, so even an approved Enter cannot be restored there.
- `--yes-live` only skips the start-up "type live" question, **not** per-action prompts. `--no-confirm` disables them.

**Fixes (see file 05):** `ANSWER_MOUSE` includes `mouse_down`, `mouse_move`, `scroll` while a prompt is open (only
when the front-app reader says clicks answer); a `WindowsFrontApp` that remembers the target window and brings it
back before typing; a window that never takes focus (`keeps_focus`) so approving does not close the Start menu;
and finally **auto-approve** (user decision, see file 07) so the prompt rarely appears.

## 4. Local model failed (Ollama)
See file 01: CPU only, 28 to 48 s per step; Vulkan memory failure. Abandoned.

## 5. Windows UI: Tk buttons take focus even with WS_EX_NOACTIVATE
Test showed clicking a Tk button activated the window anyway (three variants tried: style on frame and children,
overrideredirect, both). **Fix:** subclass every widget's HWND with `comctl32!SetWindowSubclass` and return
`MA_NOACTIVATE` for `WM_MOUSEACTIVATE` while a task runs. Verified: clicking Approve left the other window in front.
(My first focus test was meaningless because the window was already in front; redone with another window in front.)

## 6. Installed floating app: "not taking any commands"
- Check found no running process and no task logs: the app was closed, and the key file had just been edited.
- Mic measured almost silent (peak about 100, RMS 3) for 6 s with nobody speaking, so the next step was a visible
  **mic level bar + device name + "No sound from ... Is it muted?" + "Didn't catch that"** (added).
- The local "addressed to the agent" filter was tested: casual and imperative phrases all pass (p=0.85, threshold 0.7).

## 7. Voice listener froze (the real reason voice never worked in the window)
**Cause (confirmed by experiment):** the listener process had a thread blocked on `sys.stdin.buffer.read()` (to exit when
the window closes). On Windows a thread blocked on a pipe read stops numpy/onnxruntime DLLs loading in another thread,
so the speech model never loaded and no utterance was ever transcribed. Reproduced: 30 s timeout with the watcher,
"model loaded" without it.
**Fix:** the listener now waits on the parent process handle (`WaitForSingleObject`, parent pid passed in
`FREEFALL_PARENT`) instead of stdin, and pre-loads the model before printing `READY`.
Verified with a spoken wav fed through the real listener: it printed `HEARD  Open notepad`.

## 8. User's "open notepad" run in the installed app (log read)
Task started, but Enter was skipped (mouse move to Approve = takeover) and a later run ended "press denied".
Fix = items 3 and auto-approve.

## 9. Build: `could not zip the app`
Twice, `tar.exe` failed right after PyInstaller finished (antivirus scanning fresh files); it worked a minute later.
**Fix:** `packaging\build.ps1` retries the zip up to 5 times with 10 s pauses.

## 10. Global shortcut already taken
`Ctrl+Alt+Space` is registered by another app on this PC (error 1409). The window tries `Ctrl+Alt+Space`,
`Ctrl+Alt+F`, `Alt+Shift+F` in order and tells you which it got (on this PC: `Ctrl+Alt+F`).

## 11. Code-review catches (agent reviews)
- Phase 1 review: one false 🔴 (`cursor_position` "undefined": it is imported earlier in the same function and the
  CLI ran). Real fixes applied: glide did not stop on user takeover; glide started from stale pointer instead of
  the real cursor; overlay window could take focus when first mapped (now created withdrawn, styled, then shown);
  `GetParent` missing `argtypes` (64-bit handle truncation); shortcut note text wrong.
- Phase 2 review (3 🔴): `REFUSED` was English-only and only checked the shortcut name, so a localized or
  foreign-named entry pointing at `cmd.exe`/WSL could open; Store AppID was not checked; "Chrome" could match
  "Chrome Remote Desktop" before "Google Chrome". Also: unchecked `SCHEME` text in `resolve`, global shortcut
  count cap bug, non-dict item crash, gateways rejecting list-form `system`. **All fixed** with tests.

## 12. Tooling hiccups worth knowing
- PowerShell mangles `\"` quotes inside `git commit -m "..."`: use `git commit -F file` (write the file without a BOM,
  e.g. `[IO.File]::WriteAllText` with `UTF8Encoding $false`).
- A mid-session `Bash` call once failed with `EPERM ... bash.exe` (transient); PowerShell worked.
- Running the whole test suite takes about 6 minutes; the user interrupted one run, so later runs were backgrounded.
