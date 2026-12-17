"""The floating window's conversation memory and speech handling (no model calls)."""

from __future__ import annotations

import pytest

pytest.importorskip("tkinter")

import freefall_float as ff  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_first_request_is_sent_as_is_with_the_speech_note_only_when_spoken():
    convo = ff.Conversation(Clock())
    assert convo.task("open notepad", spoken=False) == "open notepad"
    spoken = convo.task("open notepad", spoken=True)
    assert spoken.startswith("open notepad\n") and '"dog" for "dock"' in spoken


def test_a_follow_up_carries_the_question_that_was_asked():
    clock = Clock()
    convo = ff.Conversation(clock)
    convo.begin("Open Clod from the dog")
    convo.note('say "I don\'t see a Clod window in the dock. Do you want me to open Claude?"')
    convo.note("result: asked after 1 turn(s), 1 command(s): ...")
    convo.end()
    clock.now += 5
    assert convo.expects_reply()
    text = convo.task("yes, Claude", spoken=True)
    assert 'User: "Open Clod from the dog"' in text
    assert "Do you want me to open Claude?" in text
    assert "(asked)" in text and 'Now the user says: "yes, Claude"' in text
    assert "never repeat them" in text


def test_old_conversation_is_forgotten_and_only_the_last_few_kept():
    clock = Clock()
    convo = ff.Conversation(clock)
    for i in range(6):
        convo.begin(f"request {i}")
        convo.end()
        clock.now += 1
    assert [t["user"] for t in convo.turns] == ["request 2", "request 3", "request 4", "request 5"]
    clock.now += ff.Conversation.FORGET_S + 1
    assert convo.task("hello", spoken=False) == "hello"
    assert not convo.expects_reply()


def test_a_reply_is_expected_only_soon_after():
    clock = Clock()
    convo = ff.Conversation(clock)
    assert not convo.expects_reply()
    convo.begin("open notepad")
    convo.note("result: done after 1 turn(s)")
    convo.end()
    clock.now += 2
    assert not convo.expects_reply()  # finished: new speech must sound like a request or name Crayon
    convo.begin("open the dog")
    convo.note("result: asked after 1 turn(s): which dock?")
    convo.end()
    clock.now += 30
    assert convo.expects_reply()
    clock.now += 40
    assert not convo.expects_reply()


def test_said_lines_are_kept_once_and_answers_too():
    convo = ff.Conversation(Clock())
    convo.begin("can you see the dock")
    for _ in range(3):
        convo.note('say "The dock has Chrome and Notepad."')
    convo.note('answer "Chrome, Notepad and the Recycle Bin."')
    assert convo.turns[-1]["said"] == ["The dock has Chrome and Notepad.", "Chrome, Notepad and the Recycle Bin."]


@pytest.mark.parametrize("text", ["D O C K", "D-O-C-K", "C. L. A. U. D. E.", "d o c k."])
def test_spelled_words_are_recognised(text):
    assert ff.SPELLED.match(text)


@pytest.mark.parametrize("text", ["the dock", "open notepad", "OK", "I am here"])
def test_ordinary_speech_is_not_a_spelling(text):
    assert not ff.SPELLED.match(text)


def test_command_uses_the_chosen_model():
    argv = ff.command("hi", "anthropic:claude-sonnet-5-5")
    assert argv[argv.index("--provider") + 1] == "anthropic:claude-sonnet-5-5"
    assert dict(ff.MODELS)["Haiku"] == ff.PROVIDER


def test_ignored_speech_is_reported_with_its_words():
    import asyncio

    from freefall.audio.voice import VoiceEvent

    class Pipe:
        def __init__(self, kind, text):
            self.events, self.kind, self.text = [], kind, text

        async def _final(self, *args, **kwargs):
            if self.kind:
                self.events.append(VoiceEvent(self.kind, self.text, 0.0))

    import contextlib
    import io

    for kind, text, expected in [("ignored", "D O C K", "IGNORED\tD O C K"), (None, "", "MISS"), ("final", "open it", "")]:
        pipe = Pipe(kind, text)
        ff.report_misses(pipe)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            asyncio.run(pipe._final())
        assert out.getvalue().strip() == expected


def test_said_lines_are_read_through_the_cli_prefixes():
    convo = ff.Conversation(Clock())
    convo.begin("x")
    convo.note('[  1.2] cmd 1.1  say "Which dock?"')
    convo.note('  answer "Chrome."')
    assert convo.turns[-1]["said"] == ["Which dock?", "Chrome."]


def test_context_never_primes_an_app_and_says_closing_is_final():
    clock = Clock()
    convo = ff.Conversation(clock)
    convo.begin("open the notepad")
    convo.note("result: done after 1 turn(s)")
    convo.end()
    text = convo.task("close the notepad", spoken=True)
    assert "never open it again" in text and "never repeat them" in text
    assert "use it instead of opening another" not in text
    assert "note pad" not in ff.SPOKEN_NOTE  # an example that named Notepad made the model open it


def test_frozen_app_counts_bundled_packages(monkeypatch):
    """The Windows installer's frozen build has no pip records; bundled modules count."""
    import sys

    from freefall.audio import local_speech

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert local_speech.runtime_available() is True
    monkeypatch.setattr("importlib.util.find_spec", lambda name, *a: None if name == "onnx_asr" else object())
    assert local_speech.runtime_available() is False