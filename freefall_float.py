"""A small always-on-top window for `freefall run` on Windows.

Type a task, or leave listening on and just speak. Safety prompts appear as Approve and Deny buttons. While
a task runs the window never takes keyboard focus, so a click on Approve
leaves the app (or Start menu) you are working in where it was. It is also
left out of screen captures, so the model never sees its own controls.
"""

from __future__ import annotations

import array
import codecs
import ctypes
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from ctypes import wintypes
from pathlib import Path
from tkinter import messagebox

FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(__file__).resolve().parent
# Where the installed app keeps its keys and run logs.
HOME = Path.home() / ".freefall"
WORKDIR = HOME if FROZEN else ROOT
ENV_FILE = WORKDIR / ".env"
PROVIDER = "anthropic:claude-haiku-5-5"
STT = "parakeet:v3"
# Safety prompts are approved without asking, at the owner's choice, until this
# many actions of one task have failed; after that Approve and Deny are shown.
FAILURES_BEFORE_ASKING = 4
FAILED = re.compile(r"SKIPPED|REFUSED|\bfailed\b")
STOP_WORDS = {"stop", "cancel", "stop it", "freefall stop"}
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


def worker(*args: str) -> list[str]:
    """This program again, without a window, as the CLI or the listener."""
    if FROZEN:
        return [str(Path(sys.executable).with_name("FreefallWorker.exe")), *args]
    return [str(Path(sys.executable).with_name("python.exe")), "-u", str(Path(__file__).resolve()), *args]


def command(task: str) -> list[str]:
    return worker("--cli", "run", "--live", "--yes-live", "--provider", PROVIDER, "--text", task)


def level(pcm: bytes) -> int:
    """Loudness of a 16-bit chunk for the meter: -60 dB or less is 0, full scale 100."""
    peak = max((abs(sample) for sample in array.array("h", pcm)), default=0)
    return max(0, min(100, round((20 * math.log10(max(peak, 1) / 32768) + 60) / 60 * 100)))


def report_misses(pipe) -> None:
    """Print `MISS` for speech that ended without becoming a task."""
    final = pipe._final

    async def reported(*args, **kwargs):
        before = len(pipe.events)
        await final(*args, **kwargs)
        if not any(event.kind == "final" for event in pipe.events[before:]):
            print("MISS", flush=True)

    pipe._final = reported


def exit_with_window() -> None:
    """Close the microphone when the window that started us goes away. Never
    wait on stdin for this: on Windows a thread blocked reading a pipe stops
    the speech model's libraries from loading."""
    pid = os.environ.get("FREEFALL_PARENT", "")
    if not pid.isdigit():
        return
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    handle = kernel32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if handle:
        kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
    os._exit(0)


def listen() -> int:
    """Hear one utterance after another, printing each as `HEARD<tab>text`."""
    import asyncio

    from freefall.audio import VoicePipeline, local_speech, make_stt, mic_chunks
    from freefall.config import load_config
    from freefall.decide import get_decider

    threading.Thread(target=exit_with_window, daemon=True).start()
    if why := local_speech.problem(STT):
        print(f"ERROR\t{why}", flush=True)
        return 2
    cfg = load_config()

    async def run() -> None:
        stt = make_stt(STT, cfg)
        await stt.transcribe(bytes(32000), 16000)  # load the model before saying we listen
        pipe = VoicePipeline(
            stt,
            get_decider("local", cfg),
            on_final=lambda text: print("HEARD\t" + " ".join(text.split()), flush=True),
            early=False,
        )

        async def microphone():
            ready, loudest, count = False, 0, 0
            async for chunk in mic_chunks():
                if not ready:
                    ready = True
                    print(f"READY\t{microphone_name()}", flush=True)
                loudest, count = max(loudest, level(chunk[0])), count + 1
                if count == 4:
                    print(f"LEVEL\t{loudest}", flush=True)
                    loudest, count = 0, 0
                yield chunk

        report_misses(pipe)

        await pipe.run(microphone())

    try:
        asyncio.run(run())
    except Exception as exc:
        print(f"ERROR\t{exc}", flush=True)
        return 2
    return 0


def microphone_name() -> str:
    try:
        import sounddevice

        return sounddevice.query_devices(kind="input")["name"]
    except Exception:
        return "default microphone"


BG, CARD, HOVER, TEXT, MUTED = "#1f1f1f", "#2c2c2c", "#3a3a3a", "#ffffff", "#a5a5a5"
ACCENT, GREEN, RED, AMBER = "#4cc2ff", "#6ccb5f", "#ff6b6b", "#fcb83b"
FONT = "Segoe UI Variable Text"


