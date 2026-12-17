"""Windows keeps programs that run as administrator out of reach of ordinary
ones (UIPI): clicks and keys sent to them are dropped without an error, so a
run went on clicking a window that never reacted (CPU-Z). Detect it and say so."""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

MESSAGE = (
    "the window in front runs as administrator, and Windows blocks clicks and keys from Crayon there. "
    'Stop and tell the user with say "...": restart Crayon as administrator (Crayon offers a button) to control it.'
)


def _elevated(process) -> bool | None:
    """True/False for a process handle, None when its token cannot be read."""
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    token = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        value, size = wintypes.DWORD(), wintypes.DWORD()
        if not advapi32.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(value), 4, ctypes.byref(size)):
            return None
        return bool(value.value)
    finally:
        kernel32.CloseHandle(token)


def we_are_elevated() -> bool:
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    return bool(_elevated(kernel32.GetCurrentProcess()))


def front_is_elevated() -> bool:
    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetForegroundWindow.restype = wintypes.HWND
    kernel32.OpenProcess.restype = wintypes.HANDLE
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not process:
        return False
    try:
        # An ordinary process may not open an elevated one's token: that
        # refusal is itself the answer.
        elevated = _elevated(process)
        return elevated is None or elevated
    finally:
        kernel32.CloseHandle(process)


def input_blocked() -> str | None:
    if sys.platform != "win32":
        return None
    try:
        if front_is_elevated() and not we_are_elevated():
            return MESSAGE
    except OSError:
        return None
    return None
