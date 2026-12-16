"""Bring the target app back to the front before keyboard input (issue #236).

The CLI posts keys to whichever app has focus. To answer a terminal
confirmation the user brings the terminal forward (cmd-tab or a click), so
after the prompt an approved `type` or `press` would land in the terminal.
The brain records the app in front when a prompt opens and, before the next
keyboard line, activates it again and checks it is frontmost
(`bring_to_front`); if it cannot, the line is refused and nothing is typed.
Activation is asked of AppKit first; `activateWithOptions_` is deprecated
from macOS 14 and may be declined for a process that is not an app with a
main run loop (the CLI), so when the target is not read back in front the
app is opened by its bundle id (`/usr/bin/open -b`) and read back again.

On Windows (`WindowsFrontApp`) the target is a window, not a process: the
foreground window when the prompt opens, brought back with
SetForegroundWindow. A popup that closed when it lost focus (the Start
menu) cannot be brought back, so the line is refused.

On macOS the frontmost app is read from LaunchServices (`lsappinfo`),
which is always current: NSWorkspace's frontmostApplication is refreshed on
the main run loop, which the CLI does not run, so it can be stale. Other
platforms have no reader (`make_front_app` returns None): no target is
recorded and keyboard lines go to whichever app has focus, as before.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from typing import Callable, Protocol

LSAPPINFO = "/usr/bin/lsappinfo"
OPEN = "/usr/bin/open"
# NSApplicationActivateIgnoringOtherApps
ACTIVATE_IGNORING_OTHER_APPS = 1 << 1
# How long the target app has to become frontmost after it is activated.
REFOCUS_TIMEOUT_S = 1.0
REFOCUS_POLL_S = 0.05
# Windows: ShowWindow, DwmGetWindowAttribute and OpenProcess constants.
SW_RESTORE = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_PID = re.compile(r'"pid"\s*=\s*(\d+)')
# A bundle id as `open -b` takes it; anything else (NULL, an option-like
# string) is not passed on.
_BUNDLE = re.compile(r'"CFBundleIdentifier"\s*=\s*"([A-Za-z0-9][A-Za-z0-9.\-]*)"')
_NAME = re.compile(r'"LSDisplayName"\s*=\s*"(.*)"\s*$', re.M)


class FrontApp(Protocol):
    def front_pid(self) -> int | None:
        """The frontmost app's process id, None if it cannot be read."""

    def activate(self, pid: int) -> bool:
        """Ask for the app with this pid to come to the front."""

    def open_app(self, pid: int) -> bool:
        """Fallback: open the app with this pid by its bundle id."""

    def bundle_id(self, pid: int) -> str | None:
        """The app's bundle id, None if it cannot be read."""

    def app_name(self, pid: int) -> str | None:
        """The app's display name, None if it cannot be read."""


class MacFrontApp:
    def _run(self, *args: str) -> str:
        return subprocess.run([LSAPPINFO, *args], capture_output=True, text=True, timeout=2, check=False).stdout.strip()

    def front_pid(self) -> int | None:
        try:
            asn = self._run("front")
            if not asn:
                return None
            m = _PID.search(self._run("info", "-only", "pid", asn))
        except Exception:
            return None
        return int(m.group(1)) if m else None

    def activate(self, pid: int) -> bool:
        try:
            from AppKit import NSRunningApplication

            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)
            return bool(app is not None and app.activateWithOptions_(ACTIVATE_IGNORING_OTHER_APPS))
        except Exception:
            return False

    def bundle_id(self, pid: int) -> str | None:
        try:
            m = _BUNDLE.search(self._run("info", "-only", "bundleid", f"#{pid}"))
        except Exception:
            return None
        return m.group(1) if m else None

    def app_name(self, pid: int) -> str | None:
        """The display name for a prompt: control characters dropped, at
        most 60 characters."""
        try:
            m = _NAME.search(self._run("info", "-only", "name", f"#{pid}"))
        except Exception:
            return None
        if not m:
            return None
        name = "".join(ch for ch in m.group(1) if ch.isprintable())[:60].strip()
        return name or None

    def open_app(self, pid: int) -> bool:
        """`/usr/bin/open -b <bundle id>`: a fixed argv, no shell. If several
        instances share the bundle id, another may come forward; the caller
        reads the front app back by pid, so that fails closed."""
        bundle = self.bundle_id(pid)
        if bundle is None:
            return False
        try:
            done = subprocess.run([OPEN, "-b", bundle], capture_output=True, text=True, timeout=5, check=False)
        except Exception:
            return False
        return done.returncode == 0


