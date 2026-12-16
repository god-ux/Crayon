"""A small always-on-top window for `freefall run` on Windows.

Type or speak a task. Safety prompts appear as Approve and Deny buttons. While
a task runs the window never takes keyboard focus, so a click on Approve
leaves the app (or Start menu) you are working in where it was. It is also
left out of screen captures, so the model never sees its own controls.
"""

from __future__ import annotations

import codecs
import ctypes
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROVIDER = "anthropic:claude-haiku-5-5"
STT = "parakeet:v3"
PROMPT = re.compile(r"\[confirm\] (.*?) Run it\? \[y/N\] ", re.S)
# Output lines worth showing; the timing tables are left to the run log.
SHOW = re.compile(r"task:|voice|cmd |result:|answer|SKIPPED|REFUSED|error|aborted|interrupted|stopped")

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11
WM_MOUSEACTIVATE = 0x21
MA_NOACTIVATE = 3
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
    ctypes.c_size_t,
    ctypes.c_size_t,
)
VK_ESCAPE = 0x1B
KEYEVENTF_KEYUP = 0x2


def load_env(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"\s*([^#\s=]+)\s*=\s*(.+?)\s*$", line)
        if match:
            os.environ.setdefault(match[1], match[2])


class Output:
    """Splits the run's output into lines and safety prompts."""

    def __init__(self) -> None:
        self.buffer = ""

    def feed(self, text: str) -> list[tuple[str, str]]:
        self.buffer += text.replace("\r\n", "\n")
        events: list[tuple[str, str]] = []
        while True:
            prompt = PROMPT.search(self.buffer)
            head = self.buffer[: prompt.start()] if prompt else self.buffer
            *lines, rest = head.split("\n")
            events += [("line", line) for line in lines if line.strip()]
            if not prompt:
                self.buffer = rest
                return events
            events.append(("confirm", " ".join(prompt[1].split())))
            self.buffer = self.buffer[prompt.end() :]


def command(task: str | None) -> list[str]:
    python = Path(sys.executable).with_name("python.exe")
    argv = [str(python), "-u", "-m", "freefall.cli", "run", "--live", "--yes-live", "--provider", PROVIDER]
    # No task text means listen for one spoken task.
    return argv + (["--text", task] if task else ["--voice", "--stt", STT])


