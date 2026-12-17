# 03. The floating window (`freefall_float.py`)

One file, about 760 lines, repo root. Tk (tkinter) + ctypes. Runs from source (`Start-FreefallFloat.cmd`, uses `pythonw`)
or frozen inside the installer (`Freefall.exe`).

## What the user sees

- Small always-on-top dark window, Windows 11 style: DWM dark title bar and rounded corners, `Pill` rounded canvas buttons.
- **Mic level bar** with device name; "No sound from ... Is it muted?" after 8 s of silence; "Didn't catch that" when speech was heard but not understood.
- **Continuous listening** (no push-to-talk). A local classifier decides whether speech is addressed to the agent
  (threshold 0.7). Spoken stop words ("stop", "cancel", ...) stop a running task.
- A text box for typing tasks; output log area; Stop button.
- **Cursor speed** button cycling `slow` / `normal` / `fast` / `instant`, saved in `%USERPROFILE%\.freefall\float.json`
  and passed to the worker as `FREEFALL_CURSOR_SPEED`.
- **Screen overlay** (Skydive-style): a click-through, full-screen ring while Freefall works, plus a ripple where it
  clicks, driven by `OVERLAY\t<kind>\t<x>\t<y>` lines the CLI prints. Lingers 1.6 s after the last event.
- **Global shortcut**: `Ctrl+Alt+Space`, falling back to `Ctrl+Alt+F`, then `Alt+Shift+F` (first free one wins; on this PC `Ctrl+Alt+F`).
  While a task runs it stops the task; otherwise it raises the window and focuses the entry.
- **Stop** = two Esc key presses injected (same as Skydive's "Esc twice").

## Process layout

```
Freefall.exe (window, Tk)            FreefallWorker.exe (console, hidden)
  |-- spawns --listen   ----------->   listener: mic -> parakeet -> prints READY / LEVEL / HEARD / MISS
  |-- spawns --cli run --live ----->   freefall.cli run --live --yes-live --provider anthropic:claude-haiku-5-5 --text "..."
```

Source mode uses `python.exe -u freefall_float.py --listen` / `--cli` instead of the worker exe.
The window reads the child's stdout line by line (`Output` parser).

Listener protocol (stdout of `--listen`): `READY\t<mic name>`, `LEVEL\t0-100`, `HEARD\t<text>`, `MISS`.
The listener exits when the parent dies (waits on the parent process handle from `FREEFALL_PARENT`; not stdin, see file 02 bug 7).

## Approval behaviour

The CLI prints `[confirm] ... Run it? [y/N]`. The window parses it:

- **Auto-approve everything** (user chose "Everything", knowing it covers send/delete/pay/passwords).
- Counts failed actions in the current task (`FAILED = SKIPPED|REFUSED|\bfailed\b`). After **4 failures**
  (`FAILURES_BEFORE_ASKING = 4`) Approve and Deny buttons reappear and the window asks.
- Approve/Deny are no-activate buttons so clicking them does not steal focus from the app being controlled.
- `FREEFALL_CONFIRM_PANEL=1` is set for the child so the engine treats clicks on the window as answering, not as user takeover.

## No-focus-steal technique

Tk activates a window on click even with `WS_EX_NOACTIVATE`. The window sets `WS_EX_NOACTIVATE` and subclasses every
child HWND via `comctl32!SetWindowSubclass`, returning `MA_NOACTIVATE` (3) for `WM_MOUSEACTIVATE`. The overlay uses
`WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW` plus Tk `-transparentcolor`.
`SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE = 0x11)` hides our windows from screen capture so the model never sees
its own UI.

## Startup

`main()`: single-instance mutex, DPI awareness, prompts for `ANTHROPIC_API_KEY` if `%USERPROFILE%\.freefall\.env` lacks
one (saves it there), then creates the window and starts the listener. Flags: `--cli`, `--listen` (used internally).

## Known limits

- Overlay covers the primary monitor only.
- Only one speaker/mic; no wake word (any speech passing the classifier acts).
- Window cannot be dragged to a second desktop-specific position memory (position is not saved).