def bring_to_front(
    front: FrontApp,
    pid: int,
    timeout_s: float = REFOCUS_TIMEOUT_S,
    poll_s: float = REFOCUS_POLL_S,
    sleep: Callable[[float], None] = time.sleep,
) -> str | None:
    """Bring `pid` to the front and wait until it is frontmost. Returns how it
    got there ("already", "activate", "open") only once the frontmost app has
    been read back as `pid`; None if it never was (activation declined or not
    obeyed, and the `open -b` fallback did not bring it either)."""
    if front.front_pid() == pid:
        return "already"

    def read_back() -> bool:
        for _ in range(max(1, round(timeout_s / poll_s))):
            sleep(poll_s)
            if front.front_pid() == pid:
                return True
        return False

    if front.activate(pid) and read_back():
        return "activate"
    if front.open_app(pid) and read_back():
        return "open"
    return None


class WindowsFrontApp:
    """`FrontApp` for Windows. The "pid" it hands out is a window handle: one
    process can own several windows (two browser windows, two terminals), and
    only the window the user was in may be typed into."""

    # The terminal is clicked to answer a confirmation (brain/loop.py ANSWER_MOUSE).
    click_answers = True

    @property
    def keeps_focus(self) -> bool:
        """The answer comes from a button in a window that never takes focus
        (freefall_float.py sets its handle), so the app in front when the
        prompt closes is the app the line is for, not a terminal."""
        return self.panel is not None

    def __init__(self, user32=None, kernel32=None, dwmapi=None):
        if user32 is None:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            dwmapi = ctypes.WinDLL("dwmapi")
            user32.GetForegroundWindow.restype = wintypes.HWND
            for fn in (user32.IsWindow, user32.IsWindowVisible, user32.IsIconic, user32.SetForegroundWindow):
                fn.argtypes = [wintypes.HWND]
            user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
            user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
            kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel32.OpenProcess.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel32.QueryFullProcessImageNameW.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.LPWSTR,
                ctypes.POINTER(wintypes.DWORD),
            ]
            dwmapi.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        self.user32, self.kernel32, self.dwmapi = user32, kernel32, dwmapi
        panel = os.environ.get("FREEFALL_CONFIRM_PANEL", "")
        self.panel = int(panel) if panel.isdigit() else None

    def front_pid(self) -> int | None:
        front = self.user32.GetForegroundWindow() or None
        # The approval window itself is never a target.
        return None if front == self.panel else front

    def _shown(self, hwnd: int) -> bool:
        """The window still exists and is on screen. A dismissed Start menu or
        search box stays "visible" but cloaked."""
        import ctypes

        if not self.user32.IsWindow(hwnd) or not self.user32.IsWindowVisible(hwnd):
            return False
        cloaked = ctypes.c_int(0)
        failed = self.dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        return not failed and not cloaked.value

    def activate(self, pid: int) -> bool:
        try:
            if not self._shown(pid):
                return False
            if self.user32.IsIconic(pid):
                self.user32.ShowWindow(pid, SW_RESTORE)
            if self.user32.SetForegroundWindow(pid):
                return True
            # Windows may refuse a background process. Sharing the input queue
            # of the window in front lifts that for this one call.
            front = self.user32.GetForegroundWindow()
            if not front:
                return False
            ours = self.kernel32.GetCurrentThreadId()
            theirs = self.user32.GetWindowThreadProcessId(front, None)
            if not theirs or not self.user32.AttachThreadInput(ours, theirs, True):
                return False
            try:
                return bool(self.user32.SetForegroundWindow(pid))
            finally:
                self.user32.AttachThreadInput(ours, theirs, False)
        except Exception:
            return False

    def open_app(self, pid: int) -> bool:
        return False  # opening the program again would make a new window

    def bundle_id(self, pid: int) -> str | None:
        """The owning program's file name, lower case."""
        import ctypes
        from ctypes import wintypes

        try:
            owner = wintypes.DWORD(0)
            self.user32.GetWindowThreadProcessId(pid, ctypes.byref(owner))
            if not owner.value:
                return None
            process = self.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, owner.value)
            if not process:
                return None
            try:
                size = wintypes.DWORD(1024)
                path = ctypes.create_unicode_buffer(size.value)
                if not self.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                    return None
            finally:
                self.kernel32.CloseHandle(process)
        except Exception:
            return None
        return path.value.rsplit("\\", 1)[-1].lower() or None

    def app_name(self, pid: int) -> str | None:
        name = self.bundle_id(pid)
        if name is None:
            return None
        return "".join(ch for ch in name if ch.isprintable())[:60].strip() or None


def make_front_app() -> FrontApp | None:
    if sys.platform == "darwin":
        return MacFrontApp()
    if sys.platform == "win32":
        return WindowsFrontApp()
    return None