class Panel:
    def __init__(self, root: tk.Tk, make_command=command) -> None:
        self.root, self.make_command = root, make_command
        self.proc: subprocess.Popen | None = None
        self.events: queue.Queue = queue.Queue()
        self.waiting = False  # a safety prompt is open
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.GetParent.restype = wintypes.HWND
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        self.user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        self.user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.before: int | None = None  # the window in front before this one

        root.title("Freefall")
        root.attributes("-topmost", True)
        width, height = 420, 300
        root.geometry(f"{width}x{height}+{root.winfo_screenwidth() - width - 24}+{root.winfo_screenheight() - height - 90}")

        top = tk.Frame(root)
        top.pack(fill="x", padx=8, pady=(8, 4))
        self.entry = tk.Entry(top, font=("Segoe UI", 11))
        self.entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.entry.bind("<Return>", lambda _e: self.run_typed())
        self.run_button = tk.Button(top, text="Run", width=5, command=self.run_typed)
        self.run_button.pack(side="left", padx=(6, 0))
        self.mic_button = tk.Button(top, text="Speak", width=6, command=lambda: self.start(None))
        self.mic_button.pack(side="left", padx=(4, 0))

        self.status = tk.Label(root, text="Ready", anchor="w", font=("Segoe UI", 9, "bold"))
        self.status.pack(fill="x", padx=8)

        self.ask = tk.Frame(root)
        self.question = tk.Label(self.ask, wraplength=390, justify="left", anchor="w")
        self.question.pack(fill="x")
        tk.Button(self.ask, text="Approve", bg="#1f7a3a", fg="white", command=lambda: self.answer(True)).pack(
            side="left", expand=True, fill="x"
        )
        tk.Button(self.ask, text="Deny", bg="#a12b2b", fg="white", command=lambda: self.answer(False)).pack(
            side="left", expand=True, fill="x", padx=(6, 0)
        )

        self.stop_button = tk.Button(root, text="Stop", state="disabled", command=self.stop)
        self.stop_button.pack(side="bottom", fill="x", padx=8, pady=(4, 8))
        self.log = tk.Text(root, height=6, wrap="word", state="disabled", font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=8, pady=(4, 0))

        root.update_idletasks()
        self.hwnd = self.user32.GetParent(root.winfo_id())
        if not os.environ.get("FREEFALL_FLOAT_CAPTURABLE"):
            self.user32.SetWindowDisplayAffinity(self.hwnd, WDA_EXCLUDEFROMCAPTURE)
        self.passive = False  # True while a run is on: clicks must not activate
        self.refuse_activation()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick()

    def refuse_activation(self) -> None:
        """Tk activates its window on a click even with WS_EX_NOACTIVATE, so
        answer WM_MOUSEACTIVATE ourselves in every widget's window."""
        comctl = ctypes.WinDLL("comctl32")
        comctl.SetWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t]
        comctl.DefSubclassProc.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        comctl.DefSubclassProc.restype = ctypes.c_ssize_t

        def proc(hwnd, message, wparam, lparam, _id, _data):
            if message == WM_MOUSEACTIVATE and self.passive:
                return MA_NOACTIVATE
            return comctl.DefSubclassProc(hwnd, message, wparam, lparam)

        self.subclass = SUBCLASSPROC(proc)  # kept alive as long as the windows
        widgets, handles = [self.root], [self.hwnd]
        while widgets:
            widget = widgets.pop()
            widgets += widget.winfo_children()
            handles.append(widget.winfo_id())
        for handle in handles:
            comctl.SetWindowSubclass(handle, self.subclass, 1, 0)

    def takes_focus(self, on: bool) -> None:
        self.passive = not on
        style = self.user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
        style = style & ~WS_EX_NOACTIVATE if on else style | WS_EX_NOACTIVATE
        self.user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, style)

    def tick(self) -> None:
        front = self.user32.GetForegroundWindow()
        if front and front != self.hwnd:
            self.before = front
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "confirm":
                    self.show_prompt(value)
                elif kind == "line":
                    if SHOW.search(value):
                        self.write(value)
                else:
                    self.finished(value)
        except queue.Empty:
            pass
        self.root.after(80, self.tick)

    def write(self, line: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line.strip() + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def run_typed(self) -> None:
        task = self.entry.get().strip()
        if task:
            self.start(task)

    def start(self, task: str | None) -> None:
        if self.proc:
            return
        # Hand the keyboard back to the app the user came from, then stay out
        # of its way for the whole run.
        if self.before and self.user32.GetForegroundWindow() == self.hwnd:
            self.user32.SetForegroundWindow(self.before)
        self.takes_focus(False)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "FREEFALL_CONFIRM_PANEL": str(self.hwnd)}
        self.proc = subprocess.Popen(
            self.make_command(task),
            cwd=ROOT,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self.read, args=(self.proc,), daemon=True).start()
        for widget in (self.run_button, self.mic_button, self.entry):
            widget.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.status.configure(text="Working..." if task else "Listening: say your task")

    def read(self, proc: subprocess.Popen) -> None:
        output = Output()
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        while chunk := proc.stdout.read1(4096):
            for event in output.feed(decode(chunk)):
                self.events.put(event)
        self.events.put(("done", proc.wait()))

    def show_prompt(self, text: str) -> None:
        self.waiting = True
        self.question.configure(text=f"Allow this? {text}")
        self.ask.pack(fill="x", padx=8, pady=4, after=self.status)
        self.status.configure(text="Waiting for your approval (no after 60 s)")
        self.root.bell()

    def answer(self, yes: bool) -> None:
        # One write per prompt: a second click must never answer the next one.
        if not self.waiting or not self.proc:
            return
        self.hide_prompt()
        try:
            self.proc.stdin.write(b"y\n" if yes else b"n\n")
            self.proc.stdin.flush()
        except OSError:
            pass
        self.status.configure(text="Working...")

    def hide_prompt(self) -> None:
        self.waiting = False
        self.ask.pack_forget()

    def stop(self) -> None:
        """Esc twice, Freefall's own kill switch: it releases held keys."""
        proc = self.proc
        if not proc:
            return
        self.status.configure(text="Stopping...")
        for _ in range(2):
            self.user32.keybd_event(VK_ESCAPE, 0, 0, 0)
            self.user32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)
        self.root.after(5000, lambda: proc.poll() is None and proc.kill())

    def finished(self, code: int) -> None:
        self.proc = None
        self.hide_prompt()
        self.takes_focus(True)
        for widget in (self.run_button, self.mic_button, self.entry):
            widget.configure(state="normal")
        self.entry.delete(0, "end")
        self.stop_button.configure(state="disabled")
        self.status.configure(text="Ready" if code == 0 else f"Ended with code {code}: see the lines below")

    def close(self) -> None:
        if self.proc:
            self.stop()
            self.root.after(1500, self.root.destroy)
        else:
            self.root.destroy()


def main() -> None:
    load_env(ROOT / ".env")
    root = tk.Tk()
    Panel(root)
    root.mainloop()


if __name__ == "__main__":
    main()
