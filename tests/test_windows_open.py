"""`open "Name"` on Windows: Start menu apps, known folders and links, never shells."""

from __future__ import annotations

import asyncio

import pytest

from freefall.act import winopen
from freefall.act.executor import Executor
from freefall.brain.prompt import system_prompt
from freefall.clock import SessionClock
from freefall.commands import Command


@pytest.fixture
def menu(tmp_path):
    for name in ("Google Chrome", "Microsoft Edge", "Notepad++", "Windows Terminal", "PowerShell 7", "Uninstall Chrome"):
        (tmp_path / "Sub" / f"{name}.lnk").parent.mkdir(exist_ok=True)
        (tmp_path / "Sub" / f"{name}.lnk").write_text("")
    return [tmp_path]


def test_best_start_menu_match_wins(menu):
    assert winopen.find_shortcut("chrome", menu).stem == "Google Chrome"
    assert winopen.find_shortcut("google chrome", menu).stem == "Google Chrome"
    assert winopen.find_shortcut("edge", menu).stem == "Microsoft Edge"
    assert winopen.find_shortcut("nothing like it", menu) is None


def test_shells_and_uninstallers_are_never_opened(menu):
    for name in ("cmd", "PowerShell", "terminal", "Windows Terminal", "regedit", "run"):
        assert isinstance(winopen.resolve(name, menu), str), name
    assert "uninstall" not in winopen.find_shortcut("chrome", menu).stem.lower()


def test_built_ins_links_and_folders(menu, tmp_path, monkeypatch):
    assert winopen.resolve("Notepad", menu) == ("notepad.exe", "notepad")
    assert winopen.resolve("https://example.com", menu) == ("https://example.com", "https://example.com")
    monkeypatch.setattr(winopen.Path, "home", lambda: tmp_path)
    (tmp_path / "Downloads").mkdir()
    assert winopen.resolve("downloads", menu) == (str(tmp_path / "Downloads"), "Downloads")


def test_unknown_names_say_why(menu):
    assert "was found" in winopen.resolve("flux capacitor", menu)


def test_executor_opens_through_the_opener():
    opened = []
    executor = Executor(object(), SessionClock(), live=True)
    executor.opener = lambda text: opened.append(text) or "Notepad"
    result = asyncio.run(executor.execute(Command("open", {"text": "notepad"}, 'open "notepad"', 0), None))
    assert opened == ["notepad"] and result.opened_app == "Notepad" and result.injected and not result.error


def test_executor_reports_a_failed_open():
    def fail(text):
        raise OSError("no app named x")

    executor = Executor(object(), SessionClock(), live=True)
    executor.opener = fail
    result = asyncio.run(executor.execute(Command("open", {"text": "x"}, 'open "x"', 0), None))
    assert result.error == "no app named x" and not result.injected


def test_without_an_opener_open_still_needs_the_app():
    executor = Executor(object(), SessionClock(), live=True)
    result = asyncio.run(executor.execute(Command("open", {"text": "x"}, 'open "x"', 0), None))
    assert result.error == "open needs the Freefall app client"


def test_prompt_teaches_open_only_when_the_runner_can():
    on = system_prompt(platform="windows", opens=True)
    off = system_prompt(platform="windows")
    assert 'open "Notepad"' in on and "never press win and type the name" in on
    assert "open " not in off.split("How to work:")[1].split("Click the center")[0].replace("open Start", "")


def test_typing_is_paced_so_a_stop_lands_before_the_text_is_queued():
    class Sink:
        def __init__(self):
            self.posted = []

        def post(self, ev):
            self.posted.append(ev)

    sink = Sink()
    executor = Executor(sink, SessionClock(), live=True)
    executor.type_pace_s = 0.05
    command = Command("type", {"text": "x" * 200}, "type", 0)

    async def run():
        task = asyncio.create_task(executor.execute(command, None))
        await asyncio.sleep(0.12)
        executor.killswitch.trigger("test")
        return await task

    result = asyncio.run(run())
    assert result.error == "stopped by kill switch"
    assert 0 < len(sink.posted) < 8


def test_long_text_is_pasted_once_and_short_text_is_typed():
    class Sink:
        def __init__(self):
            self.posted = []

        def post(self, ev):
            self.posted.append(ev)

    pasted = []

    def paster(text, press):
        pasted.append(text)
        press()
        return True

    sink = Sink()
    executor = Executor(sink, SessionClock(), live=True)
    executor.paster = paster
    long_text = "Tigers are the largest wild cats."
    result = asyncio.run(executor.execute(Command("type", {"text": long_text}, "type", 0), None))
    assert pasted == [long_text] and not result.error and result.injected
    assert [(e.kind, e.key) for e in sink.posted] == [
        ("key_down", "control"), ("key_down", "v"), ("key_up", "v"), ("key_up", "control")
    ]
    sink.posted.clear()
    asyncio.run(executor.execute(Command("type", {"text": "hi"}, "type", 0), None))
    assert pasted == [long_text] and sink.posted and all(e.kind == "unicode" for e in sink.posted)


