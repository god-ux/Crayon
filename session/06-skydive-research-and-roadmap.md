# 06. ChatGPT Skydive research and roadmap

## What Skydive is (from public sources, researched this session)

OpenAI's computer-control mode in the ChatGPT **macOS desktop app**, launched 14 Dec 2026 (Pro, outside EEA/UK/CH, and
Business Premium; Windows "soon").
- Voice or text commands. Uses a **live video stream** of the screen, not single screenshots.
- A transparent overlay draws circles/annotations on screen. Start from sidebar, Dock icon or a shortcut;
  stop with an on-screen button, Esc twice, or a shortcut.
- Moving the mouse/typing takes control back ("always prioritize user inputs over agent inputs"). Cursor speed is adjustable.
- Pauses a few seconds and asks for review before sending messages or permanently deleting files.
- Does not save screen images or audio. Claims over 10x faster than the older computer use (17x / 26x on the Default / Fastest
  tiers; about 2 minutes vs 11 on OSWorld 2.1). Built on the GPT-6 model family.

## Gap analysis (Freefall vs Skydive)

| Skydive feature | Freefall now |
|---|---|
| Voice + text | Yes (local speech model; continuous) |
| Overlay while working | Yes, ring + click ripple (primary monitor) |
| Global shortcut | Yes (`Ctrl+Alt+F`) |
| Esc-twice stop | Yes |
| User input takes over | Yes (engine already had it; pointer glide stops on movement) |
| Adjustable cursor speed | Yes |
| Review before send/delete | **Deliberately off** (user chose auto-approve everything, with 4-failure fallback) |
| Fast actions | Partly: direct `open`, prompt caching, fewer waits. Still screenshot-per-step |
| Live video stream | **No** |
| Annotations / answer cards drawn on screen | Not on Windows |
| Windows installer | Yes (unsigned) |

## Agency-agents used

`agency-agents/` (330 persona markdown files; user-added, untracked) was consulted for: Desktop App Engineer
(global shortcuts, narrow IPC), UI Designer, UX Architect, Privacy Engineer, Code Reviewer, Rapid Prototyper. I used the
`caveman:cavecrew-reviewer` subagent for the two code reviews (file 02 item 11).

## Phases

- **Phase 1 (done, commit `b3085e3`):** overlay ring + click ripples, global hotkey with fallback, cursor-speed setting
  and visible glide, takeover-aware pointer, `WDA_EXCLUDEFROMCAPTURE`.
- **Phase 2 (done, commit `f3d81bf`):** speed. Found each model step costs 0.7-2.2 s (about 3.3k input tokens) and tasks used 2-6 steps,
  with many wasted on the Start menu. Added direct `open`, told planner to skip fixed waits, enabled prompt caching.
  **Not measured live yet.**

## Ideas for Phase 3 (not started)

1. Multi-monitor overlay (one overlay window per screen, or virtual screen bounds).
2. Annotations/answer cards on Windows (engine already supports `box`, `arrow`, `answer` for clients with `draw`).
3. Measure real step times; trim screenshot size/JPEG quality; batch more commands per turn; early-done check tuning.
4. Faster capture path or streaming (DXGI duplication) for a closer "live video" feel.
5. System tray icon, start-with-Windows option, remember window position.
6. Code signing; ship the speech model with or download it from the installer.
7. A user-visible "review before send/delete" switch, off by default per the user's decision.
8. Wake word or push-to-talk option to reduce accidental activation from nearby voices.

## Safety trade-off the user accepted

Auto-approve everything means a misheard command or another voice nearby can trigger sends, deletes, payments or password
entry. I warned about this explicitly before the user chose "Everything". The fallback (ask after 4 failures) and the
two-Esc / voice stop are the only brakes. Revisit if this becomes a problem.
