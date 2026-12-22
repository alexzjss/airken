"""A tela da prática do rosto. Cobre o monitor inteiro: é o tamanho em que se vai usar."""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from airken.catalog import BY_ID
from airken.lessons import FaceTutorial, LessonView

from . import holo, icons, theme
from .hands import draw_gesture

FRAME_MS = 16
WINDOW = (0.30, 0.40, 0.62, 0.78)  # a janela de mentira
CLIP = (0.02, 0.66, 0.24, 0.92)
KEYS = "Espaço pula   ·   Seta para a esquerda volta   ·   Esc sai"


class LessonsWindow(QWidget):
    left = Signal()

    def __init__(self, tutorial: FaceTutorial) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("airken — prática")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tutorial, self.view = tutorial, LessonView()
        self._start = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

    def tick(self) -> None:
        before, self.view = self.view, self.tutorial.view
        if self.view.index != before.index or self.view.cheer != before.cheer:
            self._start = time.monotonic()
            self.setAccessibleName(self.view.text)
        self.update()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.left.emit()
        elif event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Right):
            self.tutorial.skip()
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Backspace):
            self.tutorial.back()

    def closeEvent(self, event) -> None:
        self._timer.stop()
        super().closeEvent(event)

    # --- pintura ---

    def _box(self, box) -> QRectF:
        wide, tall = self.width(), self.height()
        x0, y0, x1, y1 = box if isinstance(box, tuple) else (box.x0, box.y0, box.x1, box.y1)
        return QRectF(QPointF(x0 * wide, y0 * tall), QPointF(x1 * wide, y1 * tall))

    def _line(self, painter: QPainter, y: float, text: str, size: float, tone: str = "") -> None:
        unit = self.height() / 100
        rect = QRectF(self.width() * 0.04, y * unit, self.width() * 0.92, size * 2 * unit)
        holo.write(painter, rect, text, size * unit, tone)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme.color(theme.BG))
        view = self.view
        if view.step is None:
            return
        count = f"{view.index + 1} de {view.total}"
        self._line(painter, 3, count, 1.8, theme.MUTED)
        text = view.text
        if view.step.steps > 1 and not view.cheer:
            text += f"  ({view.done}/{view.step.steps})"
        self._line(painter, 8, "Isso!" if view.cheer else text, 4)
        if not view.cheer:
            self._line(painter, 17, view.how, 2.3, theme.MUTED)
            self._line(painter, 23, view.note, 2.3, theme.WARN)
        self._line(painter, 94, KEYS, 1.7, theme.MUTED)
        if view.cheer:
            self._cheer(painter)
            return
        if view.step.id == "center":
            self._center(painter)
        elif view.step.items:
            for index, item in enumerate(view.step.items):
                self._button(painter, self._box(item), index == view.goal)
        else:
            self._window(painter, view)
        if view.step.id not in ("center", "move"):
            self._levels(painter, view)
        if view.step.gesture:
            draw_gesture(painter, BY_ID[view.step.gesture], self._box(CLIP),
                         time.monotonic() - self._start)  # fmt: skip
        if view.cursor is not None:
            at = QPointF(view.cursor[0] * self.width(), view.cursor[1] * self.height())
            size = self.height() * 0.016
            holo.glow(painter, at, size * 2.6, theme.ACCENT, 90)
            holo.ring(painter, at, size, theme.TEXT, 3)
            if view.level > 0:
                holo.arc(painter, size * 1.9, 90, -360 * view.level, theme.ACCENT, 5, center=at)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.TEXT))
            painter.drawEllipse(at, 3, 3)

    def _center(self, painter: QPainter) -> None:
        middle, unit = QPointF(self.width() / 2, self.height() / 2), self.height() / 100
        beat = 1 + 0.15 * math.sin(3 * (time.monotonic() - self._start))
        holo.glow(painter, middle, 9 * unit, theme.ACCENT, 80)
        holo.ring(painter, middle, 3 * unit * beat, theme.ACCENT, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.TEXT))
        painter.drawEllipse(middle, 0.6 * unit, 0.6 * unit)

    def _button(self, painter: QPainter, rect: QRectF, goal: bool) -> None:
        if goal:
            holo.glow(painter, rect.center(), rect.width() * 0.9, theme.ACCENT, 80)
        holo.glass(painter, rect, radius=min(rect.height() * 0.25, 18), on=goal)
        if goal:
            holo.corners(painter, rect.adjusted(-7, -7, 7, 7), 12, theme.ACCENT)

    def _levels(self, painter: QPainter, view: LessonView) -> None:
        """O que a câmera está lendo agora: sem isto, não se sabe por que um clique não saiu."""
        unit = self.height() / 100
        for index, (name, level) in enumerate((("Boca", view.mouth), ("Mão", view.hand))):
            y = self.height() * 0.85 + index * 7 * unit
            left, wide = self.width() * 0.80, self.width() * 0.16
            text = name if level is not None else f"{name}: não vejo"
            tone = theme.TEXT if level is not None else theme.WARN
            row = QRectF(left, y, wide, 3.4 * unit)
            holo.write(painter, row, text, 1.9 * unit, tone, left=True)
            bar = QRectF(left, y + 3.8 * unit, wide, 0.8 * unit)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.BORDER))
            painter.drawRoundedRect(bar, 3, 3)
            bar.setWidth(wide * (level or 0.0))
            painter.setBrush(theme.color(theme.ACCENT if (level or 0) >= 1 else theme.MUTED))
            painter.drawRoundedRect(bar, 3, 3)

    def _window(self, painter: QPainter, view: LessonView) -> None:
        """Uma janela de mentira, para ter o que pegar, rolar e ampliar."""
        rect = self._box(WINDOW)
        holo.glass(painter, rect, radius=14, on=view.holding)
        painter.setPen(holo.pen(theme.BORDER, 1.4))
        bar = rect.top() + 34
        painter.drawLine(QPointF(rect.left(), bar), QPointF(rect.right(), bar))
        painter.save()
        painter.setClipRect(QRectF(rect.left(), bar + 2, rect.width(), rect.bottom() - bar - 4))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.FAINT, 110))
        step = 30
        shift = (view.rolled * step) % step
        for index in range(-1, int(rect.height() / step) + 1):
            wide = rect.width() * (0.82, 0.70, 0.76)[index % 3]
            y = bar + 20 + index * step + shift
            painter.drawRoundedRect(QRectF(rect.left() + 24, y, wide, 9), 4, 4)
        painter.restore()
        if view.step.id == "drag":
            side = self._box((0.76, 0.34, 0.98, 0.84))
            holo.corners(painter, side, 16, theme.ACCENT, 4)
            icons.paint(painter, "next", QRectF(side.center().x() - 24, side.center().y() - 24,
                                                48, 48), theme.ACCENT)  # fmt: skip

    def _cheer(self, painter: QPainter) -> None:
        middle = QPointF(self.width() / 2, self.height() * 0.55)
        holo.glow(painter, middle, 110, theme.ACCENT, 90)
        box = QRectF(middle.x() - 44, middle.y() - 44, 88, 88)
        icons.paint(painter, "check", box, theme.TEXT)
