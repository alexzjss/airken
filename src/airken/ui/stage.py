"""Desenha os menus, etiquetas, encaixes e perguntas por cima da tela.

Uma janela separada da do cursor, escondida quando não há nada: assim a leitura dos botões e o
custo de composição só pagam por ela enquanto está aberta. Nunca recebe clique nem foco.
"""

from __future__ import annotations

import math
import sys

from PySide6.QtCore import QFileInfo, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QFont,
    QFontMetrics,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QScreen,
)
from PySide6.QtWidgets import QFileIconProvider, QWidget

from airken.objects.ink import Ink
from airken.types import Option, StageView, Target

from . import holo, icons, theme
from .overlay import apply_win32_styles
from .scenes import Scenes

RING_RADIUS = 0.145  # alturas da tela, até o centro das opções
BUBBLE = 0.042
LENS_SIZE, LENS_ZOOM = 220, 3.0
LENS_GAP = 70
FRAME_MS, HUB_MS = 16, 500  # o que se move; o relógio e o processador
WIDE = ("space", "model", "hub")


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
        self.ink = Ink()
        self._zoomed: QPixmap | None = None  # a tela parada, para ampliar um ponto dela
        self._drawn: tuple[tuple, QPixmap] | None = None  # riscos prontos, já pintados
        self._screen = screen
        self._icons: dict[str, QPixmap] = {}
        self._thumbs: dict[int, QPixmap] = {}
        self._provider = QFileIconProvider()
        self.scenes = Scenes(self._icon, self._thumbs)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.set_screen(screen)

    def set_screen(self, screen: QScreen) -> None:
        self._screen = screen
        area = screen.geometry()
        self.setScreen(screen)
        self.setGeometry(area.x(), area.y(), area.width(), area.height() - 1)

    def set_view(self, view: StageView) -> None:
        if view == self._view:
            return
        if view.kind != self._view.kind:
            self._drawn = None
            self._thumbs.clear()  # imagens de janelas não ficam guardadas
        if view.kind == "present" and view.progress and not self._view.progress:
            self._zoomed = self._screen.grabWindow(0)
        elif not view.progress:
            self._zoomed = None
        self._view = view
        if view.kind in WIDE:
            self.scenes.follow(view)
            self._timer.start(HUB_MS if view.kind == "hub" else FRAME_MS)
        else:
            self._timer.stop()
        empty = view.kind == "present" and self.ink.empty and not (view.progress or view.title)
        if view.kind and not empty:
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

    def _tick(self) -> None:
        if not self.scenes.follow(self._view) and self._view.kind != "hub":
            self._timer.stop()
        self.update()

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
            case "dial":
                self._dial(painter, view)
            case "draw":
                self._draw(painter)
                self._draw_help(painter)
            case "keys":
                self._keys(painter, view)
            case "present":
                self._present(painter, view)
            case "space" | "model" | "hub":
                self.scenes.paint(painter, view, QRectF(self.rect()))

    def _present(self, painter: QPainter, view: StageView) -> None:
        if self._zoomed is not None and view.progress:
            size = self._zoomed.size() / view.progress
            # O ponto escolhido fica onde está: a imagem cresce em volta dele
            x = view.center[0] * (self._zoomed.width() - size.width())
            y = view.center[1] * (self._zoomed.height() - size.height())
            painter.drawPixmap(
                QRectF(self.rect()), self._zoomed, QRectF(x, y, size.width(), size.height())
            )
            holo.corners(painter, QRectF(self.rect()).adjusted(10, 10, -10, -10), 14, theme.ACCENT)
        self._draw(painter)
        if view.title:
            font = theme.hud(24)
            width = QFontMetrics(font).horizontalAdvance(view.title) + 36
            pill = QRectF(self.width() - width - 24, 20, width, 42)
            holo.glass(painter, pill, radius=21, alpha=225)
            painter.setFont(font)
            painter.setPen(theme.color(theme.TEXT))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, view.title)

    def _keys(self, painter: QPainter, view: StageView) -> None:
        first, last = self._box(view.boxes[0]), self._box(view.boxes[-1])
        board = first.united(last).adjusted(-14, -12, 14, 14)
        holo.glass(painter, board, radius=18, alpha=236)
        for index, (option, box) in enumerate(zip(view.options, view.boxes, strict=True)):
            rect, on = self._box(box), index == view.selected
            if box.kind == "word":
                if option.id:
                    self._text(painter, rect, option.label, rect.height() * 0.36,
                               theme.ACCENT if on else theme.TEXT, fit=True)  # fmt: skip
                    if on:
                        painter.setPen(holo.pen(theme.ACCENT, 2))
                        painter.drawLine(rect.bottomLeft() + QPointF(20, -4),
                                         rect.bottomRight() - QPointF(20, 4))  # fmt: skip
                continue
            if on:
                rect = rect.adjusted(-3, -3, 3, 3)
                holo.glow(painter, rect.center(), rect.height() * 0.9, theme.ACCENT, 90)
            painter.setPen(holo.pen(theme.ACCENT if on else theme.BORDER, 2 if on else 1))
            painter.setBrush(theme.color("#17465a" if on else theme.RAISED, 250))
            painter.drawRoundedRect(rect, 9, 9)
            tone = theme.ACCENT if on else theme.TEXT
            side = rect.height() * 0.46
            icon = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
            if option.label == "FIXA" or not icons.paint(painter, option.glyph, icon, tone):
                size = rect.height() * (0.46 if len(option.label) == 1 else 0.27)
                self._text(painter, rect, option.label, size, tone, fit=True)
        if view.reading:
            above = board.top() > self.height() / 2
            line = QRectF(board.left(), board.top() - 52 if above else board.bottom() + 12,
                          board.width(), 40)  # fmt: skip
            self._text(painter, line, view.reading, 24, theme.TEXT, halo=True)

    def _draw(self, painter: QPainter) -> None:
        done, live = self.ink.done, self.ink.live
        if self._drawn is None or self._drawn[0] is not done:
            scale = self.devicePixelRatioF()
            layer = QPixmap(self.size() * scale)
            layer.setDevicePixelRatio(scale)
            layer.fill(Qt.GlobalColor.transparent)
            brush = QPainter(layer)
            brush.setRenderHint(QPainter.RenderHint.Antialiasing)
            for stroke in done:
                self._stroke(brush, stroke)
            brush.end()
            self._drawn = (done, layer)
        painter.drawPixmap(0, 0, self._drawn[1])
        self._stroke(painter, live)

    def _draw_help(self, painter: QPainter) -> None:
        text = "Pinça risca · mão fechada apaga · segurar polegar e médio sai"
        font = theme.font(13, QFont.Weight.DemiBold)
        width = QFontMetrics(font).horizontalAdvance(text) + 40
        pill = QRectF((self.width() - width) / 2, self.height() - 64, width, 32)
        holo.glass(painter, pill, radius=16)
        self._text(painter, pill, text, 13, theme.MUTED)

    def _stroke(self, painter: QPainter, points) -> None:
        if not points:
            return
        spots = [self._at(x, y) for x, y in points]
        path = QPainterPath(spots[0])
        for a, b in zip(spots[1:], spots[2:], strict=False):  # curvas pelos meios: sem quinas
            path.quadTo(a, (a + b) / 2)
        path.lineTo(spots[-1] + QPointF(0.01, 0))
        width = max(self.height() * 0.0042, 3)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for tone, size, alpha in ((theme.ACCENT, 3.2, 50), (theme.BG, 1.7, 150),
                                  (theme.ACCENT, 1.0, 255)):  # fmt: skip
            painter.setPen(holo.pen(tone, width * size, alpha))
            painter.drawPath(path)

    def _at(self, x: float, y: float) -> QPointF:
        return QPointF(x * self.width(), y * self.height())

    def _box(self, box: Target) -> QRectF:
        return QRectF(self._at(box.x0, box.y0), self._at(box.x1, box.y1))

    def _ring(self, painter: QPainter, view: StageView) -> None:
        height = self.height()
        center = self._at(*view.center)
        radius, bubble = RING_RADIUS * height, BUBBLE * height
        outer, inner = radius + bubble + 16, radius - bubble - 12
        count = max(len(view.options), 1)
        chosen = view.options[view.selected] if 0 <= view.selected < count else None
        painter.setPen(QPen(theme.color(theme.LINE), 1))
        painter.setBrush(theme.color(theme.BG, 218))
        painter.drawEllipse(center, outer, outer)
        holo.ticks(painter, center, outer - 4, 5, 72, theme.MUTED, 90)
        if chosen is not None:
            span = 360 / count
            middle = 90 - view.selected * span
            rect = QRectF(center.x() - outer, center.y() - outer, 2 * outer, 2 * outer)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT, 34))
            painter.drawPie(rect, round((middle - span / 2) * 16), round(span * 16))
            holo.arc(painter, outer, middle - span / 2 + 2, span - 4, theme.ACCENT, 3.5,
                     center=center)  # fmt: skip
        for index, option in enumerate(view.options):
            if not option.id:
                continue
            angle = math.tau * index / count
            spot = center + QPointF(math.sin(angle), -math.cos(angle)) * radius
            self._bubble(painter, option, spot, bubble, index == view.selected)
        # No meio, o nome por extenso: os rótulos pequenos são só um lembrete
        painter.setPen(QPen(theme.color(theme.LINE), 1))
        painter.setBrush(theme.color(theme.SURFACE, 240))
        painter.drawEllipse(center, inner, inner)
        for middle in (45, 225):
            holo.arc(painter, inner - 6, middle - 34, 68, theme.ACCENT, 1.8, center=center)
        text = chosen.label if chosen else view.title or ("Escolha" if view.sticky else "")
        area = QRectF(center.x() - inner + 12, center.y() - 24, 2 * inner - 24, 48)
        self._text(painter, area, text, 18 if chosen else 14,
                   theme.TEXT if chosen else theme.MUTED, fit=True)  # fmt: skip
        if not view.sticky and view.hand != (0.0, 0.0):
            away = min(math.hypot(*view.hand), 1.0)
            angle = math.atan2(view.hand[1], view.hand[0])
            tip = center + QPointF(math.cos(angle), math.sin(angle)) * away * inner
            holo.glow(painter, tip, 18, theme.ACCENT, 170)
            painter.setBrush(theme.color(theme.TEXT))
            painter.drawEllipse(tip, 4.5, 4.5)

    def _bubble(
        self, painter: QPainter, option: Option, spot: QPointF, size: float, on: bool
    ) -> None:
        if on:
            holo.glow(painter, spot, size * 1.15, theme.ACCENT, 80)
        side = size * 0.95
        icon_center = spot - QPointF(0, size * 0.24)
        icon = QRectF(icon_center.x() - side / 2, icon_center.y() - side / 2, side, side)
        self._icon(painter, option, icon, on)
        line = QRectF(spot.x() - size * 1.05, spot.y() + size * 0.36, 2.1 * size, size * 0.42)
        self._text(painter, line, option.label, max(size * 0.27, 11),
                   theme.TEXT if on else theme.MUTED, fit=True)  # fmt: skip

    def _icon(self, painter: QPainter, option: Option, area: QRectF, on: bool) -> None:
        if option.path:
            pixmap = self._icon_of(option.path)
            if not pixmap.isNull():
                painter.drawPixmap(area, pixmap, QRectF(pixmap.rect()))
                return
        tone = theme.ACCENT if on else theme.TEXT
        inside = area.height() * 0.14
        if icons.paint(
            painter, option.glyph, area.adjusted(inside, inside, -inside, -inside), tone
        ):
            return
        painter.setPen(theme.color(tone))
        painter.setFont(theme.font(round(area.height() * 0.55), QFont.Weight.Bold))
        painter.drawText(area, Qt.AlignmentFlag.AlignCenter, option.label[:1].upper())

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
            if on:
                holo.glow(painter, rect.center(), rect.width() * 0.62, theme.ACCENT, 70)
            holo.glass(painter, rect, radius=12, alpha=246, on=on)
            if (picture := self._thumbs.get(option.window)) is not None:
                self._thumb(painter, rect, picture, option, on)
                continue
            side = rect.height() * 0.36
            icon = QRectF(
                rect.center().x() - side / 2, rect.top() + rect.height() * 0.16, side, side
            )
            self._icon(painter, option, icon, on)
            low = QRectF(rect.left() + 14, icon.bottom() + 8, rect.width() - 28, 0)
            low.setBottom(rect.bottom() - 10)
            self._text(painter, low, option.label, 15, theme.TEXT, wrap=True)

    def set_thumb(self, window: int, image: QImage) -> None:
        self._thumbs[window] = QPixmap.fromImage(image)
        if self._view.kind in ("grid", *WIDE):
            self.update()

    def _thumb(self, painter, rect: QRectF, picture: QPixmap, option: Option, on: bool) -> None:
        """A janela como ela está, com o nome embaixo."""
        room = rect.adjusted(9, 9, -9, -38)
        size = picture.size().scaled(room.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
        place = QRectF(0, 0, size.width(), size.height())
        place.moveCenter(room.center())
        painter.setOpacity(1.0 if on else 0.72)
        painter.drawPixmap(place, picture, QRectF(picture.rect()))
        painter.setOpacity(1.0)
        icon = QRectF(rect.left() + 12, rect.bottom() - 30, 20, 20)
        self._icon(painter, option, icon, on)
        name = QRectF(rect.left() + 40, rect.bottom() - 32, rect.width() - 54, 24)
        self._text(painter, name, option.label, 13, theme.TEXT if on else theme.MUTED, left=True)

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
            painter.setPen(QPen(theme.color(theme.ACCENT, 230), 1))
            painter.setBrush(theme.color(theme.ACCENT if on else theme.BG, 242))
            painter.drawRoundedRect(tag, 4, 4)
            painter.setPen(theme.color(theme.BG if on else theme.TEXT))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def _zone(self, painter: QPainter, view: StageView) -> None:
        rect = self._box(view.boxes[0]).adjusted(8, 8, -8, -8)
        painter.setPen(QPen(theme.color(theme.ACCENT, 150), 1.4))
        painter.setBrush(theme.color(theme.ACCENT, 40))
        painter.drawRoundedRect(rect, 16, 16)
        holo.corners(painter, rect, 16, theme.ACCENT, 5)
        self._text(painter, rect, view.title, 22, theme.TEXT, halo=True)

    def _ask(self, painter: QPainter, view: StageView) -> None:
        width = min(560.0, self.width() - 40)
        font = theme.font(17, QFont.Weight.DemiBold)
        inside = QRectF(0, 0, width - 48, 400)
        flags = Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap
        text = QFontMetrics(font).boundingRect(inside.toRect(), int(flags), view.title)
        tall = text.height() + 118
        card = QRectF((self.width() - width) / 2, self.height() * 0.30, width, tall)
        holo.glass(painter, card, theme.WARN, radius=16, alpha=246)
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
        holo.glass(painter, card, radius=38, alpha=242)
        dot = QPointF(card.left() + 40, center.y())
        holo.ticks(painter, dot, 22, 4, 24, theme.MUTED, 130)
        holo.glow(painter, dot, 18, theme.RECORD, 150)
        painter.setBrush(theme.color(theme.RECORD))
        painter.drawEllipse(dot, 6, 6)
        line = QRectF(card.left() + 72, card.top() + 13, 290, 26)
        self._text(painter, line, view.title, 18, theme.TEXT, left=True)
        self._text(painter, line.translated(0, 26), hint, 13, theme.MUTED, left=True)

    def _dial(self, painter: QPainter, view: StageView) -> None:
        center = self._at(*view.center)
        radius = 0.115 * self.height()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.BG, 218))
        painter.drawEllipse(center, radius + 14, radius + 14)
        holo.dial(painter, center, radius, view.progress, view.reading, view.title)
        # Os outros botões, embaixo: levar a mão ao lado troca
        gap, y = radius * 0.42, center.y() + radius + 40
        row = QRectF(0, 0, gap * len(view.options) + 16, 40)
        row.moveCenter(QPointF(center.x(), y))
        holo.glass(painter, row, radius=20, alpha=236)
        for index, option in enumerate(view.options):
            x = center.x() + (index - (len(view.options) - 1) / 2) * gap
            on = index == view.selected
            if on:
                holo.glow(painter, QPointF(x, y), 20, theme.ACCENT, 110)
            icons.paint(painter, option.glyph, QRectF(x - 10, y - 10, 20, 20),
                        theme.ACCENT if on else theme.MUTED)  # fmt: skip

    def _pill(self, painter: QPainter, text: str) -> None:
        width = QFontMetrics(theme.font(16)).horizontalAdvance(text) + 56
        rect = QRectF((self.width() - width) / 2, self.height() * 0.45, width, 44)
        holo.glass(painter, rect, radius=22, alpha=240)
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
            room = round(area.width()) + 1  # a soma dos avanços arredonda para cima
        painter.setFont(font)
        text = metrics.elidedText(text, Qt.TextElideMode.ElideRight, room)
        if halo:
            painter.setPen(theme.color("#04080c", 200))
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
        self._target: QRectF | None = None
        self._spot = QPointF()

    def aim(
        self, screen: QScreen, cursor: tuple[float, float], target: Target | None = None
    ) -> None:
        area = screen.geometry()
        x, y = cursor[0] * area.width(), cursor[1] * area.height()
        side = LENS_SIZE / LENS_ZOOM
        left = min(max(x - side / 2, 0), area.width() - side)
        top = min(max(y - side / 2, 0), area.height() - side)
        self._image = screen.grabWindow(0, round(left), round(top), round(side), round(side))
        self._spot = QPointF((x - left) * LENS_ZOOM, (y - top) * LENS_ZOOM)
        self._target = target and QRectF(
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
        if self._target is not None:
            painter.drawRoundedRect(self._target.adjusted(-3, -3, 3, 3), 6, 6)
        for way in (QPointF(1, 0), QPointF(0, 1)):  # a imagem não traz o ponteiro
            for side in (-1, 1):
                a, b = self._spot + way * side * 5, self._spot + way * side * 13
                holo.stroke(painter, lambda a=a, b=b: painter.drawLine(a, b), theme.TEXT, 1.6)
        painter.setClipping(False)
        painter.setPen(QPen(theme.color(theme.ACCENT), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(circle)
        holo.ticks(painter, circle.center(), circle.width() / 2 - 4, 6, 48, theme.ACCENT, 170)
