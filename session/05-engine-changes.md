# 05. Engine changes under `src/freefall` and tests

Total vs `origin/main`: 23 files, +1778 / -14 (six commits, see file 07).

## `act/focus.py`: Windows front-app reader (new class `WindowsFrontApp`)

The refocus machinery (remember which app was targeted, bring it back before typing) was macOS-only.
- Window handle plays the role of "pid". `click_answers = True`. `keeps_focus` true when `FREEFALL_CONFIRM_PANEL` is set.
- `front_pid()` returns None when foreground is our panel. `activate()` checks `IsWindow`, `IsWindowVisible`, DWM cloaked,
  restores if minimised, `SetForegroundWindow` with an `AttachThreadInput` fallback. `bundle_id` = lowercase exe name via
  `QueryFullProcessImageNameW`. `open_app` returns False.
- `make_front_app()` returns `MacFrontApp` on darwin, `WindowsFrontApp` on win32.

## `brain/loop.py`

- `ANSWER_MOUSE = {"user mouse_down", "user mouse_move", "user scroll"}`: with a front app that has `click_answers`, mouse
  input while a prompt is open is an answer, not a takeover.
- `_keeps_focus()`; `_ask_terminal` records target; `_refocus` / `_retarget` skip when our panel keeps focus.
- `ADOPT_NEVER` extended with Windows security UI (consent.exe, credentialuibroker.exe, logonui.exe, smartscreen.exe, securityhealthhost.exe).
- `BrainConfig.opens: bool` (runner can start apps by name) passed to `system_prompt(opens=...)`.

## `act/executor.py`

- Cursor glide: `CURSOR_SPEEDS = {slow 700, normal 2000, fast 6000, instant 0}` px/s, `GLIDE_STEP_S = 0.008`, `MAX_GLIDE_S = 1.5`.
  `_glide()` starts at the real cursor (`cursor_now()`), stops on kill switch or when `user_event_count()` changes
  (error "pointer interrupted by user input"). `on_pointer(kind,x,y)` callback runs before each posted event.
- `Executor.opener`: callable used for `open` in live mode. If None, `open` still errors "open needs the Freefall app client".
  Exceptions from the opener become `res.error`.

## `act/winopen.py` (new): `open "Name"` on Windows

- `resolve(text)` order: link (`link_error` check, http/https/mailto only) -> refuse shells by name -> known folders
  (Downloads, Documents, Desktop, Pictures, Music, Videos) -> built-ins (notepad, calculator, paint, explorer,
  snipping tool, task manager, settings) -> Start menu `.lnk` match -> Store apps via `Get-StartApps` (cached off-loop with `asyncio.to_thread`).
- Matching rank: exact, then all request words present, then startswith/contains; shorter name wins. Aliases: `vs code`, `vscode`, `code`.
- **Safety:** `REFUSED` name regex (cmd, powershell, terminal, wsl, distros, regedit, mmc, services, event viewer, defender, ...) and
  `REFUSED_PROGRAMS` checked against the **shortcut target** (`.lnk` LinkInfo parsed by `shortcut_target`) and Store AppID exe segment,
  so localized names cannot open a shell. AppIDs must match `Family!App` or `{GUID}\name.exe`. Per-menu cap 5000 entries.
- Start by `os.startfile`. Verified on this PC: Chrome, Edge, VS Code, Claude, ChatGPT, WhatsApp, Calculator (Store) resolve; cmd/ubuntu/event viewer refused.

## `act/` + `cli.py`

- After the Executor is built: `speed` from `FREEFALL_CURSOR_SPEED`, `cursor_now = cursor_position`; if `FREEFALL_OVERLAY` set,
  `on_pointer` prints the OVERLAY line; on Windows live runs `executor.opener = open_target` and `BrainConfig(opens=True)`.

## `brain/prompt.py`

`system_prompt(..., opens=False)`: on Windows with `opens`, replaces the "press win to open Start" line with open-by-name
instructions, adds `open "Name"` to the command list, and tells the model not to add `wait` lines (settle detection waits already).

## `providers/anthropic.py`

System prompt sent as a block list with `cache_control: ephemeral` on the official API (`https://api.anthropic.com`);
plain string for any other base URL (gateways). `build_payload(..., official=True)`.

## Tests added or changed

- `tests/test_windows_refocus.py` (128 lines), `tests/test_cursor_glide.py` (67), `tests/test_windows_open.py` (about 130),
  `tests/test_cli_refocus.py` (updated), `tests/test_providers.py` (cache_control expectation).

## Test status

Full run after Phase 2 (about 6 min): **3684 passed, 83 skipped, 5 failed**. The new fifth failure
(`test_providers::test_anthropic_stream`) was the cache_control expectation; fixed afterwards and verified passing.
The remaining **4 failures exist on a clean checkout on Windows** (not caused by our changes):
`test_acting_lock::test_another_process_holds_it_until_it_dies`,
`test_issue544_local_voice::test_push_to_talk_without_local_whisper_names_the_missing_server`,
`test_ptt_overlay_fits::test_no_local_whisper_server_fits_and_logs_the_detail`,
`test_voice_local::test_no_server_message_names_only_the_loopback_host_and_port`.
Run with `.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider`.
