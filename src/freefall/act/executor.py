"""Executor: runs validated commands as OS input (live) or prints them (dry-run)."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable

from ..clock import SessionClock
from ..commands import ELEMENT_VERBS, Command
from ..safety.killswitch import KillSwitch
from ..types import Frame
from .events import HeldState, OSEvent, plan_events, release_all
from .mapping import Mapping

# How fast a live pointer glides to its target, in pixels per second
# (FREEFALL_CURSOR_SPEED: a name below, or a number). Instant jumps, as before.
CURSOR_SPEEDS = {"slow": 700.0, "normal": 2000.0, "fast": 6000.0, "instant": 0.0}
GLIDE_STEP_S = 0.008
MAX_GLIDE_S = 1.5  # a long trip never takes longer than this, whatever the speed


def cursor_speed(value: str | None) -> float:
    """Pixels per second for a speed name or number; 0 is instant. Unknown
    values mean instant, the behaviour before this setting existed."""
    value = (value or "instant").strip().lower()
    if value in CURSOR_SPEEDS:
        return CURSOR_SPEEDS[value]
    try:
        return max(0.0, float(value))
    except ValueError:
        return 0.0


INPUT_VERBS = {"move", "click", "double", "drag", "scroll", "type", "press", "hold", "release", "wait"}


def type_refusal(n: int, limit: int) -> str | None:
    """Why a type line of `n` characters is refused where one line types at
    most `limit`, else None."""
    if n <= limit:
        return None
    return (
        f"type of {n} characters refused: this computer types at most {limit} characters in one "
        f"type line. Nothing was typed. Split the text into type lines of at most {limit} characters each."
    )


@dataclass
class ExecResult:
    command: Command
    events: list[OSEvent] = field(default_factory=list)
    posted_t: float | None = None  # session time the last OS event was posted
    # A remote client's own clock when it posted the input (its ack's `at`),
    # comparable with frames' `captured`; None for local input.
    posted_client_t: float | None = None
    injected: bool = False
    error: str | None = None
    opened_app: str | None = None


class Executor:
    def __init__(self, backend, clock: SessionClock, killswitch: KillSwitch | None = None, live: bool = False):
        self.backend = backend
        self.clock = clock
        self.killswitch = killswitch or KillSwitch()
        self.live = live
        self.user_event_count: Callable[[], int] | None = None
        # Live pointer glide (px/s, 0 = jump) and where the cursor is now; and
        # a hook told of every pointer event before it is posted (the floating
        # window draws them).
        self.speed = 0.0
        # Starts an app, folder or link by name where the platform can (Windows,
        # act/winopen.py); None leaves `open` to the Freefall app client.
        self.opener: Callable[[str], str] | None = None
        # Seconds between typed chunks. Typing is queued in the system input
        # queue and cannot be recalled, so a slow app (Notepad) keeps "typing"
        # long after a stop unless we feed it no faster than it drains.
        self.type_pace_s = 0.0
        # Pastes long text in one go (act/winpaste.py): paster(text, press_paste)
        # returns False when it could not and the text must be typed.
        self.paster: Callable[[str, Callable[[], None]], bool] | None = None
        self.paste_min_chars = 12
        # Why input cannot reach the window in front (Windows: it runs as
        # administrator), or None. Windows drops such input without an error.
        self.input_blocked: Callable[[], str | None] | None = None
        self.cursor_now: Callable[[], tuple[float, float]] | None = None
        self.on_pointer: Callable[[str, float, float], None] | None = None
        self.held = HeldState()
        # Where the last posted pointer event went, and where the held mouse
        # button went down: release_all lets go there.
        self.pointer: tuple[float, float] | None = None
        self.pressed_at: tuple[float, float] | None = None

    async def execute(self, cmd: Command, frame: Frame | None) -> ExecResult:
        res = ExecResult(cmd)
        if cmd.verb in ELEMENT_VERBS:
            # Only a client that sent the element table can act on its ids.
            res.error = "element commands need a client with an element table"
            return res
        if cmd.verb == "open" and self.live:
            if self.opener is None:
                # Opening apps and folders is done by the Freefall app client.
                res.error = "open needs the Freefall app client"
                return res
            try:
                res.opened_app = await asyncio.to_thread(self.opener, cmd.args["text"])
            except Exception as exc:
                res.error = str(exc)
                return res
            res.injected = True
            res.posted_t = self.clock.now()
            return res
        if cmd.verb == "copy" and self.live:
            res.error = "copy needs the Freefall app client"
            return res
        if cmd.verb not in INPUT_VERBS:
            res.posted_t = self.clock.now()
            return res
        if self.live and self.input_blocked is not None and (why := self.input_blocked()):
            res.error = why
            return res
        limit = getattr(self.backend, "max_type_chars", None)
        if cmd.verb == "type" and limit is not None:
            # A backend that types one character at a time (Windows, public
            # #1260) takes at most `limit` per line, as the Windows client.
            # The brain refuses such a line first (Brain.refuses) and goes on;
            # this is the backstop for any other caller.
            res.error = type_refusal(len(cmd.args.get("text", "")), limit)
            if res.error:
                return res
        if await self._paste(cmd, res):
            res.posted_t = self.clock.now()
            res.injected = res.error is None
            return res
        try:
            mapping = Mapping.for_frame(frame) if frame is not None else None
            res.events = plan_events(cmd, mapping, deepcopy(self.held))
        except Exception as exc:
            res.error = str(exc)
            return res
        try:
            await self._post_events(res)
        except BaseException:
            self.release_all()
            raise
        if res.error:
            self.release_all()
        res.posted_t = self.clock.now()
        res.injected = self.live and res.error is None
        return res

    async def _paste(self, cmd: Command, res: ExecResult) -> bool:
        """Long `type` text as one paste. True: handled (res.error says if it failed)."""
        text = cmd.args.get("text", "") if cmd.verb == "type" else ""
        if not (self.live and self.paster and len(text) >= self.paste_min_chars) or self.killswitch.stopped:
            return False
        if self.held.keys:  # a held modifier would turn the paste into another shortcut
            return False

        def press() -> None:
            for kind, key in (("key_down", "control"), ("key_down", "v"), ("key_up", "v"), ("key_up", "control")):
                self.backend.post(OSEvent(kind, key=key))

        try:
            if not await asyncio.to_thread(self.paster, text, press):
                return False
        except Exception as exc:
            res.error = str(exc)
        return True

    async def _post_events(self, res: ExecResult) -> None:
        prev: OSEvent | None = None
        count = self.user_event_count if self.live and res.command.verb == "type" else None
        before = count() if count is not None else 0
        posted = 0
        for index, ev in enumerate(res.events, 1):
            if self.killswitch.stopped:
                res.error = "stopped by kill switch"
                break
            if ev.kind == "sleep":
                await asyncio.sleep(ev.ms / 1000.0)
                continue
            if self.live and prev is not None and prev.kind == "mouse_move" and ev.kind == "mouse_down":
                await asyncio.sleep(0.015)  # let the target see hover before the press
            if self.killswitch.stopped:
                res.error = "stopped by kill switch"
                break
            if self.live and ev.kind == "mouse_move" and ev.x is not None and ev.y is not None:
                if not await self._glide(ev.x, ev.y):
                    res.error = "stopped by kill switch" if self.killswitch.stopped else "pointer interrupted by user input"
                    break
            if self.on_pointer is not None and ev.x is not None and ev.y is not None and ev.kind != "sleep":
                self.on_pointer(ev.kind, ev.x, ev.y)
            self.backend.post(ev)
            posted = index
            if self.live and ev.kind == "unicode":
                # Backends pace each chunk synchronously. Let queued stops run
                # before the next chunk or a following command such as Enter.
                await asyncio.sleep(self.type_pace_s)
                if self.killswitch.stopped:
                    res.error = "stopped by kill switch"
                    break
                if count is not None and count() != before:
                    res.error = "typing interrupted by user input"
                    break
            if ev.kind == "key_down" and ev.key not in self.held.keys:
                self.held.keys.append(ev.key)
            elif ev.kind == "key_up" and ev.key in self.held.keys:
                self.held.keys.remove(ev.key)
            elif ev.kind == "mouse_down":
                self.held.button = ev.button
                # `hold mouse` goes down where the last move left the pointer.
                self.pressed_at = (ev.x, ev.y) if ev.x is not None and ev.y is not None else self.pointer
            elif ev.kind == "mouse_up":
                self.held.button = None
                self.pressed_at = None
            if ev.x is not None and ev.y is not None:
                self.pointer = (ev.x, ev.y)
            prev = ev
        if self.live and res.error:
            # The CLI reports these events as posted. Omit the unsent tail.
            del res.events[posted:]

    async def _glide(self, x: float, y: float) -> bool:
        """Move the pointer to (x, y) at `speed` instead of jumping. False if
        the kill switch stopped it on the way. Moves are tagged as ours, so
        they are not mistaken for the user's."""
        if self.speed <= 0:
            return True
        start = None
        if self.cursor_now is not None:  # the real cursor: the user may have moved it
            try:
                start = self.cursor_now()
            except Exception:
                start = None
        start = start or self.pointer
        if start is None:
            return True
        taken_over = self.user_event_count() if self.user_event_count else 0
        dx, dy = x - start[0], y - start[1]
        seconds = min(MAX_GLIDE_S, (dx * dx + dy * dy) ** 0.5 / self.speed)
        steps = int(seconds / GLIDE_STEP_S)
        for i in range(1, steps):
            if self.killswitch.stopped or (self.user_event_count and self.user_event_count() != taken_over):
                return False
            px, py = start[0] + dx * i / steps, start[1] + dy * i / steps
            if self.on_pointer is not None:
                self.on_pointer("mouse_move", px, py)
            self.backend.post(OSEvent("mouse_move", px, py))
            await asyncio.sleep(GLIDE_STEP_S)
        return True

    def release_all(self) -> list[OSEvent]:
        """Let go of every held key and button: Esc twice, a stop, a failed
        line, a lost screen or the end of a run. A held mouse button is
        dragged back to where it went down and let go there, since a button
        fires where it is released. Posts even after the kill switch: it only
        lets go. A `release all` line from the planner is planned like any
        line and lets go where the pointer is."""
        back = self.pressed_at if self.held.button else None
        self.pressed_at = None
        evs = release_all(self.held)
        if back is not None:
            x, y = back
            evs = [OSEvent("mouse_drag", x, y, button=evs[0].button)] + [
                OSEvent("mouse_up", x, y, button=e.button) if e.kind == "mouse_up" else e for e in evs
            ]
            self.pointer = back
        for ev in evs:
            try:
                self.backend.post(ev)
            except Exception:
                pass
        return evs
