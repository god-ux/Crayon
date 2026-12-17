"""Long text goes in with one paste instead of one keystroke per character.

Keystrokes sent faster than a slow app (Notepad) reads them are dropped or
repeated ("rrrrrr", ".........") and cannot be recalled by a stop. A paste is
all-or-nothing. The user's own clipboard text is put back afterwards; if the
clipboard holds something that is not plain text (a picture, files), nothing
is pasted and the caller types instead."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
PASTE_MIN_CHARS = 12
SETTLE_S = 0.35  # the target reads the clipboard after the key press; do not restore before it has

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = wintypes.LPVOID
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]


def _open() -> bool:
    for _ in range(20):
        if _user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def read_text() -> tuple[bool, str | None]:
    """(readable, text). text is None for an empty clipboard; readable is False
    when it holds anything but plain text, or cannot be opened."""
    if not _open():
        return False, None
    try:
        if _user32.CountClipboardFormats() == 0:
            return True, None
        if not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return False, None
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        pointer = _kernel32.GlobalLock(handle) if handle else None
        if not pointer:
            return False, None
        try:
            return True, ctypes.wstring_at(pointer)
        finally:
            _kernel32.GlobalUnlock(handle)
    finally:
        _user32.CloseClipboard()


def write_text(text: str | None) -> bool:
    if not _open():
        return False
    try:
        _user32.EmptyClipboard()
        if text is None:
            return True
        data = (text + "\0").encode("utf-16-le")
        handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        pointer = _kernel32.GlobalLock(handle) if handle else None
        if not pointer:
            return False
        ctypes.memmove(pointer, data, len(data))
        _kernel32.GlobalUnlock(handle)
        return bool(_user32.SetClipboardData(CF_UNICODETEXT, handle))
    finally:
        _user32.CloseClipboard()


def paste(text: str, press_paste) -> bool:
    """Put `text` on the clipboard, call press_paste() (ctrl+v), then restore
    what was there. False: nothing was pasted (caller should type)."""
    ok, previous = read_text()
    if not ok or not write_text(text):
        return False
    try:
        press_paste()
        time.sleep(SETTLE_S)
    finally:
        write_text(previous)
    return True