def rounded(canvas: tk.Canvas, width: int, height: int, radius: int, fill: str) -> None:
    w, h, d = width - 1, height - 1, radius * 2
    for x, y, start in ((0, 0, 90), (w - d, 0, 0), (0, h - d, 180), (w - d, h - d, 270)):
        canvas.create_arc(x, y, x + d, y + d, start=start, extent=90, fill=fill, outline=fill)
    canvas.create_rectangle(radius, 0, w - radius, h, fill=fill, outline=fill)
    canvas.create_rectangle(0, radius, w, h - radius, fill=fill, outline=fill)


class Pill(tk.Canvas):
    """A rounded button (Tk's own cannot be restyled on Windows)."""

    def __init__(self, parent, text, command, width=90, height=34, fill=CARD, fg=TEXT) -> None:
        super().__init__(parent, width=width, height=height, bg=parent["bg"], highlightthickness=0, cursor="hand2")
        self.command, self.size, self.fill, self.fg, self.text = command, (width, height), fill, fg, text
        self.bind("<ButtonRelease-1>", lambda _e: self.command())
        self.bind("<Enter>", lambda _e: self.draw(hover=True))
        self.bind("<Leave>", lambda _e: self.draw())
        self.bind("<Configure>", lambda e: self.resized(e.width, e.height))
        self.draw()

    def resized(self, width: int, height: int) -> None:
        self.size = (width, height)
        self.draw()

    def set(self, text: str, fill: str, fg: str = TEXT) -> None:
        self.text, self.fill, self.fg = text, fill, fg
        self.draw()

    def draw(self, hover: bool = False) -> None:
        self.delete("all")
        w, h = self.size
        fill = self.fill
        if hover:
            fill = HOVER if fill == CARD else "#" + "".join(f"{min(255, int(fill[i:i + 2], 16) + 20):02x}" for i in (1, 3, 5))
        rounded(self, w, h, max(4, h // 5), fill)
        self.create_text(w / 2, h / 2, text=self.text, fill=self.fg, font=(FONT, 10, "bold"))


class Panel:
    def __init__(self, root: tk.Tk, make_command=command, listening: bool = True) -> None:
        self.root, self.make_command = root, make_command
        self.proc: subprocess.Popen | None = None
        self.listener: subprocess.Popen | None = None
        self.events: queue.Queue = queue.Queue()
        self.waiting = False  # a safety prompt is open
        self.failures = 0  # failed actions of the current task
        self.queued: str | None = None  # heard while busy; runs next
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.GetParent.restype = wintypes.HWND
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.before: int | None = None  # the window in front before this one

        root.title("Freefall")
        icon = Path(getattr(sys, "_MEIPASS", ROOT / "packaging")) / "freefall.ico"
        if icon.exists():
            root.iconbitmap(default=str(icon))
        root.configure(bg=BG)
        root.attributes("-topmost", True)
        scale = root.winfo_fpixels("1i") / 96
        self.scale = scale
        width, height = int(420 * scale), int(420 * scale)
        root.geometry(f"{width}x{height}+{root.winfo_screenwidth() - width - 24}+{root.winfo_screenheight() - height - 90}")
        root.minsize(int(380 * scale), int(360 * scale))
        px = lambda n: int(n * scale)

        header = self.header = tk.Frame(root, bg=BG)
        header.pack(fill="x", padx=px(16), pady=(px(12), px(8)))
        self.dot = tk.Canvas(header, width=px(12), height=px(12), bg=BG, highlightthickness=0)
        self.dot.pack(side="left")
        self.status = tk.Label(header, text="Ready", bg=BG, fg=TEXT, anchor="w", font=(FONT, 12, "bold"))
        self.mic_button = Pill(header, "Listening off", self.toggle_listening, width=px(118), height=px(30))
        self.mic_button.pack(side="right")
        self.status.pack(side="left", padx=px(8))

        meter = tk.Frame(root, bg=BG)
        meter.pack(fill="x", padx=px(16), pady=(0, px(8)))
        self.meter = tk.Canvas(meter, height=px(6), bg=CARD, highlightthickness=0)
        self.meter.pack(fill="x")
        self.mic_note = tk.Label(meter, text="Mic off", bg=BG, fg=MUTED, anchor="w", font=(FONT, 9))
        self.mic_note.pack(fill="x", pady=(px(3), 0))
        self.mic_name, self.sound_at = "", 0.0  # when the mic last picked something up
        self.header = meter  # safety prompts go below the meter

        self.ask = tk.Frame(root, bg=BG)
        self.question = tk.Label(
            self.ask, bg=BG, fg=AMBER, font=(FONT, 10), wraplength=px(384), justify="left", anchor="w"
        )
        self.question.pack(fill="x", pady=(0, px(6)))
        Pill(self.ask, "Approve", lambda: self.answer(True), width=px(190), fill="#2f7d32").pack(side="left")
        Pill(self.ask, "Deny", lambda: self.answer(False), width=px(190), fill="#a4373a").pack(side="right")

        bottom = tk.Frame(root, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=px(16), pady=(px(8), px(14)))
        box = tk.Frame(bottom, bg=CARD, highlightthickness=1, highlightbackground=HOVER, highlightcolor=ACCENT)
        box.pack(side="left", fill="x", expand=True)
        self.entry = tk.Entry(
            box, bg=CARD, fg=TEXT, insertbackground=TEXT, relief="flat", disabledbackground=CARD, font=(FONT, 11)
        )
        self.entry.pack(fill="x", padx=px(10), pady=px(7))
        self.entry.bind("<Return>", lambda _e: self.run_typed())
        self.run_button = Pill(bottom, "Run", self.run_or_stop, width=px(72), height=px(36), fill=ACCENT, fg="#000000")
        self.run_button.pack(side="right", padx=(px(8), 0))

        card = tk.Frame(root, bg=CARD)
        card.pack(fill="both", expand=True, padx=px(16), pady=(px(4), 0))
        self.log = tk.Text(
            card, bg=CARD, fg=MUTED, relief="flat", wrap="word", state="disabled", font=(FONT, 10), height=6,
            highlightthickness=0, spacing3=px(6),
        )
        self.log.pack(fill="both", expand=True, padx=px(12), pady=px(10))
        self.log.tag_configure("you", foreground=ACCENT)
        self.log.tag_configure("bad", foreground=RED)
        self.log.tag_configure("good", foreground=GREEN)

        root.update_idletasks()
        self.hwnd = self.user32.GetParent(root.winfo_id())
        self.style_window()
        if not os.environ.get("FREEFALL_FLOAT_CAPTURABLE"):
            self.user32.SetWindowDisplayAffinity(self.hwnd, WDA_EXCLUDEFROMCAPTURE)
        self.passive = False  # True while a run is on: clicks must not activate
        self.refuse_activation()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if listening:
            self.toggle_listening()
        self.tick()

    def style_window(self) -> None:
        """Windows 11 title bar: dark, rounded, coloured like the window."""
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        # immersive dark mode, rounded corners, caption colour (0x00BBGGRR)
        for attribute, value in ((20, 1), (33, 2), (35, 0x1F1F1F)):
            data = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(self.hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))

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
                    if self.failures < FAILURES_BEFORE_ASKING:
                        self.write(f"Auto-approved: {value}")
                        self.answer(True)
                elif kind == "line":
                    self.failures += bool(FAILED.search(value))
                    if SHOW.search(value):
                        self.show_line(value)
                elif kind == "level":
                    self.show_level(value)
                elif kind == "miss":
                    self.write("Didn't catch that. Please say it again.")
                elif kind == "ready":
                    self.mic_name, self.sound_at = value, time.monotonic()
                    if not self.proc:
                        self.status.configure(text="Listening")
                elif kind == "heard":
                    self.heard(value)
                elif kind == "done":
                    self.finished(value)
        except queue.Empty:
            pass
        self.pulse()
        self.root.after(80, self.tick)

    def pulse(self) -> None:
        colour = AMBER if self.waiting else ACCENT if self.proc else GREEN if self.listener else MUTED
        size = int(12 * self.scale)
        inset = 1 + (int(time.monotonic() * 3) % 2 if colour != MUTED else 0)
        self.dot.delete("all")
        self.dot.create_oval(inset, inset, size - inset, size - inset, fill=colour, outline=colour)

    def write(self, line: str, tag: str = "") -> None:
        self.log.configure(state="normal")
        self.log.insert("end", line.strip() + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def show_line(self, line: str) -> None:
        line = re.sub(r"^\s*\[\s*[\d.]+\]\s*", "", line).strip()
        if line.startswith("task:"):
            return
        bad = re.search(r"SKIPPED|REFUSED|error|aborted|stuck", line)
        self.write(re.sub(r"^cmd [\d.]+\s+", "", line), "bad" if bad else "good" if line.startswith("result: done") else "")

    def show_level(self, value: int) -> None:
        if not self.listener:
            return
        width, height = self.meter.winfo_width(), self.meter.winfo_height()
        self.meter.delete("all")
        self.meter.create_rectangle(0, 0, width * value / 100, height, fill=GREEN, outline=GREEN)
        now = time.monotonic()
        if value >= 25:
            self.sound_at = now
        if now - self.sound_at > 8:
            self.mic_note.configure(text=f"No sound from {self.mic_name}. Is it muted?", fg=AMBER)
        else:
            self.mic_note.configure(text=self.mic_name, fg=MUTED)

    def idle_status(self) -> str:
        return "Listening" if self.listener else "Ready"

    # -------------------------------------------------------------- listening
    def toggle_listening(self) -> None:
        if self.listener:
            listener, self.listener = self.listener, None
            listener.kill()
            self.queued = None
            self.mic_button.set("Listening off", CARD)
            self.meter.delete("all")
            self.mic_note.configure(text="Mic off", fg=MUTED)
        else:
            self.listener = self.spawn(worker("--listen"), os.environ.copy())
            threading.Thread(target=self.hear, args=(self.listener,), daemon=True).start()
            self.mic_button.set("Listening on", "#2f7d32")
        if not self.proc:
            self.status.configure(text="Starting microphone..." if self.listener else "Ready")

    def hear(self, listener: subprocess.Popen) -> None:
        for raw in listener.stdout:
            kind, _, text = raw.decode("utf-8", "replace").strip().partition("\t")
            if kind == "HEARD" and text:
                self.events.put(("heard", text))
            elif kind == "READY":
                self.events.put(("ready", text))  # Tk is touched by its own thread only
            elif kind == "LEVEL" and text.isdigit():
                self.events.put(("level", int(text)))
            elif kind == "MISS":
                self.events.put(("miss", None))
            elif kind == "ERROR":
                self.events.put(("line", f"error: microphone: {text}"))

    def heard(self, text: str) -> None:
        if not self.listener:
            return
        if text.lower().strip(" .!?,") in STOP_WORDS:
            self.queued = None
            self.stop()
        elif self.waiting:
            self.write(f"Heard \"{text}\". Use Approve or Deny to answer.")
        elif self.proc:
            self.queued = text
            self.write(f"Next: {text}", "you")
        else:
            self.start(text)

    # ------------------------------------------------------------------- runs
    def run_typed(self) -> None:
        task = self.entry.get().strip()
        if task:
            self.entry.delete(0, "end")
            self.start(task)

    def run_or_stop(self) -> None:
        if self.proc:
            self.queued = None
            self.stop()
        else:
            self.run_typed()

    def spawn(self, argv: list[str], env: dict) -> subprocess.Popen:
        env["PYTHONIOENCODING"] = "utf-8"
        env["FREEFALL_PARENT"] = str(os.getpid())
        return subprocess.Popen(
            argv,
            cwd=WORKDIR,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def start(self, task: str) -> None:
        if self.proc:
            return
        # Hand the keyboard back to the app the user came from, then stay out
        # of its way for the whole run.
        if self.before and self.user32.GetForegroundWindow() == self.hwnd:
            self.user32.SetForegroundWindow(self.before)
        self.takes_focus(False)
        self.failures = 0
        self.write(task, "you")
        self.proc = self.spawn(self.make_command(task), {**os.environ, "FREEFALL_CONFIRM_PANEL": str(self.hwnd)})
        threading.Thread(target=self.read, args=(self.proc,), daemon=True).start()
        self.entry.configure(state="disabled")
        self.run_button.set("Stop", RED, "#000000")
        self.status.configure(text="Working...")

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
        self.ask.pack(fill="x", padx=int(16 * self.scale), pady=(0, int(6 * self.scale)), after=self.header)
        self.status.configure(text="Needs your OK")
        if self.failures >= FAILURES_BEFORE_ASKING:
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
        self.entry.configure(state="normal")
        self.run_button.set("Run", ACCENT, "#000000")
        self.status.configure(text=self.idle_status())
        if code not in (0, 1):
            self.write(f"Ended with code {code}", "bad")
        if self.queued:
            task, self.queued = self.queued, None
            self.start(task)

    def close(self) -> None:
        self.queued = None
        if self.listener:
            self.toggle_listening()
        if self.proc:
            self.stop()
            self.root.after(1500, self.root.destroy)
        else:
            self.root.destroy()


def main() -> int:
    args = sys.argv[1:]
    WORKDIR.mkdir(parents=True, exist_ok=True)
    load_env(ENV_FILE)
    if args[:1] == ["--cli"]:
        from freefall.cli import main as cli

        return cli(args[1:])
    if args[:1] == ["--listen"]:
        return listen()
    # One window only: a second one would listen and act on the same speech.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW(None, False, "FreefallFloatWindow")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return 0
    ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)  # sharp text on scaled displays
    root = tk.Tk()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        if not ENV_FILE.exists():
            ENV_FILE.write_text("ANTHROPIC_API_KEY=\n", encoding="utf-8")
        root.withdraw()
        messagebox.showinfo("Freefall", f"Add your Anthropic API key to\n{ENV_FILE}\nthen start Freefall again.")
        os.startfile(ENV_FILE, "edit")
        return 1
    Panel(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
