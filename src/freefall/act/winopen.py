"""`open "Name"` on Windows: an app from the Start menu, a known folder or a
web or mail link, started directly instead of typing into Start and pressing
Enter. Plain names only: nothing here runs a path or a command line, and the
shells and system tools below are never opened this way."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from ..open_links import SCHEME, link_error

# Opened by their Windows name; more are found in the Start menu.
BUILT_IN = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
    "file explorer": "explorer.exe",
    "explorer": "explorer.exe",
    "snipping tool": "snippingtool.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
}
FOLDERS = ("Downloads", "Documents", "Desktop", "Pictures", "Music", "Videos")
# A shell or admin tool lets the next typed line run anything: never opened by name.
REFUSED = re.compile(
    r"\b(cmd|command prompt|powershell|pwsh|terminal|wsl|bash|ubuntu|debian|kali|opensuse|alpine|fedora|"
    r"regedit|registry|run|mmc|services|group policy|task scheduler|computer management|windows security|"
    r"defender|event viewer|remote desktop|system configuration|device manager|disk management)\b",
    re.I,
)
# Programs that are shells or admin tools, whatever their shortcut is called
# (a shortcut or Store entry can have a name in any language).
REFUSED_PROGRAMS = frozenset(
    "cmd powershell powershell_ise pwsh wsl wslg bash wt conhost mmc regedit regedt32 mstsc msconfig eventvwr "
    "diskmgmt devmgmt perfmon secpol taskschd compmgmt services gpedit mshta wscript cscript rundll32 "
    "ubuntu debian kali opensuse".split()
)
MAX_SHORTCUTS = 5000
ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code"}
# A Store app is `PackageFamily!App`, a classic one `{GUID}\\name.exe`; nothing with a path.
STORE_APP_ID = re.compile(r"[\w.\-]+![\w.\-]+|\{[0-9A-Fa-f\-]{36}\}\\[\w.\-]+\.exe")


def refused_program(target: str | None) -> bool:
    if not target:
        return False
    base = target.replace("/", "\\").rsplit("\\", 1)[-1].lower()
    return base.removesuffix(".exe") in REFUSED_PROGRAMS


def shortcut_target(path: Path) -> str | None:
    """Where a .lnk points (its LinkInfo local path), None if it cannot be read."""
    try:
        data = path.read_bytes()[:65536]
        u32 = lambda b, at: int.from_bytes(b[at : at + 4], "little")  # noqa: E731
        if len(data) < 76 or u32(data, 0) != 0x4C:
            return None
        flags, pos = u32(data, 20), 76
        if flags & 1:  # a target ID list comes first
            pos += 2 + int.from_bytes(data[pos : pos + 2], "little")
        if not flags & 2 or pos >= len(data):
            return None
        info = data[pos:]
        if not u32(info, 8) & 1:
            return None
        start = u32(info, 16)
        return info[start : info.index(b"\0", start)].decode("mbcs", "replace") or None
    except (OSError, ValueError):
        return None


def _start_menus() -> list[Path]:
    roots = [os.environ.get("APPDATA"), os.environ.get("ProgramData")]
    return [Path(r) / "Microsoft/Windows/Start Menu/Programs" for r in roots if r]


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _rank(wanted: str, stem: str) -> int | None:
    """0 exact, 1 every word of the request is a word of the name, 2 it only
    starts or contains it. Shorter names win within a rank."""
    if stem == wanted:
        return 0
    if set(wanted.split()) <= set(stem.split()):
        return 1
    return 2 if stem.startswith(wanted) or wanted in stem else None


def find_shortcut(name: str, menus: list[Path] | None = None) -> Path | None:
    """The Start menu shortcut that best matches `name`: exact name first,
    then one that starts with it, then one that contains it (shortest wins)."""
    wanted = _norm(ALIASES.get(_norm(name), name))
    if not wanted:
        return None
    best: tuple[tuple[int, int], Path] | None = None
    for menu in menus if menus is not None else _start_menus():
        seen = 0
        for path in menu.rglob("*.lnk") if menu.exists() else ():
            seen += 1
            if seen > MAX_SHORTCUTS:
                break
            stem = _norm(path.stem)
            rank = _rank(wanted, stem)
            if rank is None or REFUSED.search(stem) or re.search(r"\b(uninstall|readme|help|website)\b", stem):
                continue
            if best is None or (rank, len(stem)) < best[0]:
                best = ((rank, len(stem)), path)
    # The chosen shortcut's own target is checked, so a harmless or foreign name cannot start a shell.
    return None if best is None or refused_program(shortcut_target(best[1])) else best[1]


def find_store_app(name: str) -> tuple[str, str] | None:
    """A Microsoft Store app (no .lnk file) from `Get-StartApps`: (shell target, name)."""
    import json
    import subprocess

    try:
        done = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        apps = json.loads(done.stdout or "[]")
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    wanted = _norm(ALIASES.get(_norm(name), name))
    best = None
    for app in apps if isinstance(apps, list) else [apps]:
        if not isinstance(app, dict):
            continue
        title, app_id = str(app.get("Name", "")), str(app.get("AppID", ""))
        stem = _norm(title)
        if not wanted or not STORE_APP_ID.fullmatch(app_id) or REFUSED.search(stem) or refused_program(app_id):
            continue
        rank = _rank(wanted, stem)
        if rank is not None and (best is None or (rank, len(stem)) < best[0]):
            best = ((rank, len(stem)), "shell:AppsFolder\\" + app_id, title)
    return (best[1], best[2]) if best else None


def resolve(text: str, menus: list[Path] | None = None) -> tuple[str, str] | str:
    """(what to start, the name to report) or a sentence saying why not."""
    text = text.strip()
    if SCHEME.match(text):
        if error := link_error(text):  # only http, https and mailto; never file:, a drive path or a handler
            return error
        return text, text
    name = _norm(text)
    if REFUSED.search(name):
        return f'"{text}" is a shell or admin tool: it is not opened by name'
    for folder in FOLDERS:
        if name == folder.lower():
            path = Path.home() / folder
            if path.is_dir():
                return str(path), folder
    if name in BUILT_IN:
        return BUILT_IN[name], name
    shortcut = find_shortcut(text, menus)
    if shortcut is not None:
        return str(shortcut), shortcut.stem
    if menus is None and (store := find_store_app(text)) is not None:
        return store
    return f'no app or folder named "{text}" was found in the Start menu'


def open_target(text: str) -> str:
    """Start it; returns the name opened. Raises OSError with the reason."""
    if sys.platform != "win32":
        raise OSError("open by name is Windows only")
    found = resolve(text)
    if isinstance(found, str):
        raise OSError(found)
    target, name = found
    if not SCHEME.match(target) and not Path(target).is_dir():
        # Already running: switch to it. Starting it again opened a new
        # Notepad on every turn while the model waited to see the first.
        hwnd = find_open_window(app_exes(target), name)
        if hwnd and _activate(hwnd):
            return f"{name} (was already open: switched to it)"
    os.startfile(target)  # noqa: S606 - a Start menu entry, a known folder or a checked link
    return name


# Built-ins whose window belongs to another program.
WINDOW_EXES = {"calc.exe": {"calculatorapp.exe"}, "ms-settings:": {"systemsettings.exe"}}


def app_exes(target: str) -> set[str]:
    """Program names whose windows count as this app already being open."""
    low = target.lower()
    if low.endswith(".lnk"):
        found = shortcut_target(Path(target))
        low = found.lower() if found else ""
    base = low.replace("/", "\\").rsplit("\\", 1)[-1]
    if low.startswith("shell:appsfolder") or not base:
        return set()
    return {base} | WINDOW_EXES.get(base, set())


def window_matches(exe: str, title: str, exes: set[str], name: str) -> bool:
    """True when a window (its program and title) is the app being opened."""
    if exe.lower() in exes:
        return True
    want = _norm(name)
    have = _norm(title)
    # "Untitled - Notepad", "Claude", "Inbox - Outlook": the app name is the
    # whole title or its last part.
    return bool(want) and (have == want or have.endswith(" " + want) and " - " in title)


def find_open_window(exes: set[str], name: str) -> int | None:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    dwmapi = ctypes.WinDLL("dwmapi")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    found: list[int] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def exe_of(hwnd) -> str:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel32.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return ""
        try:
            buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
            ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            return buf.value.rsplit("\\", 1)[-1] if ok else ""
        finally:
            kernel32.CloseHandle(handle)

    def visit(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):  # GW_OWNER: dialogs and popups
            return True
        cloaked = wintypes.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        title = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, title, length + 1)
        if window_matches(exe_of(hwnd), title.value, exes, name):
            found.append(hwnd)
            return False
        return True

    user32.EnumWindows(proc(visit), 0)
    return found[0] if found else None


def _activate(hwnd: int) -> bool:
    from .focus import WindowsFrontApp

    return WindowsFrontApp().activate(hwnd)
