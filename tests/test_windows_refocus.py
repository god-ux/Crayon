"""Windows: clicking the terminal to answer a confirmation does not cancel
the action, and the window the user was in is brought back before typing."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from freefall.act.focus import WindowsFrontApp, bring_to_front

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows window handles")

TARGET, TERMINAL = 100, 200


class User32:
    def __init__(self, *, exists=True, allow=True):
        self.front = TERMINAL
        self.exists = exists
        self.allow = allow

    def GetForegroundWindow(self):
        return self.front

    def IsWindow(self, hwnd):
        return self.exists

    def IsWindowVisible(self, hwnd):
        return self.exists

    def IsIconic(self, hwnd):
        return False

    def SetForegroundWindow(self, hwnd):
        if self.allow:
            self.front = hwnd
        return self.allow

    def GetWindowThreadProcessId(self, hwnd, owner):
        return 7

    def AttachThreadInput(self, ours, theirs, attach):
        return True


class Kernel32:
    def GetCurrentThreadId(self):
        return 1


class Dwm:
    def __init__(self, cloaked=False):
        self.cloaked = cloaked

    def DwmGetWindowAttribute(self, hwnd, attribute, out, size):
        out._obj.value = int(self.cloaked)
        return 0


def front(user32, cloaked=False):
    return WindowsFrontApp(user32, Kernel32(), Dwm(cloaked))


def test_the_window_is_brought_back():
    user32 = User32()
    assert bring_to_front(front(user32), TARGET) == "activate"
    assert user32.front == TARGET


@pytest.mark.parametrize("user32, cloaked", [(User32(exists=False), False), (User32(), True), (User32(allow=False), False)])
def test_a_window_that_cannot_come_back_is_reported(user32, cloaked):
    assert bring_to_front(front(user32, cloaked), TARGET, timeout_s=0.05) is None
    assert user32.front == TERMINAL


@pytest.mark.parametrize("reason", ["user mouse_down", "user scroll"])
@pytest.mark.parametrize("front_app", [None, WindowsFrontApp(User32(), Kernel32(), Dwm())])
def test_mouse_input_during_a_prompt(reason, front_app):
    from freefall.brain.loop import Brain

    brain = object.__new__(Brain)
    brain.__dict__.update(
        _answering=True, _asked_t=10.0, _answered_t=float("-inf"), takeovers=0, _target_pending=False, telemetry=None
    )
    brain.interrupted = asyncio.Event()
    brain.front_app = front_app
    brain.interrupt(reason, at=11.0)
    # Without a reader that restores the window, a click still cancels.
    assert brain.interrupted.is_set() == (front_app is None)
    brain.interrupted.clear()
    brain.takeovers = 0
    brain._answering, brain._answered_t = False, 12.0
    brain.interrupt(reason, at=13.0)
    assert brain.interrupted.is_set() and brain.takeovers == 1


def test_panel_window_is_never_a_target(monkeypatch):
    monkeypatch.setenv("FREEFALL_CONFIRM_PANEL", str(TERMINAL))
    reader = front(User32())
    assert reader.keeps_focus and reader.front_pid() is None


def test_without_the_panel_focus_is_not_assumed_kept(monkeypatch):
    monkeypatch.delenv("FREEFALL_CONFIRM_PANEL", raising=False)
    assert not front(User32()).keeps_focus


def test_panel_reads_prompts_and_answers_once():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from freefall_float import Output

    output = Output()
    assert output.feed("task: x\n\n[confirm] press return  (the focused ") == [("line", "task: x")]
    events = output.feed("element is unknown). Run it? [y/N] ")
    assert events == [("confirm", "press return (the focused element is unknown).")]
    assert output.buffer == ""


def test_mic_level_scale():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from freefall_float import level

    assert level(b"\x00\x00" * 100) == 0
    assert level(b"\xff\x7f" * 100) == 100
    assert 0 < level((1000).to_bytes(2, "little") * 100) < 60
