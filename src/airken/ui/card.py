"""O painel rápido: hora, timers, música e bateria por alguns segundos, no canto da tela."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QPainter, QScreen
from PySide6.QtWidgets import QWidget

from airken.companion import Card, Notice

from . import holo, icons, theme
from .overlay import apply_win32_styles
from .stage import _window

WIDTH, PAD, ROW, HEAD, TITLE = 340, 22, 40, 96, 46
MARGIN = 28
FADE = 0.18  # s


class CardWindow(QWidget):
    def __init__(self, screen: QScreen, read: Callable[[], Card]) -> None:
        super().__init__(None)
        _window(self)
        self.setWindowTitle("airken painel rápido")
        self._read, self._screen = read, screen
        self._card = Card("", "")
        self._notice = Notice(seconds=0)
        self._since = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_screen(self, screen: QScreen) -> None:
        self._screen = screen
        self.setScreen(screen)
        self._fit()

    def show_notice(self, notice: Notice) -> None:
        """Um aviso não é apagado por quem só quer ver as horas."""
        now = time.monotonic()
        left = self._since + self._notice.seconds - now
        if not notice.title and notice.seconds and self._notice.alert and left > 0:
            return
        if not notice.seconds:
            self._notice = notice
            self._timer.stop()
            self.hide()
            return
        fresh = not self.isVisible()
        self._notice = notice
        self._since = now if fresh else now - FADE
        self._card = self._read()
        self._fit()
        self.show()
        self.raise_()
        self._timer.start(16)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if sys.platform == "win32":
            apply_win32_styles(int(self.winId()))

    def _tick(self) -> None:
        age = time.monotonic() - self._since
        if age >= self._notice.seconds:
            self._timer.stop()
            self.hide()
            return
        moving = age < FADE or age > self._notice.seconds - FADE
        self._timer.setInterval(16 if moving else 200)
        card = self._read()
        if card != self._card:
            self._card = card
            self._fit()
        if moving or self._timer.interval() != 200:
            self.setWindowOpacity(self._light(age))
        else:
            self.setWindowOpacity(1.0)
        self.update()

    def _light(self, age: float) -> float:
        if theme.MOTION == "none":
            return 1.0
        return min(age / FADE, (self._notice.seconds - age) / FADE, 1.0)

    def _fit(self) -> None:
        height = HEAD + ROW * len(self._card.rows) + (12 if self._card.rows else 0)
        height += TITLE if self._notice.title else 0
        area = self._screen.availableGeometry()
        width, height = round(WIDTH * theme.SCALE), round(height * theme.SCALE)
        self.setGeometry(area.right() - width - MARGIN, area.top() + MARGIN, width, height)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(theme.SCALE, theme.SCALE)
        whole = QRectF(0, 0, WIDTH, self.height() / theme.SCALE)
        notice, card = self._notice, self._card
        tone = theme.WARN if notice.alert else theme.ACCENT
        holo.glass(painter, whole.adjusted(2, 2, -2, -2), tone, radius=14)
        top, inner = 0.0, WIDTH - 2 * PAD
        if notice.title:
            text = self._cut(notice.title, 16, inner)
            holo.write(painter, QRectF(PAD, 14, inner, TITLE - 14), text, 16, tone, left=True)
            top = TITLE
        holo.write(
            painter, QRectF(PAD, top + 14, inner, 48), card.clock, 44, number=True, left=True
        )
        holo.write(
            painter, QRectF(PAD, top + 62, inner, 22), card.date, 13, theme.MUTED,
            bold=False, left=True,
        )  # fmt: skip
        y = top + HEAD
        for row in card.rows:
            icons.paint(painter, row.icon, QRectF(PAD, y + 9, 22, 22), theme.ACCENT)
            size = 13
            detail = self._cut(row.detail, size, inner * 0.45)
            used = QFontMetrics(theme.font(size)).horizontalAdvance(detail) + 12 if detail else 0
            text = self._cut(row.text, 14, inner - 34 - used)
            holo.write(painter, QRectF(PAD + 34, y, inner - 34, ROW), text, 14, left=True)
            if detail:
                painter.setFont(theme.font(size))
                painter.setPen(theme.color(theme.MUTED))
                flags = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                painter.drawText(QRectF(PAD, y, inner, ROW), flags, detail)
            y += ROW

    @staticmethod
    def _cut(text: str, size: int, width: float) -> str:
        metrics = QFontMetrics(theme.font(size, theme.QFont.Weight.DemiBold))
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(width))
