"""Desenha os menus, etiquetas, encaixes e perguntas por cima da tela.

Uma janela separada da do cursor, escondida quando não há nada: assim a leitura dos botões e o
custo de composição só pagam por ela enquanto está aberta. Nunca recebe clique nem foco.
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import QFileInfo, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QFont,
    QFontDatabase,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtWidgets import QFileIconProvider, QWidget

from airken.types import Option, StageView, Target

from . import theme
from .overlay import apply_win32_styles

RING_RADIUS = 0.145  # alturas da tela, até o centro das opções
BUBBLE = 0.042
ICONS = ("Segoe Fluent Icons", "Segoe MDL2 Assets")
LENS_SIZE, LENS_ZOOM = 220, 3.0
LENS_GAP = 70


def _window(widget: QWidget) -> None:
    widget.setWindowFlags(
        Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.WindowStaysOnTopHint
        | Qt.WindowType.Tool
        | Qt.WindowType.WindowTransparentForInput
        | Qt.WindowType.WindowDoesNotAcceptFocus
    )
    for attribute in (
        Qt.WidgetAttribute.WA_TranslucentBackground,
        Qt.WidgetAttribute.WA_NoSystemBackground,
        Qt.WidgetAttribute.WA_ShowWithoutActivating,
        Qt.WidgetAttribute.WA_TransparentForMouseEvents,
    ):
        widget.setAttribute(attribute)
    widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class StageWindow(QWidget):
    def __init__(self, screen: QScreen) -> None:
        super().__init__(None)
        _window(self)
        self.setWindowTitle("airken menus")
        self._view = StageView()
        self._screen = screen
        self._icons: dict[str, QPixmap] = {}
        self._provider = QFileIconProvider()
        families = set(QFontDatabase.families())
        self._glyphs = next((name for name in ICONS if name in families), "")
        self.set_screen(screen)

    def set_screen(self, screen: QScreen) -> None:
        self._screen = screen
        area = screen.geometry()
        self.setScreen(screen)
        self.setGeometry(area.x(), area.y(), area.width(), area.height() - 1)

    def set_view(self, view: StageView) -> None:
        if view == self._view:
            return
        self._view = view
        if view.kind:
            if not self.isVisible():
                self.show()
                self.raise_()
            self.update()
        elif self.isVisible():
            self.hide()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if sys.platform == "win32":
            apply_win32_styles(int(self.winId()))

    # --- pintura ---

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        view = self._view
        match view.kind:
            case "ring":
                self._ring(painter, view)
            case "grid":
                self._grid(painter, view)
            case "labels":
                self._labels(painter, view)
            case "zone":
                self._zone(painter, view)
            case "ask":
                self._ask(painter, view)
            case "listen":
                self._listen(painter, view)

    def _at(self, x: float, y: float) -> QPointF:
        return QPointF(x * self.width(), y * self.height())

    def _box(self, box: Target) -> QRectF:
        return QRectF(self._at(box.x0, box.y0), self._at(box.x1, box.y1))

    def _ring(self, painter: QPainter, view: StageView) -> None:
        height = self.height()
        center = self._at(*view.center)
        radius, bubble = RING_RADIUS * height, BUBBLE * height
        outer = radius + bubble + 14
        painter.setPen(QPen(theme.color(theme.BORDER, 200), 1))
        painter.setBrush(theme.color(theme.BG, 215))
        painter.drawEllipse(center, outer, outer)
        count = max(len(view.options), 1)
        if 0 <= view.selected < count:
            middle = 90 - view.selected * 360 / count
            rect = QRectF(center.x() - outer, center.y() - outer, 2 * outer, 2 * outer)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT, 46))
            span = 360 / count
            painter.drawPie(rect, round((middle - span / 2) * 16), round(span * 16))
        for index, option in enumerate(view.options):
            if not option.id:
                continue
            angle = math.tau * index / count
            spot = center + QPointF(math.sin(angle), -math.cos(angle)) * radius
            self._bubble(painter, option, spot, bubble, index == view.selected)
        # No meio, o nome por extenso: os rótulos pequenos são só um lembrete
        inner = radius - bubble - 12
        painter.setPen(QPen(theme.color(theme.BORDER), 1))
        painter.setBrush(theme.color(theme.SURFACE, 235))
        painter.drawEllipse(center, inner, inner)
        chosen = view.options[view.selected].label if 0 <= view.selected < count else ""
        text = chosen or view.title or ("Escolha" if view.sticky else "")
        self._text(painter, QRectF(center.x() - inner + 8, center.y() - 24, 2 * inner - 16, 48),
                   text, 17 if chosen else 14, theme.TEXT if chosen else theme.MUTED)  # fmt: skip
        if not view.sticky and view.hand != (0.0, 0.0):
            away = min(math.hypot(*view.hand), 1.0)
            angle = math.atan2(view.hand[1], view.hand[0])
            tip = center + QPointF(math.cos(angle), math.sin(angle)) * away * inner
            painter.setPen(QPen(theme.color("#05070a", 160), 2))
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawEllipse(tip, 6, 6)

    def _bubble(
        self, painter: QPainter, option: Option, spot: QPointF, size: float, on: bool
    ) -> None:
        painter.setPen(QPen(theme.color(theme.ACCENT if on else theme.BORDER), 2 if on else 1))
        painter.setBrush(theme.color(theme.RAISED, 245))
        painter.drawEllipse(spot, size, size)
        side = size * 0.95
        icon_center = spot - QPointF(0, size * 0.20)
        icon = QRectF(icon_center.x() - side / 2, icon_center.y() - side / 2, side, side)
        self._icon(painter, option, icon, on)
        line = QRectF(spot.x() - size + 5, spot.y() + size * 0.30, 2 * size - 10, size * 0.42)
        self._text(painter, line, option.label, max(size * 0.26, 10), theme.TEXT, fit=True)

    def _icon(self, painter: QPainter, option: Option, area: QRectF, on: bool) -> None:
        if option.path:
            pixmap = self._icon_of(option.path)
            if not pixmap.isNull():
                painter.drawPixmap(area, pixmap, QRectF(pixmap.rect()))
                return
        painter.setPen(theme.color(theme.ACCENT if on else theme.TEXT))
        if option.glyph and self._glyphs:
            font = QFont(self._glyphs)
            font.setPixelSize(round(area.height() * 0.62))
            text = option.glyph
        else:
            font = theme.font(round(area.height() * 0.55), QFont.Weight.Bold)
            text = option.label[:1].upper()
        painter.setFont(font)
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, text)

    def _icon_of(self, path: str) -> QPixmap:
        if path not in self._icons:
            if len(self._icons) > 200:
                self._icons.clear()
            self._icons[path] = self._provider.icon(QFileInfo(path)).pixmap(64, 64)
        return self._icons[path]

    def _grid(self, painter: QPainter, view: StageView) -> None:
        painter.fillRect(self.rect(), theme.color(theme.BG, 150))
        if not view.boxes:
            self._pill(painter, view.title)
            return
        for index, (option, box) in enumerate(zip(view.options, view.boxes, strict=False)):
            rect, on = self._box(box), index == view.selected
            painter.setPen(QPen(theme.color(theme.ACCENT if on else theme.BORDER), 3 if on else 1))
            painter.setBrush(theme.color(theme.RAISED if on else theme.SURFACE, 245))
            painter.drawRoundedRect(rect, 12, 12)
            side = rect.height() * 0.36
            icon = QRectF(
                rect.center().x() - side / 2, rect.top() + rect.height() * 0.16, side, side
            )
            self._icon(painter, option, icon, on)
            low = QRectF(rect.left() + 14, icon.bottom() + 8, rect.width() - 28, 0)
            low.setBottom(rect.bottom() - 10)
            self._text(painter, low, option.label, 15, theme.TEXT, wrap=True)

    def _labels(self, painter: QPainter, view: StageView) -> None:
        if not view.boxes:
            self._pill(painter, view.title)
            return
        font = theme.font(13, QFont.Weight.Bold)
        metrics = QFontMetrics(font)
        painter.setFont(font)
        for index, box in enumerate(view.boxes):
            rect, on = self._box(box), index == view.selected
            if on:
                painter.setBrush(theme.color(theme.ACCENT, 40))
                painter.setPen(QPen(theme.color(theme.ACCENT), 3))
                painter.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 7, 7)
            text = str(index + 1)
            width = metrics.horizontalAdvance(text) + 10
            # Na quina de cima, por fora: a etiqueta não pode tapar o que ela nomeia
            x = min(max(rect.left() - width / 2, 0), self.width() - width)
            y = min(max(rect.top() - 10, 0), self.height() - 18)
            tag = QRectF(x, y, width, 18)
            painter.setPen(QPen(theme.color("#05070a", 200), 1))
            painter.setBrush(theme.color(theme.ACCENT if on else theme.WARN))
            painter.drawRoundedRect(tag, 5, 5)
            painter.setPen(theme.color("#0b0e12"))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def _zone(self, painter: QPainter, view: StageView) -> None:
        rect = self._box(view.boxes[0]).adjusted(8, 8, -8, -8)
        painter.setPen(QPen(theme.color(theme.ACCENT), 3))
        painter.setBrush(theme.color(theme.ACCENT, 46))
        painter.drawRoundedRect(rect, 14, 14)
        self._text(painter, rect, view.title, 22, theme.TEXT, halo=True)

    def _ask(self, painter: QPainter, view: StageView) -> None:
        width = min(560.0, self.width() - 40)
        font = theme.font(17, QFont.Weight.DemiBold)
        inside = QRectF(0, 0, width - 48, 400)
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap
        text = QFontMetrics(font).boundingRect(inside.toRect(), int(flags), view.title)
        tall = text.height() + 118
        card = QRectF((self.width() - width) / 2, self.height() * 0.30, width, tall)
        painter.setPen(QPen(theme.color(theme.WARN), 2))
        painter.setBrush(theme.color(theme.BG, 244))
        painter.drawRoundedRect(card, 16, 16)
        top = QRectF(card.left() + 24, card.top() + 20, width - 48, text.height() + 6)
        painter.setPen(theme.color(theme.TEXT))
        painter.setFont(font)
        painter.drawText(top, int(flags), view.title)
        bar = QRectF(card.left() + 24, top.bottom() + 18, width - 48, 8)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.BORDER))
        painter.drawRoundedRect(bar, 4, 4)
        if view.progress > 0:
            painter.setBrush(theme.color(theme.ACCENT))
            filled = QRectF(bar.left(), bar.top(), bar.width() * min(view.progress, 1.0), 8)
            painter.drawRoundedRect(filled, 4, 4)
        hint = QRectF(card.left() + 16, bar.bottom() + 12, width - 32, 24)
        self._text(painter, hint, "Segure a pinça para aprovar · feche a mão para cancelar", 14,
                   theme.MUTED)  # fmt: skip

    def _listen(self, painter: QPainter, view: StageView) -> None:
        hint = "Feche a mão para cancelar" if view.sticky else "Solte os dedos quando terminar"
        center = QPointF(self.width() / 2, self.height() * 0.84)
        card = QRectF(center.x() - 190, center.y() - 38, 380, 76)
        painter.setPen(QPen(theme.color(theme.ACCENT), 2))
        painter.setBrush(theme.color(theme.BG, 240))
        painter.drawRoundedRect(card, 38, 38)
        dot = QPointF(card.left() + 40, center.y())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.RECORD, 70))
        painter.drawEllipse(dot, 17, 17)
        painter.setBrush(theme.color(theme.RECORD))
        painter.drawEllipse(dot, 9, 9)
        line = QRectF(card.left() + 72, card.top() + 13, 290, 26)
        self._text(painter, line, view.title, 18, theme.TEXT, left=True)
        self._text(painter, line.translated(0, 26), hint, 13, theme.MUTED, left=True)

    def _pill(self, painter: QPainter, text: str) -> None:
        width = QFontMetrics(theme.font(16)).horizontalAdvance(text) + 56
        rect = QRectF((self.width() - width) / 2, self.height() * 0.45, width, 44)
        painter.setPen(QPen(theme.color(theme.ACCENT), 1))
        painter.setBrush(theme.color(theme.BG, 240))
        painter.drawRoundedRect(rect, 22, 22)
        self._text(painter, rect, text, 16, theme.TEXT)

    @staticmethod
    def _text(
        painter: QPainter, area: QRectF, text: str, size: float, tone: str,
        *, fit: bool = False, wrap: bool = False, left: bool = False, halo: bool = False,
    ) -> None:  # fmt: skip
        if not text:
            return
        font = theme.font(round(size), QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        side = Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignHCenter
        flags = int(side | Qt.AlignmentFlag.AlignVCenter)
        if wrap:
            flags = int(side | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap)
            lines = max(int(area.height() // metrics.lineSpacing()), 1)
            room = round(area.width() * lines * 0.92)
        else:
            if fit:
                while metrics.horizontalAdvance(text) > area.width() and font.pixelSize() > 9:
                    font.setPixelSize(font.pixelSize() - 1)
                    metrics = QFontMetrics(font)
            room = round(area.width())
        painter.setFont(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room)
        if halo:
            painter.setPen(theme.color("#05070a", 200))
            painter.drawText(area.translated(0, 2), flags, text)
        painter.setPen(theme.color(tone))
        painter.drawText(area, flags, text)


class Lens(QWidget):
    """Amplia o que está sob o cursor quando o alvo é minúsculo. Fica ao lado, nunca por cima."""

    def __init__(self) -> None:
        super().__init__(None)
        _window(self)
        self.setWindowTitle("airken lupa")
        self.resize(LENS_SIZE, LENS_SIZE)
        self._image = QPixmap()
        self._target = QRectF()

    def aim(self, screen: QScreen, cursor: tuple[float, float], target: Target) -> None:
        area = screen.geometry()
        x, y = cursor[0] * area.width(), cursor[1] * area.height()
        side = LENS_SIZE / LENS_ZOOM
        left = min(max(x - side / 2, 0), area.width() - side)
        top = min(max(y - side / 2, 0), area.height() - side)
        self._image = screen.grabWindow(0, round(left), round(top), round(side), round(side))
        self._target = QRectF(
            (target.x0 * area.width() - left) * LENS_ZOOM,
            (target.y0 * area.height() - top) * LENS_ZOOM,
            (target.x1 - target.x0) * area.width() * LENS_ZOOM,
            (target.y1 - target.y0) * area.height() * LENS_ZOOM,
        )
        above = y - LENS_GAP - LENS_SIZE
        place_y = above if above >= 0 else y + LENS_GAP
        place_x = min(max(x - LENS_SIZE / 2, 0), area.width() - LENS_SIZE)
        self.move(area.x() + round(place_x), area.y() + round(place_y))
        if not self.isVisible():
            self.show()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if sys.platform == "win32":
            apply_win32_styles(int(self.winId()))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        circle = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        path = QPainterPath()
        path.addEllipse(circle)
        painter.setClipPath(path)
        painter.fillPath(path, theme.color(theme.BG))
        painter.drawPixmap(QRectF(self.rect()), self._image, QRectF(self._image.rect()))
        painter.setPen(QPen(theme.color(theme.ACCENT), 3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(self._target.adjusted(-3, -3, 3, 3), 6, 6)
        painter.setClipping(False)
        painter.drawEllipse(circle)
