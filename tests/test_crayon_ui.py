"""Crayon's window, driven offscreen with a stand-in worker (no model calls)."""

from __future__ import annotations

import os
import sys
import time

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import crayon_ui as cu  # noqa: E402
import freefall_float as ff  # noqa: E402

ECHO = [sys.executable, "-c", "print('result: done after 1 turn(s), 1 command(s): Opened Notepad.')"]
ASK = [sys.executable, "-c", "print('say \"Which dock do you mean?\"'); print('result: asked after 1 turn(s): which?')"]


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, monkeypatch, tmp_path):
    monkeypatch.setattr(ff, "SETTINGS", tmp_path / "float.json")
    runs: list[tuple[str, str]] = []
    holder: dict = {}

    def make(task, provider):
        runs.append((task, provider))
        return holder["w"].argv

    w = cu.Crayon(make_command=make, listening=False, overlay=False)
    holder["w"] = w
    w.argv = ECHO
    w.runs = runs
    w.listener = True  # as if the microphone were on
    yield w
    w.listener = None
    w.close()


def settle(app, window, seconds=8.0):
    """Let the stand-in run finish and its output arrive."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        window.tick()
        if not window.proc:
            return
        time.sleep(0.02)
    raise AssertionError("run did not finish")


def texts(window, who=None):
    return [t for w, t in window.feed_texts() if who is None or w == who]


@pytest.mark.parametrize(
    "said,rest",
    [
        ("Crayon, open Notepad", "open Notepad"),
        ("hey crayon open chrome", "open chrome"),
        ("Crayons. Close it.", "Close it."),
        ("Cray on, what time is it", "what time is it"),
        ("Crayon.", ""),
        ("open crayon box", None),
        ("I like crayons", None),
    ],
)
def test_the_name_is_found_only_at_the_start(said, rest):
    assert ff.called_by_name(said) == rest


@pytest.mark.parametrize(
    "said",
    [
        "Creon open Notepad", "Kryon, open Notepad", "Cry on open Notepad", "Cray on, open Notepad",
        "Kreon. open Notepad", "Crayan open Notepad", "Kreyon open Notepad", "Grayon open Notepad",
        "Krayon open Notepad", "Craon open Notepad", "Krion open Notepad", "Craiyon open Notepad",
        "Creyon open Notepad", "Rayon, open Notepad", "Hey Creon, open Notepad", "Okay, cry on, open Notepad",
        "Um, Kryon open Notepad", "Open Notepad, Crayon.", "Open Notepad, Creon",
    ],
)
def test_the_name_is_heard_however_it_is_spelled(said):
    assert ff.called_by_name(said).lower().rstrip(".") == "open notepad"


@pytest.mark.parametrize(
    "said",
    [
        "Green is my favourite colour", "Crown the king", "I drew it with a crayon", "Crane over there",
        "Cry later", "Queen of hearts", "Korean food", "Grain of rice", "Crying on the floor",
        "Cream on the cake", "Corn on the cob", "Groan all you like", "Christmas is coming",
    ],
)
def test_words_that_only_look_like_the_name_are_not_it(said):
    assert ff.called_by_name(said) is None


def test_names_the_user_adds_are_heard(window):
    assert ff.called_by_name("Crimson, open Notepad") is None
    window.edit_names(ask=lambda current: "Crimson, Klay-on")
    assert ff.called_by_name("Crimson, open Notepad") == "open Notepad"
    assert ff.called_by_name("klayon open Notepad") == "open Notepad"
    assert "Crimson" in texts(window)[-1]
    window.edit_names(ask=lambda current: None)  # cancelled: nothing changes
    assert ff.load_settings()[ff.EXTRA_NAMES_KEY] == ["Crimson", "Klay-on"]
    window.edit_names(ask=lambda current: "")
    assert ff.called_by_name("Crimson, open Notepad") is None


def test_a_misspelt_name_runs_the_request(app, window):
    window.heard("Kryon, open Notepad", judged=False)
    assert window.runs and window.runs[-1][0].startswith("open Notepad")
    settle(app, window)


def test_the_text_box_is_hidden_until_the_typing_switch_is_on(window):
    assert window.input_row.isHidden()
    window.type_switch.setChecked(True)
    assert not window.input_row.isHidden()
    window.type_switch.setChecked(False)
    assert window.input_row.isHidden()


def test_named_speech_runs_without_the_name(app, window):
    window.heard("Crayon, open Notepad", judged=False)
    assert window.runs[0][0].startswith("open Notepad")
    settle(app, window)
    assert "Opened Notepad." in texts(window, "good")


def test_name_alone_then_the_request(app, window):
    window.heard("Crayon.", judged=False)
    assert texts(window)[-1] == "Yes?" and not window.runs
    window.heard("open the calculator", judged=False)
    assert window.runs and window.runs[0][0].startswith("open the calculator")
    settle(app, window)


def test_unclear_speech_is_offered_never_typed_into_the_box(window):
    window.heard("paste hello in the Claude chat", judged=False)
    assert not window.runs
    assert window.entry.text() == ""  # never put where a paste or Enter would act on it
    assert "Tap to run" in texts(window, "heard")[-1]


def test_tapping_offered_speech_runs_it(app, window):
    window.heard("paste hello in the Claude chat", judged=False)
    bubble = [w for w in (window.feed.itemAt(i).widget() for i in range(window.feed.count())) if isinstance(w, cu.Bubble) and w.who == "heard"][-1]
    bubble.clicked.emit()
    assert window.runs[0][0].startswith("paste hello in the Claude chat")
    settle(app, window)


def test_an_answer_to_a_question_is_taken_in_context(app, window):
    window.argv = ASK
    window.heard("Crayon, open the thing in the dog")
    settle(app, window)
    assert "Which dock do you mean?" in texts(window, "crayon")
    window.argv = ECHO
    window.heard("D O C K", judged=False)  # the filter did not think it was a request
    task = window.runs[-1][0]
    assert 'Now the user says: "D O C K"' in task and "Which dock do you mean?" in task
    settle(app, window)


def test_after_a_finished_task_room_chat_does_not_start_another(app, window):
    window.heard("Crayon, open Notepad")
    settle(app, window)
    window.heard("that was quick wasn't it", judged=False)
    assert len(window.runs) == 1


def test_speech_during_a_run_is_queued_and_runs_next(app, window):
    window.heard("Crayon, open Notepad")
    window.heard("Crayon, type hello")
    assert len(window.runs) == 1 and window.queued == "type hello"
    settle(app, window)
    assert len(window.runs) == 2 and window.runs[1][0].startswith("Earlier in this conversation")
    settle(app, window)


def test_typed_requests_run_and_clear_the_box(app, window):
    window.type_switch.setChecked(True)
    window.entry.setText("open Downloads")
    window.run_typed()
    assert window.entry.text() == "" and window.runs[0][0] == "open Downloads"
    settle(app, window)


def test_model_and_cursor_settings_are_saved(window):
    window.next_model()
    assert window.model == "Sonnet" and window.provider == "anthropic:claude-sonnet-5-5"
    assert ff.load_settings()["model"] == "Sonnet"
    window.next_speed()
    assert ff.load_settings()["speed"] == window.speed


def test_the_chosen_model_is_used_for_the_run(app, window):
    window.next_model()
    window.heard("Crayon, open Notepad")
    assert window.runs[0][1] == "anthropic:claude-sonnet-5-5"
    settle(app, window)


def test_compact_mode_hides_the_body_and_comes_back(window):
    window.show()
    window.toggle_compact()
    assert window.body.isHidden() and window.footer.isHidden()
    window.toggle_compact()
    assert not window.body.isHidden()


def test_stop_words_stop_a_run(app, window):
    stopped = []
    window.stop = lambda: stopped.append(True)
    window.heard("Crayon, open Notepad")
    window.heard("Crayon stop")
    assert stopped
    settle(app, window)


def test_prompts_are_approved_until_four_failures(window):
    class Proc:
        def __init__(self):
            self.stdin = self
            self.sent = []

        def write(self, data):
            self.sent.append(data)

        def flush(self):
            pass

    window.proc = Proc()
    window.events.put(("confirm", "press return"))
    window.tick()
    assert window.proc.sent == [b"y\n"] and window.ask.isHidden()
    window.failures = ff.FAILURES_BEFORE_ASKING
    window.events.put(("confirm", "press return"))
    window.tick()
    assert window.proc.sent == [b"y\n"] and not window.ask.isHidden()
    window.answer(False)
    assert window.proc.sent == [b"y\n", b"n\n"]
    window.proc = None


def test_an_admin_window_offers_a_restart_once(app, window, monkeypatch):
    restarted = []
    monkeypatch.setattr(ff, "restart_elevated", lambda: restarted.append(True) or False)
    for _ in range(2):
        window.events.put(("line", "  FAILED click 558 237: the window in front runs as administrator, and Windows blocks"))
        window.tick()
    offers = [t for t in texts(window, "heard") if "administrator" in t]
    assert len(offers) == 1
    bubble = [w for w in (window.feed.itemAt(i).widget() for i in range(window.feed.count())) if isinstance(w, cu.Bubble) and "administrator" in w.label.text()][-1]
    bubble.clicked.emit()
    assert restarted and "did not restart" in texts(window, "bad")[-1]


def test_the_complex_switch_picks_the_complex_worker(app, window):
    used = []
    window.make_complex = lambda task, provider: used.append(task) or window.argv
    window.complex_switch.setChecked(True)
    window.heard("Crayon, open VS Code and create a project called todo list")
    assert used and used[0].startswith("open VS Code and create a project called todo list")
    assert not window.runs  # the quick worker was not used
    assert ff.load_settings()["complex"] is True
    settle(app, window)
    window.complex_switch.setChecked(False)
    window.heard("Crayon, open Notepad")
    assert window.runs and len(used) == 1
    settle(app, window)


def test_complex_steps_show_as_the_caption(window):
    window.show_line("step app launch Visual Studio Code")
    assert window.caption.text() == "app launch Visual Studio Code"