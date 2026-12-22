"""A bandeja embaixo da tela e a janelinha de quem mostra um papel à câmera."""

from __future__ import annotations

import sys

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QImage, QPainter, QPixmap, QPolygonF, QScreen
from PySide6.QtWidgets import QWidget

from airken.objects.tray import GLYPHS, Item

from . import holo, icons, theme
from .overlay import apply_win32_styles
from .stage import _window

CHIP, GAP, PAD = QRectF(0, 0, 212, 46), 8, 12
SHOWN = 5
SHOW_MS = 4000
HELP = "Peteleco: joga na janela de lá · para cima: celular · três dedos: solta aqui"


class _Floating(QWidget):
    def __init__(self, screen: QScreen, title: str) -> None:
        super().__init__(None)
        _window(self)
        self.setWindowTitle(title)
        self._screen = screen

    def set_screen(self, screen: QScreen) -> None:
        self._screen = screen
        self.setScreen(screen)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if sys.platform == "win32":
            apply_win32_styles(int(self.winId()))

    def _place(self, width: float, height: float) -> None:
        area = self._screen.availableGeometry()
        x = area.center().x() - width / 2
        self.setGeometry(round(x), round(area.bottom() - height - 24), round(width), round(height))


class TrayWindow(_Floating):
    """Aparece quando algo muda ou enquanto há algo na mão; some sozinha."""

    def __init__(self, screen: QScreen) -> None:
        super().__init__(screen, "airken bandeja")
        self._items: tuple[Item, ...] = ()
        self._held: Item | None = None
        self._thumbs: dict[int, QPixmap] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)

    def show_items(self, items: tuple[Item, ...], held: Item | None) -> None:
        self._items, self._held = items[:SHOWN], held
        keep = {item.id for item in self._items}
        self._thumbs = {k: v for k, v in self._thumbs.items() if k in keep}
        for item in self._items:
            if item.kind == "image" and item.id not in self._thumbs:
                picture = QPixmap()
                picture.loadFromData(item.image)
                self._thumbs[item.id] = picture.scaledToHeight(
                    72, Qt.TransformationMode.SmoothTransformation
                )
        self._timer.stop()
        if not self._items:
            self.hide()
            return
        count = len(self._items)
        width = 2 * PAD + count * CHIP.width() + (count - 1) * GAP
        width = max(width, QFontMetrics(theme.font(13)).horizontalAdvance(HELP) + 48 if held else 0)
        self._place(width, 2 * PAD + CHIP.height() + (24 if held else 0))
        self.show()
        self.raise_()
        self.update()
        if held is None:
            self._timer.start(SHOW_MS)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        holo.glass(painter, QRectF(self.rect()).adjusted(2, 2, -2, -2), radius=14)
        count = len(self._items)
        x = (self.width() - count * CHIP.width() - (count - 1) * GAP) / 2
        for item in self._items:
            self._chip(painter, item, CHIP.translated(x, PAD))
            x += CHIP.width() + GAP
        if self._held is not None:
            low = QRectF(0, PAD + CHIP.height() + 3, self.width(), 22)
            holo.write(painter, low, HELP, 13, theme.MUTED, bold=False)

    def _chip(self, painter: QPainter, item: Item, rect: QRectF) -> None:
        on = self._held is not None and item.id == self._held.id
        painter.setPen(holo.pen(theme.ACCENT if on else theme.BORDER, 1.6 if on else 1))
        painter.setBrush(theme.color(theme.ACCENT, 40) if on else theme.color(theme.RAISED))
        painter.drawRoundedRect(rect, 9, 9)
        side = QRectF(rect.left() + 8, rect.top() + 8, 30, 30)
        if (picture := self._thumbs.get(item.id)) is not None and not picture.isNull():
            size = picture.size().scaled(side.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            place = QRectF(0, 0, size.width(), size.height())
            place.moveCenter(side.center())
            painter.drawPixmap(place, picture, QRectF(picture.rect()))
        else:
            icons.paint(painter, GLYPHS[item.kind], side.adjusted(4, 4, -4, -4), theme.ACCENT)
        room = rect.adjusted(46, 0, -8, 0)
        text = QFontMetrics(theme.font(13, theme.QFont.Weight.DemiBold)).elidedText(
            item.label, Qt.TextElideMode.ElideRight, int(room.width())
        )
        holo.write(painter, room, text, 13, left=True)


class ScanWindow(_Floating):
    """O que a câmera vê, com o contorno da folha enquanto ela para."""

    WIDTH = 360

    def __init__(self, screen: QScreen) -> None:
        super().__init__(screen, "airken câmera")
        self._picture = QPixmap()
        self._quad: np.ndarray | None = None
        self._steady = 0.0

    def show_frame(self, rgb: np.ndarray, quad: np.ndarray | None, steady: float) -> None:
        height, width = rgb.shape[:2]
        rgb = np.ascontiguousarray(rgb)
        image = QImage(rgb.data, width, height, 3 * width, QImage.Format.Format_RGB888)
        zoom = min(self.WIDTH / width, self.WIDTH / height)
        self._picture = QPixmap.fromImage(image).scaled(
            round(width * zoom),
            round(height * zoom),
            mode=Qt.TransformationMode.SmoothTransformation,
        )
        self._quad, self._steady = quad, steady
        self._place(self._picture.width() + 16, self._picture.height() + 46)
        if not self.isVisible():
            self.show()
            self.raise_()
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        holo.glass(painter, QRectF(self.rect()).adjusted(1, 1, -1, -1), radius=12)
        painter.drawPixmap(8, 8, self._picture)
        if self._quad is not None:
            size = self._picture.size()
            points = [QPointF(8 + x * size.width(), 8 + y * size.height()) for x, y in self._quad]
            painter.setPen(holo.pen(theme.ACCENT, 2 + 2 * self._steady))
            painter.setBrush(theme.color(theme.ACCENT, round(30 + 60 * self._steady)))
            painter.drawPolygon(QPolygonF(points))
        text = "Mostre um papel ou um código" if self._quad is None else "Segure parado…"
        low = QRectF(0, self.height() - 34, self.width(), 26)
        holo.write(painter, low, text, 14)
