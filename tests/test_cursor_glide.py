"""Live pointer glide: the cursor travels to its target, and stops for the user."""

from __future__ import annotations

import asyncio

from freefall.act.events import OSEvent
from freefall.act.executor import Executor, ExecResult, cursor_speed
from freefall.clock import SessionClock
from freefall.commands import Command


class Backend:
    def __init__(self):
        self.moves = []

    def post(self, event):
        self.moves.append((event.kind, event.x, event.y))


def run(executor, events):
    result = ExecResult(Command("move", {}, "move", 0), events=events)
    asyncio.run(executor._post_events(result))
    return result


def test_speed_names_and_numbers():
    assert cursor_speed("fast") > cursor_speed("slow") > 0
    assert cursor_speed("instant") == 0 == cursor_speed(None) == cursor_speed("bogus")
    assert cursor_speed("1234") == 1234.0


def test_glide_passes_through_points_and_reports_them():
    backend, seen = Backend(), []
    executor = Executor(backend, SessionClock(), live=True)
    executor.speed, executor.cursor_now = cursor_speed("slow"), lambda: (0.0, 0.0)
    executor.on_pointer = lambda kind, x, y: seen.append((kind, x, y))
    run(executor, [OSEvent("mouse_move", 100.0, 0.0)])
    xs = [x for _, x, _ in backend.moves]
    assert len(xs) > 3 and xs == sorted(xs) and xs[-1] == 100.0
    assert len(seen) == len(backend.moves)


def test_instant_speed_jumps_straight_there():
    backend = Backend()
    executor = Executor(backend, SessionClock(), live=True)
    executor.cursor_now = lambda: (0.0, 0.0)
    run(executor, [OSEvent("mouse_move", 500.0, 500.0)])
    assert backend.moves == [("mouse_move", 500.0, 500.0)]


def test_user_input_stops_the_glide():
    backend, taken = Backend(), [0]
    executor = Executor(backend, SessionClock(), live=True)
    executor.speed, executor.cursor_now = cursor_speed("slow"), lambda: (0.0, 0.0)
    executor.user_event_count = lambda: taken.__setitem__(0, taken[0] + (len(backend.moves) == 3)) or taken[0]
    result = run(executor, [OSEvent("mouse_move", 1000.0, 0.0)])
    assert result.error == "pointer interrupted by user input"
    assert len(backend.moves) < 10


def test_dry_run_never_glides():
    backend = Backend()
    executor = Executor(backend, SessionClock(), live=False)
    executor.speed, executor.cursor_now = cursor_speed("slow"), lambda: (0.0, 0.0)
    run(executor, [OSEvent("mouse_move", 900.0, 900.0)])
    assert len(backend.moves) == 1