def test_a_clipboard_that_cannot_be_used_falls_back_to_typing():
    class Sink:
        posted: list = []

        def post(self, ev):
            self.posted.append(ev)

    executor = Executor(Sink(), SessionClock(), live=True)
    executor.paster = lambda text, press: False
    asyncio.run(executor.execute(Command("type", {"text": "x" * 40}, "type", 0), None))
    assert Sink.posted and all(e.kind == "unicode" for e in Sink.posted)


@pytest.mark.parametrize(
    "exe,title,match",
    [
        ("Notepad.exe", "Untitled - Notepad", True),
        ("notepad.exe", "anything", True),
        ("Claude.exe", "Claude", True),
        ("chrome.exe", "Notepad tips - Google Chrome", False),
        ("explorer.exe", "Notepad++ folder", False),
        ("CalculatorApp.exe", "Calculator", True),
    ],
)
def test_an_open_window_is_recognised_by_program_or_title(exe, title, match):
    exes = winopen.app_exes("notepad.exe") if "otepad" in title or exe.lower() == "notepad.exe" else set()
    name = "notepad" if exes else ("Claude" if "Claude" in title else "Calculator" if "Calc" in exe else "x")
    if "Calc" in exe:
        exes = winopen.app_exes("calc.exe")
    assert winopen.window_matches(exe, title, exes, name) is match


def test_open_switches_to_a_running_app_instead_of_starting_another(monkeypatch):
    started, switched = [], []
    monkeypatch.setattr(winopen.sys, "platform", "win32")
    monkeypatch.setattr(winopen, "resolve", lambda text: ("notepad.exe", "notepad"))
    monkeypatch.setattr(winopen.os, "startfile", lambda target: started.append(target), raising=False)
    monkeypatch.setattr(winopen, "find_open_window", lambda exes, name: 42)
    monkeypatch.setattr(winopen, "_activate", lambda hwnd: switched.append(hwnd) or True)
    assert "already open" in winopen.open_target("notepad")
    assert switched == [42] and started == []
    monkeypatch.setattr(winopen, "find_open_window", lambda exes, name: None)
    assert winopen.open_target("notepad") == "notepad" and started == ["notepad.exe"]


def test_links_and_folders_always_open(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(winopen.sys, "platform", "win32")
    monkeypatch.setattr(winopen.os, "startfile", lambda target: started.append(target), raising=False)
    monkeypatch.setattr(winopen, "find_open_window", lambda exes, name: pytest.fail("not for links"))
    monkeypatch.setattr(winopen, "resolve", lambda text: ("https://example.com", "https://example.com"))
    winopen.open_target("https://example.com")
    monkeypatch.setattr(winopen, "resolve", lambda text: (str(tmp_path), "Downloads"))
    winopen.open_target("downloads")
    assert started == ["https://example.com", str(tmp_path)]


def test_the_windows_prompt_says_open_switches():
    assert "switches to the app if it is already open" in system_prompt(platform="windows", opens=True)


def test_input_to_an_admin_window_is_refused_with_a_reason():
    class Sink:
        posted: list = []

        def post(self, ev):
            self.posted.append(ev)

    executor = Executor(Sink(), SessionClock(), live=True)
    executor.input_blocked = lambda: "the window in front runs as administrator"
    for line in (Command("click", {"x": 1, "y": 1, "button": "left", "count": 1}, "click 1 1", 0),
                 Command("type", {"text": "hello there friend"}, "type", 0)):
        result = asyncio.run(executor.execute(line, None))
        assert result.error == "the window in front runs as administrator" and not result.injected
    assert Sink.posted == []


def test_input_goes_through_when_nothing_blocks_it():
    class Sink:
        posted: list = []

        def post(self, ev):
            self.posted.append(ev)

    executor = Executor(Sink(), SessionClock(), live=True)
    executor.input_blocked = lambda: None
    asyncio.run(executor.execute(Command("type", {"text": "hi"}, "type", 0), None))
    assert Sink.posted


def test_admin_check_reads_a_refused_token_as_elevated(monkeypatch):
    from freefall.act import winadmin

    monkeypatch.setattr(winadmin, "front_is_elevated", lambda: True)
    monkeypatch.setattr(winadmin, "we_are_elevated", lambda: False)
    assert "administrator" in winadmin.input_blocked()
    monkeypatch.setattr(winadmin, "we_are_elevated", lambda: True)
    assert winadmin.input_blocked() is None
    monkeypatch.setattr(winadmin, "front_is_elevated", lambda: False)
    monkeypatch.setattr(winadmin, "we_are_elevated", lambda: False)
    assert winadmin.input_blocked() is None


def test_the_windows_runner_does_not_offer_drawing():
    on = system_prompt(platform="windows", opens=True, draw=False)
    assert "box X Y W H" not in on and "Never open an app while the task is to close it" in on
