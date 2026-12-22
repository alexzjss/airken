"""A tela da prática do olhar. Cobre o monitor inteiro, como na calibração."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from airken.catalog import BY_ID
from airken.sighted import LETTERS, SightTutorial, SightView

from . import holo, icons, theme
from .hands import draw_gesture

FRAME_MS = 16
WINDOW = (0.34, 0.40, 0.66, 0.78)  # a janela de mentira
CLIP = (0.02, 0.66, 0.24, 0.92)
KEYS = "Espaço pula   ·   Seta para a esquerda volta   ·   Esc sai"


class SightLessons(QWidget):
    left = Signal()

    def __init__(self, tutorial: SightTutorial) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("airken — prática")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.tutorial, self.view = tutorial, SightView()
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
        if view.closer is not None and view.names:
            self._closer(painter, view)
        elif view.step.items:
            for index, item in enumerate(view.step.items):
                self._button(painter, self._box(item), LETTERS[index], index == view.goal,
                             index == view.lit, view.dwell)  # fmt: skip
        else:
            self._window(painter, view)
        if view.gaze is not None and view.closer is None:
            at = QPointF(view.gaze[0] * self.width(), view.gaze[1] * self.height())
            holo.ring(painter, at, self.height() * 0.022, theme.MUTED, 2, 130)
        if view.step.gesture and view.closer is None:
            draw_gesture(painter, BY_ID[view.step.gesture], self._box(CLIP),
                         time.monotonic() - self._start)  # fmt: skip

    def _button(self, painter, rect: QRectF, letter: str, goal: bool, lit: bool, dwell: float):
        if goal:
            holo.glow(painter, rect.center(), rect.width() * 0.8, theme.ACCENT, 80)
        holo.glass(painter, rect, radius=min(rect.height() * 0.25, 18), on=lit)
        tone = theme.ACCENT if goal else theme.FAINT
        holo.write(painter, rect, letter, rect.height() * 0.45, tone)
        if goal:
            outer = rect.adjusted(-7, -7, 7, 7)
            holo.corners(painter, outer, 12, theme.ACCENT)
        if lit and dwell > 0:
            bar = QRectF(rect.left(), rect.bottom() + 8, rect.width() * dwell, 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawRoundedRect(bar, 3, 3)

    def _closer(self, painter: QPainter, view: SightView) -> None:
        wanted = LETTERS[view.goal] if view.goal >= 0 else ""
        for index, box in enumerate(view.closer.boxes):
            rect, name = self._box(box), view.names[index]
            self._button(painter, rect, name, name == wanted, index == view.closer.selected, 0.0)
            if view.closer.sticky:
                corner = QRectF(rect.left() + 10, rect.top() + 8, 40, 30)
                holo.write(painter, corner, str(index + 1), 18, theme.MUTED)

    def _window(self, painter: QPainter, view: SightView) -> None:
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
        if view.step.id == "carry":
            side = self._box((0.76, 0.34, 0.98, 0.84))
            holo.corners(painter, side, 16, theme.ACCENT, 4)
            icons.paint(painter, "next", QRectF(side.center().x() - 24, side.center().y() - 24,
                                                48, 48), theme.ACCENT)  # fmt: skip

    def _cheer(self, painter: QPainter) -> None:
        middle = QPointF(self.width() / 2, self.height() * 0.55)
        holo.glow(painter, middle, 110, theme.ACCENT, 90)
        box = QRectF(middle.x() - 44, middle.y() - 44, 88, 88)
        icons.paint(painter, "check", box, theme.TEXT)
