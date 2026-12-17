"""Crayon: the floating window (Qt).

A frameless, rounded, always-on-top panel with a voice orb, a conversation
feed and a typing switch. The engine work (speech, runs, approvals,
conversation memory) is shared with freefall_float.py; this file is only the
window. While a run is on the window never takes focus, so clicking it never
pulls the keyboard away from the app Crayon is working in.
"""

from __future__ import annotations

import ctypes
import json
import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, Qt, QTimer, Property, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QCursor,
    QFont,
    QGuiApplication,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

import freefall_float as ff

NATIVE = sys.platform == "win32"
FONT = "Segoe UI Variable Text"
DISPLAY = "Segoe UI Variable Display"
# Crayon colours: the wordmark, the orb and the accents.
VIOLET, PINK, AMBER, SKY = QColor("#8b5cf6"), QColor("#ec4899"), QColor("#f59e0b"), QColor("#38bdf8")
GREEN, RED = QColor("#34d399"), QColor("#f87171")
TEXT, MUTED, FAINT = "#f4f4f7", "#9a9aa8", "#5d5d6b"
CARD_TOP, CARD_BOTTOM = QColor(24, 24, 32, 246), QColor(14, 14, 20, 246)
CALLED_S = 8.0  # after "Crayon" alone, the next words are the request
WM_MOUSEACTIVATE, MA_NOACTIVATE = 0x21, 3
GWL_EXSTYLE, WS_EX_NOACTIVATE = -20, 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11
STYLE = f"""
QWidget {{ color: {TEXT}; font-family: '{FONT}'; font-size: 10pt; background: transparent; }}
QLineEdit {{
    background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.10);
    border-radius: 14px; padding: 9px 14px; selection-background-color: #8b5cf6;
}}
QLineEdit:focus {{ border: 1px solid rgba(139,92,246,0.85); background: rgba(255,255,255,0.08); }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ width: 6px; background: transparent; margin: 4px 0; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.14); border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""


def gradient_pen_brush(rect: QRectF) -> QLinearGradient:
    g = QLinearGradient(rect.topLeft(), rect.topRight())
    g.setColorAt(0.0, VIOLET)
    g.setColorAt(0.5, PINK)
    g.setColorAt(1.0, AMBER)
    return g


# --------------------------------------------------------------------- widgets
class Wordmark(QWidget):
    """"Crayon" in the crayon gradient, with a small coloured mark."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.font_ = QFont(DISPLAY, 15, QFont.Weight.DemiBold)
        self.setFixedSize(132, 30)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        mark = QRectF(2, 7, 16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(gradient_pen_brush(mark)))
        path = QPainterPath()
        path.addRoundedRect(mark, 5, 5)
        p.drawPath(path)
        p.setBrush(QColor(255, 255, 255, 200))
        p.drawEllipse(QRectF(7, 12, 6, 6))
        p.setFont(self.font_)
        text = QPainterPath()
        text.addText(QPointF(26, 22), self.font_, ff.APP_NAME)
        p.setBrush(QBrush(gradient_pen_brush(QRectF(26, 0, 100, 30))))
        p.drawPath(text)


class IconButton(QAbstractButton):
    """A round, quiet title-bar button: minimise, close, stop."""

    def __init__(self, glyph: str, tip: str, danger: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.glyph, self.danger, self.hover = glyph, danger, False
        self.setToolTip(tip)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, _e) -> None:
        self.hover = True
        self.update()

    def leaveEvent(self, _e) -> None:
        self.hover = False
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(248, 113, 113, 60) if self.danger else QColor(255, 255, 255, 22))
            p.drawEllipse(QRectF(1, 1, 26, 26))
        pen = QPen(QColor(TEXT if self.hover else MUTED), 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        c = 14
        if self.glyph == "min":
            p.drawLine(QPointF(c - 5, c), QPointF(c + 5, c))
        elif self.glyph == "close":
            p.drawLine(QPointF(c - 4.5, c - 4.5), QPointF(c + 4.5, c + 4.5))
            p.drawLine(QPointF(c + 4.5, c - 4.5), QPointF(c - 4.5, c + 4.5))
        elif self.glyph == "stop":
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(RED)
            p.drawRoundedRect(QRectF(c - 5, c - 5, 10, 10), 2.5, 2.5)


class Switch(QAbstractButton):
    """An animated on/off switch."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._pos = 0.0
        self.anim = QPropertyAnimation(self, b"knob", self)
        self.anim.setDuration(180)
        self.anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def _animate(self, on: bool) -> None:
        self.anim.stop()
        self.anim.setEndValue(1.0 if on else 0.0)
        self.anim.start()

    def get_knob(self) -> float:
        return self._pos

    def set_knob(self, value: float) -> None:
        self._pos = value
        self.update()

    knob = Property(float, get_knob, set_knob)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(0.5, 0.5, 39, 21)
        p.setPen(Qt.PenStyle.NoPen)
        if self._pos > 0:
            g = gradient_pen_brush(track)
            p.setOpacity(self._pos)
            p.setBrush(QBrush(g))
            p.drawRoundedRect(track, 10.5, 10.5)
            p.setOpacity(1.0)
        if self._pos < 1:
            p.setOpacity(1 - self._pos)
            p.setBrush(QColor(255, 255, 255, 30))
            p.drawRoundedRect(track, 10.5, 10.5)
            p.setOpacity(1.0)
        x = 3 + self._pos * 18
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, 3, 16, 16))


class Chip(QPushButton):
    """A small rounded setting button in the footer."""

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_on(False)

    def set_on(self, on: bool, colour: str = "rgba(52,211,153,0.16)", border: str = "rgba(52,211,153,0.55)") -> None:
        bg, line = (colour, border) if on else ("rgba(255,255,255,0.05)", "rgba(255,255,255,0.10)")
        self.setStyleSheet(
            f"QPushButton {{ background: {bg}; border: 1px solid {line}; border-radius: 11px;"
            f" padding: 3px 10px; font-size: 8.5pt; color: {TEXT}; }}"
            "QPushButton:hover { background: rgba(255,255,255,0.11); }"
        )


class GradientButton(QPushButton):
    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedHeight(40)
        self.setMinimumWidth(70)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(gradient_pen_brush(r)))
        p.setOpacity(0.92 if self.underMouse() else 1.0)
        p.drawRoundedRect(r, 14, 14)
        p.setOpacity(1.0)
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont(FONT, 10, QFont.Weight.DemiBold))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())


class Orb(QWidget):
    """The voice orb. Breathes when idle, follows the mic while listening,
    swirls while working, glows amber when it needs an answer. A click
    turns listening on or off, or stops a run."""

    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = "idle"  # idle | listening | working | asking | off
        self.level, self.shown_level, self.phase = 0.0, 0.0, 0.0
        self.setMinimumHeight(150)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(16)

    def _tick(self) -> None:
        self.phase += 0.016
        self.shown_level += (self.level - self.shown_level) * 0.25
        self.level *= 0.92
        self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def colours(self) -> tuple[QColor, QColor]:
        return {
            "listening": (VIOLET, PINK),
            "working": (PINK, AMBER),
            "asking": (AMBER, QColor("#fb7185")),
            "off": (QColor("#3f3f4a"), QColor("#2a2a33")),
        }.get(self.state, (QColor("#6d5bd0"), QColor("#a855f7")))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        a, b = self.colours()
        breathe = 0.5 + 0.5 * math.sin(self.phase * 2.2)
        base = 40 + (self.shown_level * 0.22 if self.state == "listening" else breathe * 3)
        # glow
        for i, alpha in ((3, 18), (2, 30), (1, 46)):
            glow = QRadialGradient(c, base + 14 * i)
            col = QColor(b)
            col.setAlpha(alpha if self.state != "off" else 8)
            glow.setColorAt(0.55, col)
            glow.setColorAt(1.0, QColor(0, 0, 0, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(glow))
            p.drawEllipse(c, base + 14 * i, base + 14 * i)
        # body
        if self.state == "working":
            body = QConicalGradient(c, -self.phase * 160)
            body.setColorAt(0.0, VIOLET)
            body.setColorAt(0.33, PINK)
            body.setColorAt(0.66, AMBER)
            body.setColorAt(1.0, VIOLET)
        else:
            body = QRadialGradient(QPointF(c.x() - base * 0.35, c.y() - base * 0.4), base * 1.6)
            body.setColorAt(0.0, a.lighter(135))
            body.setColorAt(0.6, a)
            body.setColorAt(1.0, b)
        p.setBrush(QBrush(body))
        p.drawEllipse(c, base, base)
        # sheen
        sheen = QRadialGradient(QPointF(c.x() - base * 0.3, c.y() - base * 0.45), base * 0.9)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 90))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(sheen))
        p.drawEllipse(c, base, base)
        # glyph: a stop square while working, a mic otherwise
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        if self.state in ("working", "asking"):
            p.drawRoundedRect(QRectF(c.x() - 9, c.y() - 9, 18, 18), 4, 4)
        else:
            p.drawRoundedRect(QRectF(c.x() - 6, c.y() - 14, 12, 19), 6, 6)
            pen = QPen(QColor(255, 255, 255, 235), 2.2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawArc(QRectF(c.x() - 10, c.y() - 8, 20, 18), 200 * 16, 140 * 16)
            p.drawLine(QPointF(c.x(), c.y() + 10), QPointF(c.x(), c.y() + 15))
            if self.state == "off":
                p.setPen(QPen(QColor(255, 255, 255, 220), 2.4))
                p.drawLine(QPointF(c.x() - 13, c.y() - 13), QPointF(c.x() + 13, c.y() + 13))


class Bubble(QFrame):
    """One line of the conversation: you (right), Crayon (left), or a note."""

    clicked = Signal()

    def __init__(self, text: str, who: str, parent=None) -> None:
        super().__init__(parent)
        self.who = who
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        label = self.label = QLabel(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setMaximumWidth(300)
        styles = {
            "you": "background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 rgba(139,92,246,0.95),"
            " stop:1 rgba(236,72,153,0.95)); color: white; border-radius: 14px; padding: 7px 12px;",
            "crayon": "background: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.07);"
            " border-radius: 14px; padding: 7px 12px;",
            "good": "background: rgba(52,211,153,0.12); border: 1px solid rgba(52,211,153,0.35);"
            " border-radius: 14px; padding: 7px 12px;",
            "bad": "background: rgba(248,113,113,0.12); border: 1px solid rgba(248,113,113,0.35);"
            " border-radius: 14px; padding: 7px 12px;",
            "heard": "background: transparent; border: 1px dashed rgba(255,255,255,0.22);"
            f" border-radius: 14px; padding: 6px 12px; color: {MUTED};",
            "note": f"color: {FAINT}; font-size: 8.5pt; padding: 2px 4px;",
        }
        label.setStyleSheet(styles.get(who, styles["crayon"]))
        if who != "note":
            # Word-wrapped labels shrink to their narrowest; give short lines
            # their natural width and long ones the full bubble width.
            natural = label.fontMetrics().horizontalAdvance(text) + 30
            label.setMinimumWidth(min(natural, 290))
        if who == "you":
            row.addStretch(1)
            row.addWidget(label)
        elif who == "note":
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setMaximumWidth(16777215)
            row.addWidget(label, 1)
        else:
            row.addWidget(label)
            row.addStretch(1)
        if who == "heard":
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)

    def mouseReleaseEvent(self, event) -> None:
        if self.who == "heard" and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()


class Overlay(QWidget):
    """A click-through layer over every screen: a soft border while Crayon
    works and a ripple where it clicks. Hidden from screen captures."""

    LINGER_S = 1.6

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.ripples: list[tuple[float, float, float, str]] = []
        self.active_until = 0.0
        self.running = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.fit()

    def fit(self) -> None:
        area = QRectF()
        for screen in QGuiApplication.screens():
            area = area.united(QRectF(screen.geometry()))
        self.setGeometry(area.toRect())

    def set_running(self, on: bool) -> None:
        self.running = on
        if on:
            self.fit()
            self.show()
            exclude_from_capture(self)
            self.timer.start(16)
        self.active_until = time.monotonic() + self.LINGER_S

    def pointer(self, kind: str, x: float, y: float) -> None:
        ratio = QGuiApplication.primaryScreen().devicePixelRatio() or 1.0
        local = self.mapFromGlobal(QPointF(x / ratio, y / ratio).toPoint())
        if kind in ("mouse_down", "mouse_up", "click"):
            self.ripples.append((local.x(), local.y(), time.monotonic(), kind))
        self.active_until = time.monotonic() + self.LINGER_S

    def _tick(self) -> None:
        now = time.monotonic()
        self.ripples = [r for r in self.ripples if now - r[2] < 0.7]
        if not self.running and now > self.active_until and not self.ripples:
            self.timer.stop()
            self.hide()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.monotonic()
        fade = 1.0 if self.running else max(0.0, (self.active_until - now) / self.LINGER_S)
        if fade > 0:
            pulse = 0.6 + 0.4 * math.sin(now * 3)
            for screen in QGuiApplication.screens():
                r = QRectF(self.mapFromGlobal(screen.geometry().topLeft()), QRectF(screen.geometry()).size())
                for width, alpha in ((14, 26), (7, 60), (3, 170)):
                    pen = QPen(QBrush(gradient_pen_brush(r)), width)
                    p.setOpacity(fade * pulse * alpha / 255)
                    p.setPen(pen)
                    p.drawRoundedRect(r.adjusted(width / 2, width / 2, -width / 2, -width / 2), 12, 12)
        p.setOpacity(1.0)
        for x, y, t, kind in self.ripples:
            k = (now - t) / 0.7
            colour = QColor(PINK if kind == "mouse_down" else VIOLET)
            colour.setAlphaF(max(0.0, 1 - k))
            p.setPen(QPen(colour, 3))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), 8 + 30 * k, 8 + 30 * k)


def elevated() -> bool:
    if not NATIVE:
        return False
    try:
        from freefall.act.winadmin import we_are_elevated

        return we_are_elevated()
    except Exception:
        return False


def exclude_from_capture(widget: QWidget) -> None:
    """Keep our windows out of the screenshots the model sees."""
    if not NATIVE or os.environ.get("FREEFALL_FLOAT_CAPTURABLE") or QGuiApplication.platformName() != "windows":
        return
    user32 = ctypes.WinDLL("user32")
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity(int(widget.winId()), WDA_EXCLUDEFROMCAPTURE)


# ---------------------------------------------------------------------- window
class Crayon(QWidget):
    """The floating window and everything it starts: the listener and runs."""

    EXPANDED = (400, 600)
    COMPACT = (330, 92)

    def __init__(
        self, make_command=ff.command, listening: bool = True, overlay: bool = True, make_complex=ff.complex_command
    ) -> None:
        super().__init__(
            None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.make_command, self.make_complex = make_command, make_complex
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(ff.APP_NAME)
        icon = Path(getattr(sys, "_MEIPASS", ff.ROOT / "packaging")) / "freefall.ico"
        if icon.exists():
            self.setWindowIcon(QIcon(str(icon)))
        self.setStyleSheet(STYLE)

        self.proc: subprocess.Popen | None = None
        self.listener: subprocess.Popen | None = None
        self.events: queue.Queue = queue.Queue()
        self.conversation = ff.Conversation()
        self.waiting = False
        self.failures = 0
        self.queued: str | None = None
        self.called_at = -CALLED_S
        self.missed_at = -ff.MISS_EVERY_S
        self.passive = False
        self.compact = False
        self.drag_from = None
        self.before = 0  # the window in front before ours
        self.mic_name, self.sound_at = "", 0.0
        settings = ff.load_settings()
        self.speed = settings.get("speed", "fast")
        self.model = settings.get("model", ff.MODELS[0][0])
        if self.model not in dict(ff.MODELS):
            self.model = ff.MODELS[0][0]

        self.build()
        w, h = self.EXPANDED
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(w, h)
        self.move(screen.right() - w - 16, screen.bottom() - h - 16)

        self.overlay = Overlay() if overlay else None
        self.poll = QTimer(self)
        self.poll.timeout.connect(self.tick)
        self.poll.start(30)
        threading.Thread(target=self.watch_hotkey, daemon=True).start()
        if listening:
            self.toggle_listening()
        else:
            self.set_state()

    # ------------------------------------------------------------------ build
    def build(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        self.card = QFrame(self)
        self.card.setObjectName("card")
        shadow = QGraphicsDropShadowEffect(self.card)
        shadow.setBlurRadius(36)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 170))
        self.card.setGraphicsEffect(shadow)
        outer.addWidget(self.card)
        self.card.paintEvent = self.paint_card  # type: ignore[method-assign]

        box = QVBoxLayout(self.card)
        box.setContentsMargins(18, 14, 18, 16)
        box.setSpacing(10)

        header = self.header = QHBoxLayout()
        header.setSpacing(6)
        self.wordmark = Wordmark()
        self.wordmark.setCursor(Qt.CursorShape.PointingHandCursor)
        self.wordmark.setToolTip("Other names I answer to: click to add how your speech comes out")
        self.wordmark.mousePressEvent = lambda event: self.edit_names()
        header.addWidget(self.wordmark)
        self.status = QLabel("Ready")
        self.admin = elevated()
        self.status.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        header.addWidget(self.status, 1, Qt.AlignmentFlag.AlignVCenter)
        self.stop_button = IconButton("stop", "Stop (Esc twice also stops)", danger=True)
        self.stop_button.clicked.connect(self.stop_clicked)
        self.stop_button.hide()
        header.addWidget(self.stop_button)
        self.min_button = IconButton("min", "Make small")
        self.min_button.clicked.connect(self.toggle_compact)
        header.addWidget(self.min_button)
        close = IconButton("close", "Close Crayon", danger=True)
        close.clicked.connect(self.close)
        header.addWidget(close)
        box.addLayout(header)

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        box.addWidget(self.body, 1)

        self.orb = Orb()
        self.orb.clicked.connect(self.orb_clicked)
        body.addWidget(self.orb)
        self.caption = QLabel("")
        self.caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.caption.setWordWrap(True)
        self.caption.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        body.addWidget(self.caption)

        self.feed_area = QScrollArea()
        self.feed_area.setWidgetResizable(True)
        self.feed_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        self.feed = QVBoxLayout(holder)
        self.feed.setContentsMargins(0, 4, 4, 4)
        self.feed.setSpacing(8)
        self.feed.addStretch(1)
        self.feed_area.setWidget(holder)
        self.feed_area.verticalScrollBar().rangeChanged.connect(
            lambda _lo, hi: self.feed_area.verticalScrollBar().setValue(hi)
        )
        body.addWidget(self.feed_area, 1)

        self.ask = QFrame()
        self.ask.setStyleSheet(
            "QFrame { background: rgba(245,158,11,0.10); border: 1px solid rgba(245,158,11,0.40); border-radius: 14px; }"
        )
        ask = QVBoxLayout(self.ask)
        ask.setContentsMargins(12, 10, 12, 10)
        self.question = QLabel("")
        self.question.setWordWrap(True)
        self.question.setStyleSheet("border: none; background: transparent; color: #fcd34d;")
        ask.addWidget(self.question)
        buttons = QHBoxLayout()
        self.approve = Chip("Approve")
        self.approve.set_on(True)
        self.approve.clicked.connect(lambda: self.answer(True))
        self.deny = Chip("Deny")
        self.deny.set_on(True, "rgba(248,113,113,0.16)", "rgba(248,113,113,0.55)")
        self.deny.clicked.connect(lambda: self.answer(False))
        buttons.addWidget(self.approve)
        buttons.addWidget(self.deny)
        ask.addLayout(buttons)
        self.ask.hide()
        body.addWidget(self.ask)

        self.input_row = QWidget()
        row = QHBoxLayout(self.input_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.entry = QLineEdit()
        self.entry.setPlaceholderText(f"Tell {ff.APP_NAME} what to do...")
        self.entry.returnPressed.connect(self.run_typed)
        row.addWidget(self.entry, 1)
        self.run_button = GradientButton("Run")
        self.run_button.clicked.connect(self.run_typed)
        row.addWidget(self.run_button)
        self.input_row.hide()
        body.addWidget(self.input_row)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.type_switch = Switch()
        self.type_switch.toggled.connect(self.show_typing)
        footer.addWidget(self.type_switch)
        type_label = QLabel("Type")
        type_label.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        footer.addWidget(type_label)
        footer.addSpacing(8)
        self.complex_switch = Switch()
        self.complex_switch.setToolTip(
            "Complex: multi-step jobs across apps (\"open VS Code and create a todo list project\"). "
            "Reads each app's controls; slower and costs more per request."
        )
        self.complex_switch.setChecked(bool(ff.load_settings().get("complex", False)))
        self.complex_switch.toggled.connect(self.set_complex)
        footer.addWidget(self.complex_switch)
        complex_label = QLabel("Complex")
        complex_label.setStyleSheet(f"color: {MUTED}; font-size: 9pt;")
        footer.addWidget(complex_label)
        footer.addStretch(1)
        self.mic_chip = Chip("Mic off")
        self.mic_chip.clicked.connect(self.toggle_listening)
        footer.addWidget(self.mic_chip)
        self.model_chip = Chip(self.model)
        self.model_chip.setToolTip("Haiku: fast and cheap. Sonnet: better at tricky requests, about 3x the cost.")
        self.model_chip.clicked.connect(self.next_model)
        footer.addWidget(self.model_chip)
        self.speed_chip = Chip(f"Cursor {self.speed}")
        self.speed_chip.setToolTip("How fast the pointer moves when Crayon clicks")
        self.speed_chip.clicked.connect(self.next_speed)
        footer.addWidget(self.speed_chip)
        self.footer = QWidget()
        self.footer.setLayout(footer)
        box.addWidget(self.footer)

        self.say(f'Hi, I\'m {ff.APP_NAME}. Say "{ff.APP_NAME}, open Notepad", or switch on Type to write.', "crayon")

    def paint_card(self, _event) -> None:
        p = QPainter(self.card)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.card.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, CARD_TOP)
        g.setColorAt(1, CARD_BOTTOM)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(r, 24, 24)
        # a thin crayon line along the top edge
        line = QRectF(r.left() + 40, r.top() + 0.5, r.width() - 80, 1.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setOpacity(0.75)
        p.setBrush(QBrush(gradient_pen_brush(line)))
        p.drawRoundedRect(line, 1, 1)

    # ----------------------------------------------------------- native bits
    def showEvent(self, event) -> None:
        super().showEvent(event)
        exclude_from_capture(self)

    def hwnd(self) -> int:
        return int(self.winId())

    def nativeEvent(self, event_type, message):
        # Qt activates the window on click: answer WM_MOUSEACTIVATE ourselves
        # while a run is on, so the app Crayon works in keeps the keyboard.
        if self.passive and NATIVE and event_type == b"windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_MOUSEACTIVATE:
                return True, MA_NOACTIVATE
        return super().nativeEvent(event_type, message)

    def takes_focus(self, on: bool) -> None:
        self.passive = not on
        if not NATIVE or QGuiApplication.platformName() != "windows":
            return
        user32 = ctypes.WinDLL("user32")
        user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        style = user32.GetWindowLongPtrW(self.hwnd(), GWL_EXSTYLE)
        style = style & ~WS_EX_NOACTIVATE if on else style | WS_EX_NOACTIVATE
        user32.SetWindowLongPtrW(self.hwnd(), GWL_EXSTYLE, style)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_from = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            if self.compact and event.position().y() < self.height():
                self.press_at = event.globalPosition().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self.drag_from is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_from)

    def mouseReleaseEvent(self, event) -> None:
        if self.compact and getattr(self, "press_at", None) is not None:
            moved = (event.globalPosition().toPoint() - self.press_at).manhattanLength()
            if moved < 4:
                self.toggle_compact()
        self.drag_from, self.press_at = None, None

    # ----------------------------------------------------------------- feed
    def say(self, text: str, who: str = "crayon", on_click=None) -> Bubble:
        bubble = Bubble(text.strip(), who)
        if on_click is not None:
            bubble.clicked.connect(on_click)
        self.feed.addWidget(bubble)
        while self.feed.count() > 61:  # keep the last 60 lines
            item = self.feed.takeAt(1)
            if item.widget():
                item.widget().deleteLater()
        return bubble

    def feed_texts(self) -> list[tuple[str, str]]:
        out = []
        for i in range(self.feed.count()):
            w = self.feed.itemAt(i).widget()
            if isinstance(w, Bubble):
                out.append((w.who, w.label.text()))
        return out

    def show_line(self, line: str) -> None:
        line = re.sub(r"^\s*\[\s*[\d.]+\]\s*", "", line).strip()
        line = re.sub(r"^cmd [\d.]+\s+", "", line)
        if not line or line.startswith("task:"):
            return
        if m := ff.SAID.match(line):
            if m.group(1) in ("say", "answer"):
                self.say(m.group(2).replace('\\"', '"').replace("\\n", "\n"), "crayon")
            return
        if line.startswith("step "):
            step = line[5:]
            self.caption.setText(step if len(step) < 70 else step[:67] + "...")
            return
        if line.startswith("result:"):
            kind = line.split()[1] if len(line.split()) > 1 else ""
            summary = line.split(":", 2)[-1].strip()
            if kind == "done":
                self.say(summary or "Done.", "good")
            elif kind != "asked":
                self.say(f"{kind.capitalize()}: {summary}", "bad")
            return
        if re.search(r"SKIPPED|REFUSED|error|aborted|stuck", line):
            self.say(line, "bad")
        elif re.match(r"(open|click|double|type|press|scroll|drag)\b", line):
            self.caption.setText(line if len(line) < 70 else line[:67] + "...")

    # ----------------------------------------------------------------- state
    def set_state(self) -> None:
        if self.waiting:
            state, status = "asking", "Needs your OK"
        elif self.proc:
            state, status = "working", "Working..."
        elif self.listener:
            state, status = "listening", "Listening"
        else:
            state, status = "off", "Mic off"
        if self.admin:
            status += " · Admin"
        self.orb.state = state
        self.status.setText(status)
        self.stop_button.setVisible(bool(self.proc))
        self.mic_chip.setText("Mic on" if self.listener else "Mic off")
        self.mic_chip.set_on(bool(self.listener))
        if not self.proc:
            self.caption.setText(
                f'Say "{ff.APP_NAME}, ..." or just tell me what to do' if self.listener else "Click the orb to listen"
            )

    def show_level(self, value: int) -> None:
        if not self.listener:
            return
        self.orb.level = max(self.orb.level, float(value))
        now = time.monotonic()
        if value >= 25:
            self.sound_at = now
        if not self.proc:
            if now - self.sound_at > 8:
                self.caption.setText(f"No sound from {self.mic_name or 'the microphone'}. Is it muted?")
            elif self.caption.text().startswith("No sound"):
                self.set_state()

    # ------------------------------------------------------------- controls
    def orb_clicked(self) -> None:
        if self.proc:
            self.stop_clicked()
        else:
            self.toggle_listening()

    def stop_clicked(self) -> None:
        self.queued = None
        self.stop()

    def show_typing(self, on: bool) -> None:
        self.input_row.setVisible(on)
        if on:
            self.takes_focus(True)
            self.activateWindow()
            self.entry.setFocus()

    def set_complex(self, on: bool) -> None:
        self.save(complex=on)
        self.say(
            "Complex mode on: I'll plan whole jobs across apps and use each app's controls. Slower, and best with Sonnet."
            if on
            else "Complex mode off: quick single tasks.",
            "note",
        )

    def toggle_compact(self) -> None:
        self.compact = not self.compact
        for widget in (self.body, self.footer):
            widget.setVisible(not self.compact)
        self.min_button.setToolTip("Make big" if self.compact else "Make small")
        right, bottom = self.geometry().right(), self.geometry().bottom()
        w, h = self.COMPACT if self.compact else self.EXPANDED
        self.setFixedSize(w, h) if self.compact else (self.setMinimumSize(0, 0), self.setMaximumSize(16777215, 16777215))
        self.resize(w, h)
        self.move(right - w + 1, bottom - h + 1)

    def next_model(self) -> None:
        names = [name for name, _ in ff.MODELS]
        self.model = names[(names.index(self.model) + 1) % len(names)]
        self.model_chip.setText(self.model)
        self.say(
            "Sonnet: better at long or tricky requests, slower and about 3x the cost per step."
            if self.model == "Sonnet"
            else "Haiku: fast and cheap, fine for most requests.",
            "note",
        )
        self.save(model=self.model)

    def next_speed(self) -> None:
        speeds = ff.SPEEDS
        self.speed = speeds[(speeds.index(self.speed) + 1) % len(speeds)] if self.speed in speeds else "fast"
        self.speed_chip.setText(f"Cursor {self.speed}")
        self.save(speed=self.speed)

    def edit_names(self, ask=None) -> None:
        """Extra spellings of the name, for accents the sound match misses."""
        current = ", ".join(ff.load_settings().get(ff.EXTRA_NAMES_KEY) or [])
        if ask is None:
            from PySide6.QtWidgets import QInputDialog

            def ask(text):
                value, ok = QInputDialog.getText(
                    self, ff.APP_NAME,
                    f"I already answer to {ff.APP_NAME}, Creon, Kryon, Cry on and other sound-alikes.\n"
                    "If your speech still comes out differently, add those spellings (commas between):",
                    text=text,
                )
                return value if ok else None

        value = ask(current)
        if value is None:
            return
        names = [n.strip() for n in value.split(",") if n.strip() and ff.sound(n)]
        self.save(**{ff.EXTRA_NAMES_KEY: names})
        self.say(
            f"I'll also answer to: {', '.join(names)}." if names else "Back to the usual sound-alikes only.", "note"
        )

    def save(self, **values) -> None:
        try:
            ff.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
            ff.SETTINGS.write_text(json.dumps({**ff.load_settings(), **values}), encoding="utf-8")
        except OSError:
            pass

    @property
    def provider(self) -> str:
        return dict(ff.MODELS).get(self.model, ff.PROVIDER)

    # ------------------------------------------------------------ listening
    def toggle_listening(self) -> None:
        if self.listener:
            listener, self.listener = self.listener, None
            listener.kill()
            self.queued = None
        else:
            self.listener = self.spawn(ff.worker("--listen"), os.environ.copy())
            threading.Thread(target=self.hear, args=(self.listener,), daemon=True).start()
            self.caption.setText("Starting the microphone...")
        self.set_state()
        if self.listener:
            self.caption.setText("Starting the microphone...")

    def hear(self, listener: subprocess.Popen) -> None:
        for raw in listener.stdout:
            kind, _, text = raw.decode("utf-8", "replace").strip().partition("\t")
            if kind == "HEARD" and text:
                self.events.put(("heard", text))
            elif kind == "IGNORED" and text:
                self.events.put(("ignored", text))
            elif kind == "READY":
                self.events.put(("ready", text))
            elif kind == "LEVEL" and text.isdigit():
                self.events.put(("level", int(text)))
            elif kind == "ERROR":
                self.events.put(("error", f"Microphone: {text}"))

    def heard(self, text: str, judged: bool = True) -> None:
        """judged: the speech filter thought it was a request."""
        if not self.listener:
            return
        rest = ff.called_by_name(text)
        now = time.monotonic()
        if rest is None and now - self.called_at < CALLED_S:
            rest = text  # "Crayon." ... "open Notepad"
        if rest == "":
            self.called_at = now
            self.say("Yes?", "crayon")
            return
        if rest is not None:
            self.called_at = -CALLED_S
            text = rest
        elif not judged and not (self.conversation.expects_reply() or ff.SPELLED.match(text.strip())):
            # Not said to Crayon by name and did not sound like a request:
            # offer it, never act on it and never put it in the text box.
            if not self.proc and now - self.missed_at > 4:
                self.missed_at = now
                self.say(f'Heard "{text}". Tap to run it, or start with "{ff.APP_NAME}".', "heard",
                         on_click=lambda t=text: self.start(t, spoken=True))
            return
        if text.lower().strip(" .!?,") in ff.STOP_WORDS:
            self.queued = None
            self.stop()
        elif self.waiting:
            self.say(f'Heard "{text}". Use Approve or Deny.', "note")
        elif self.proc:
            self.queued = text
            self.say(f"Next: {text}", "you")
        else:
            self.start(text, spoken=True)

    # ------------------------------------------------------------------ runs
    def run_typed(self) -> None:
        task = self.entry.text().strip()
        if not task:
            return
        if self.proc:
            self.queued = task
            self.say(f"Next: {task}", "you")
        else:
            self.start(task)
        self.entry.clear()

    def spawn(self, argv: list[str], env: dict) -> subprocess.Popen:
        env["PYTHONIOENCODING"] = "utf-8"
        env["FREEFALL_PARENT"] = str(os.getpid())
        return subprocess.Popen(
            argv,
            cwd=ff.WORKDIR,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def start(self, task: str, spoken: bool = False) -> None:
        if self.proc:
            return
        if NATIVE and QGuiApplication.platformName() == "windows":
            user32 = ctypes.WinDLL("user32")
            user32.GetForegroundWindow.restype = wintypes.HWND
            user32.SetForegroundWindow.argtypes = [wintypes.HWND]
            # Give the keyboard back to the app the user came from, so a paste
            # or typing goes there and never into this window.
            if self.before and user32.GetForegroundWindow() == self.hwnd():
                user32.SetForegroundWindow(self.before)
        self.takes_focus(False)
        self.entry.clearFocus()
        self.failures = 0
        self.say(task, "you")
        full = self.conversation.task(task, spoken)
        self.conversation.begin(task)
        env = {
            **os.environ,
            "FREEFALL_CONFIRM_PANEL": str(self.hwnd()),
            "FREEFALL_CURSOR_SPEED": self.speed,
            "FREEFALL_FRESH_TASKS": "1",
        }
        if self.overlay:
            env["FREEFALL_OVERLAY"] = "1"
            self.overlay.set_running(True)
        self.admin_offered = False
        build = self.make_complex if self.complex_switch.isChecked() else self.make_command
        self.proc = self.spawn(build(full, self.provider), env)
        threading.Thread(target=self.read, args=(self.proc,), daemon=True).start()
        self.caption.setText("Working on it...")
        self.set_state()

    def read(self, proc: subprocess.Popen) -> None:
        import codecs

        output = ff.Output()
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        while chunk := proc.stdout.read1(4096):
            for event in output.feed(decode(chunk)):
                self.events.put(event)
        self.events.put(("done", proc.wait()))

    def show_prompt(self, text: str) -> None:
        self.waiting = True
        self.question.setText(f"Allow this? {text}")
        self.ask.show()
        self.set_state()
        if self.failures >= ff.FAILURES_BEFORE_ASKING:
            QApplication.beep()

    def answer(self, yes: bool) -> None:
        if not self.waiting or not self.proc:
            return
        self.waiting = False
        self.ask.hide()
        try:
            self.proc.stdin.write(b"y\n" if yes else b"n\n")
            self.proc.stdin.flush()
        except OSError:
            pass
        self.set_state()

    def stop(self) -> None:
        """Esc twice: Freefall's own kill switch (it releases held keys)."""
        proc = self.proc
        if not proc:
            return
        self.status.setText("Stopping...")
        if NATIVE:
            user32 = ctypes.WinDLL("user32")
            for _ in range(2):
                user32.keybd_event(ff.VK_ESCAPE, 0, 0, 0)
                user32.keybd_event(ff.VK_ESCAPE, 0, ff.KEYEVENTF_KEYUP, 0)
        QTimer.singleShot(2000, lambda: proc.poll() is None and proc.kill())

    def finished(self, code: int) -> None:
        self.proc = None
        self.waiting = False
        self.ask.hide()
        self.conversation.end()
        self.takes_focus(True)
        if self.overlay:
            self.overlay.set_running(False)
        if code not in (0, 1):
            self.say(f"Ended with code {code}", "bad")
        self.set_state()
        if self.queued:
            task, self.queued = self.queued, None
            self.start(task, spoken=True)

    def offer_admin(self) -> None:
        """Windows blocks input to an app that runs as administrator unless
        Crayon does too. Offer the restart once per run; Windows itself asks
        the user to allow it (Crayon never answers that prompt)."""
        if getattr(self, "admin_offered", False):
            return
        self.admin_offered = True
        self.say(
            "That app runs as administrator, so Windows blocks my clicks there. "
            "Tap here to restart me as administrator (Windows will ask you first).",
            "heard",
            on_click=self.restart_as_admin,
        )

    def restart_as_admin(self) -> None:
        if ff.restart_elevated():
            QApplication.instance().quit()
        else:
            self.say("Windows did not restart me as administrator.", "bad")

    # ----------------------------------------------------------------- loop
    def tick(self) -> None:
        if NATIVE and QGuiApplication.platformName() == "windows":
            user32 = ctypes.WinDLL("user32")
            user32.GetForegroundWindow.restype = wintypes.HWND
            front = user32.GetForegroundWindow()
            if front and front != self.hwnd():
                self.before = front
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "confirm":
                    self.show_prompt(value)
                    if self.failures < ff.FAILURES_BEFORE_ASKING:
                        self.answer(True)
                elif kind == "line" and value.startswith("OVERLAY\t"):
                    _tag, what, x, y = value.split("\t")
                    if self.overlay:
                        self.overlay.pointer(what, float(x), float(y))
                elif kind == "line":
                    if "runs as administrator" in value:
                        self.offer_admin()
                    self.conversation.note(value)
                    self.failures += bool(ff.FAILED.search(value))
                    self.show_line(value)
                elif kind == "level":
                    self.show_level(value)
                elif kind == "ready":
                    self.mic_name, self.sound_at = value, time.monotonic()
                    self.set_state()
                elif kind == "heard":
                    self.heard(value)
                elif kind == "ignored":
                    self.heard(value, judged=False)
                elif kind == "hotkey":
                    self.hotkey()
                elif kind == "note":
                    self.say(value, "note")
                elif kind == "error":
                    self.say(value, "bad")
                elif kind == "done":
                    self.finished(value)
        except queue.Empty:
            pass

    def watch_hotkey(self) -> None:
        if not NATIVE:
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        for name, modifiers, key in ff.HOTKEYS:
            if user32.RegisterHotKey(None, 1, modifiers | ff.MOD_NOREPEAT, key):
                self.events.put(("note", f"{name} shows {ff.APP_NAME} or stops a task. Esc twice stops everything."))
                break
        else:
            return
        message = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            if message.message == ff.WM_HOTKEY:
                self.events.put(("hotkey", None))

    def hotkey(self) -> None:
        if self.proc:
            self.stop_clicked()
            return
        if self.compact:
            self.toggle_compact()
        self.show()
        self.raise_()
        self.type_switch.setChecked(True)
        self.show_typing(True)

    def closeEvent(self, event) -> None:
        self.queued = None
        if isinstance(self.listener, subprocess.Popen):
            self.listener.kill()
        self.listener = None
        if self.proc:
            self.stop()
        if self.overlay:
            self.overlay.close()
        super().closeEvent(event)


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(ff.APP_NAME)
    app.setQuitOnLastWindowClosed(True)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        if not ff.ENV_FILE.exists():
            ff.ENV_FILE.write_text("ANTHROPIC_API_KEY=\n", encoding="utf-8")
        QMessageBox.information(None, ff.APP_NAME, f"Add your Anthropic API key to\n{ff.ENV_FILE}\nthen start {ff.APP_NAME} again.")
        os.startfile(ff.ENV_FILE, "edit")
        return 1
    window = Crayon()
    window.show()
    return app.exec()
