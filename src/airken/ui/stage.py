"""Desenha os menus, etiquetas, encaixes e perguntas por cima da tela.

Uma janela separada da do cursor, escondida quando não há nada: assim a leitura dos botões e o
custo de composição só pagam por ela enquanto está aberta. Nunca recebe clique nem foco.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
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
from PySide6.QtWidgets import QWidget

from airken.catalog import BY_ID, Gesture
from airken.objects.ink import Ink
from airken.types import Option, StageView, Target

from . import holo, icons, theme
from .hands import draw_gesture, still
from .overlay import apply_win32_styles
from .ring import Ring, text_in
from .scenes import Scenes

LENS_SIZE, LENS_ZOOM = 220, 3.0
LENS_GAP = 70
FRAME_MS, HUB_MS = 16, 500  # o que se move; o relógio e o processador
WIDE = ("space", "model", "hub", "album", "help")
PACE = {"hub": HUB_MS, "help": 33}
HELP_COLUMNS = 4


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
        self.ring = Ring()
        self._thumbs: dict[int, QPixmap] = {}
        self.scenes = Scenes(self.ring.icon, self._thumbs)
        # O gesto de cada item da cola, para animar a mão; a pessoa pode ter ensinado alguns
        self.gesture: Callable[[str], Gesture | None] = BY_ID.get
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
        elif view.kind == "closer":
            if self._zoomed is None:  # fica a mesma da ampliação aos cartões
                self._zoomed = self._screen.grabWindow(0)
        elif not view.progress:
            self._zoomed = None
        self._view = view
        if view.kind in WIDE:
            self.scenes.follow(view)
            self._timer.start(PACE.get(view.kind, FRAME_MS))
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
        if not self.scenes.follow(self._view) and self._view.kind not in PACE:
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
                size = theme.SCALE
                self.ring.paint(painter, view, self._at(*view.center), self.height() * size, size)
            case "grid":
                self._grid(painter, view)
            case "labels":
                self._labels(painter, view)
            case "closer":
                self._closer(painter, view)
            case "zone":
                self._zone(painter, view)
            case "offer":
                self._offer(painter, view)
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
            case "help":
                self._help(painter, view)
            case "place":
                self._place(painter, view)
            case "space" | "model" | "hub" | "album":
                self.scenes.paint(painter, view, QRectF(self.rect()))

    def _help(self, painter: QPainter, view: StageView) -> None:
        painter.fillRect(self.rect(), theme.color(theme.BG, theme.glass(190)))
        found = [(self.gesture(option.id), option) for option in view.options]
        shown = [(gesture, option) for gesture, option in found if gesture is not None]
        if not shown:
            return
        columns = min(HELP_COLUMNS, len(shown))
        rows = (len(shown) + columns - 1) // columns
        size = self.height() * theme.SCALE
        high = min(size * 0.33, self.height() * 0.40)
        wide = min(high * 1.12, self.width() * 0.94 / columns)
        gap = high * 0.05
        left = (self.width() - columns * wide - (columns - 1) * gap) / 2
        top = (self.height() - rows * high - (rows - 1) * gap) / 2 + high * 0.08
        unit = high / 100
        head = QRectF(0, top - unit * 22, self.width(), unit * 16)
        holo.write(painter, head, view.title, unit * 9)
        seconds = time.monotonic()
        for index, (gesture, option) in enumerate(shown):
            row, column = divmod(index, columns)
            card = QRectF(left + column * (wide + gap), top + row * (high + gap), wide, high)
            holo.glass(painter, card, radius=unit * 5, alpha=240, on=False)
            hand = QRectF(card.x(), card.y() + unit * 4, wide, unit * 50)
            still_ = theme.MOTION == "none" and gesture.clip
            draw_gesture(painter, gesture, hand, still(gesture.clip) if still_ else seconds)
            inner = card.adjusted(unit * 6, unit * 56, -unit * 6, -unit * 4)
            wrap = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter)
            painter.setFont(theme.font(round(unit * 7.2), QFont.Weight.DemiBold))
            painter.setPen(theme.color(theme.TEXT))
            how = option.path or gesture.title
            used = painter.boundingRect(inner, wrap, how)
            painter.drawText(inner, wrap, how)
            painter.setFont(theme.font(round(unit * 6.4)))
            painter.setPen(theme.color(theme.ACCENT))
            rest = inner.adjusted(0, used.height() + unit * 1.5, 0, 0)
            painter.drawText(rest, wrap, option.label)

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
                    text_in(painter, rect, option.label, rect.height() * 0.36,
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
            painter.setBrush(theme.color(theme.PRESSED if on else theme.RAISED, 250))
            painter.drawRoundedRect(rect, 9, 9)
            tone = theme.ACCENT if on else theme.TEXT
            side = rect.height() * 0.46
            icon = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
            if option.label == "FIXA" or not icons.paint(painter, option.glyph, icon, tone):
                size = rect.height() * (0.46 if len(option.label) == 1 else 0.27)
                text_in(painter, rect, option.label, size, tone, fit=True)
        if view.reading:
            above = board.top() > self.height() / 2
            line = QRectF(board.left(), board.top() - 52 if above else board.bottom() + 12,
                          board.width(), 40)  # fmt: skip
            text_in(painter, line, view.reading, 24, theme.TEXT, halo=True)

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
        text_in(painter, pill, text, 13, theme.MUTED)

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

    def _grid(self, painter: QPainter, view: StageView) -> None:
        painter.fillRect(self.rect(), theme.color(theme.BG, theme.glass(150)))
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
            self.ring.icon(painter, option, icon, on)
            low = QRectF(rect.left() + 14, icon.bottom() + 8, rect.width() - 28, 0)
            low.setBottom(rect.bottom() - 10)
            text_in(painter, low, option.label, 15, theme.TEXT, wrap=True)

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
        self.ring.icon(painter, option, icon, on)
        name = QRectF(rect.left() + 40, rect.bottom() - 32, rect.width() - 54, 24)
        text_in(painter, name, option.label, 13, theme.TEXT if on else theme.MUTED, left=True)

    def _labels(self, painter: QPainter, view: StageView) -> None:
        if not view.boxes:
            self._pill(painter, view.title)
            return
        size = theme.SCALE
        font = theme.font(round(13 * size), QFont.Weight.Bold)
        metrics = QFontMetrics(font)
        painter.setFont(font)
        for index, box in enumerate(view.boxes):
            rect, on = self._box(box), index == view.selected
            if on:
                painter.setBrush(theme.color(theme.ACCENT, 40))
                painter.setPen(QPen(theme.color(theme.ACCENT), 3))
                painter.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 7, 7)
            text = str(index + 1)
            width = metrics.horizontalAdvance(text) + 10 * size
            # Na quina de cima, por fora: a etiqueta não pode tapar o que ela nomeia
            x = min(max(rect.left() - width / 2, 0), self.width() - width)
            y = min(max(rect.top() - 10 * size, 0), self.height() - 18 * size)
            tag = QRectF(x, y, width, 18 * size)
            painter.setPen(QPen(theme.color(theme.ACCENT, 230), 1))
            painter.setBrush(theme.color(theme.ACCENT if on else theme.BG, 242))
            painter.drawRoundedRect(tag, 4, 4)
            painter.setPen(theme.color(theme.BG if on else theme.TEXT))
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, text)

    def _closer(self, painter: QPainter, view: StageView) -> None:
        """A segunda olhada: a região ampliada, ou os candidatos em cartões separados."""
        picture, zoom = self._zoomed, view.reading == "zoom"
        size = theme.SCALE

        def source(x0: float, y0: float, x1: float, y1: float) -> QRectF:
            wide, tall = picture.width(), picture.height()
            return QRectF(x0 * wide, y0 * tall, (x1 - x0) * wide, (y1 - y0) * tall)

        painter.fillRect(self.rect(), theme.color(theme.BG, 255 if zoom else 205))
        if zoom and picture is not None:
            painter.drawPixmap(QRectF(self.rect()), picture, source(*view.poses[0]))
            holo.corners(painter, QRectF(self.rect()).adjusted(10, 10, -10, -10), 14, theme.ACCENT)
        for index, box in enumerate(view.boxes):
            rect, on = self._box(box), index == view.selected
            if zoom:
                painter.setBrush(theme.color(theme.ACCENT, 46 if on else 0))
                painter.setPen(QPen(theme.color(theme.ACCENT, 255 if on else 90), 4 if on else 1))
                painter.drawRoundedRect(rect.adjusted(-3, -3, 3, 3), 8, 8)
            else:
                if on:
                    holo.glow(painter, rect.center(), rect.width() * 0.62, theme.ACCENT, 90)
                holo.glass(painter, rect, radius=18, alpha=250, on=on)
                if picture is not None:
                    self._piece(painter, rect.adjusted(16, 44, -16, -20), source, view.poses[index])
            if view.sticky:
                self._number(painter, rect, index + 1, on, zoom)
            if on and view.progress > 0:
                bar = QRectF(rect.left(), rect.bottom() + 6, rect.width() * view.progress, 5)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.color(theme.ACCENT))
                painter.drawRoundedRect(bar, 2.5, 2.5)
        if zoom and view.selected < 0:
            holo.ring(painter, self._at(*view.center), 22 * size, theme.ACCENT, 3)
        elif not zoom:
            top = self._box(view.boxes[0]).top()
            line = QRectF(0, top - 62 * size, self.width(), 34 * size)
            holo.write(painter, line, view.title, 24 * size)

    def _piece(self, painter: QPainter, room: QRectF, source, part) -> None:
        """O elemento como ele está na tela, com um pouco do que o cerca."""
        x0, y0, x1, y1 = part
        pad_y = 0.25 * (y1 - y0) + 0.004
        pad_x = pad_y * self.height() / max(self.width(), 1)
        found = source(max(x0 - pad_x, 0), max(y0 - pad_y, 0),
                       min(x1 + pad_x, 1), min(y1 + pad_y, 1))  # fmt: skip
        if found.isEmpty():
            return
        scale = min(room.width() / found.width(), room.height() / found.height(), 5.0)
        place = QRectF(0, 0, found.width() * scale, found.height() * scale)
        place.moveCenter(room.center())
        painter.drawPixmap(place, self._zoomed, found)

    def _number(self, painter: QPainter, rect: QRectF, n: int, on: bool, small: bool) -> None:
        size = theme.SCALE * (20 if small else 28)
        x, y = rect.left() - size / 2 if small else rect.left() + 12, rect.top()
        y = max(y - size / 2, 0) if small else y + 10
        tag = QRectF(min(max(x, 0), self.width() - size), y, size, size)
        painter.setPen(QPen(theme.color(theme.ACCENT, 230), 1))
        painter.setBrush(theme.color(theme.ACCENT if on else theme.BG, 242))
        painter.drawEllipse(tag)
        painter.setFont(theme.font(round(size * 0.55), QFont.Weight.Bold))
        painter.setPen(theme.color(theme.BG if on else theme.TEXT))
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, str(n))

    def _zone(self, painter: QPainter, view: StageView) -> None:
        rect = self._box(view.boxes[0]).adjusted(8, 8, -8, -8)
        painter.setPen(QPen(theme.color(theme.ACCENT, 150), 1.4))
        painter.setBrush(theme.color(theme.ACCENT, 40))
        painter.drawRoundedRect(rect, 16, 16)
        holo.corners(painter, rect, 16, theme.ACCENT, 5)
        text_in(painter, rect, view.title, 22, theme.TEXT, halo=True)

    def _place(self, painter: QPainter, view: StageView) -> None:
        """Encostado no lado para onde a pessoa olha."""
        size, pin = theme.SCALE, view.options[0]
        wide, tall = 230 * size, 190 * size
        x = {"left": 28.0, "right": self.width() - wide - 28.0}.get(
            view.reading, (self.width() - wide) / 2
        )
        y = 40.0 if view.reading == "up" else (self.height() - tall) / 2
        card = QRectF(x, y, wide, tall)
        holo.glass(painter, card, radius=18, alpha=244, on=bool(pin.label != "Vazio"))
        holo.write(painter, QRectF(x, y + 12 * size, wide, 20 * size), view.title, 13 * size,
                   theme.MUTED)  # fmt: skip
        icon = QRectF(0, 0, 52 * size, 52 * size)
        icon.moveCenter(QPointF(card.center().x(), y + 72 * size))
        self.ring.icon(painter, pin, icon, True)
        holo.write(painter, QRectF(x + 12, y + 108 * size, wide - 24, 26 * size), pin.label,
                   16 * size)  # fmt: skip
        holo.write(painter, QRectF(x, y + 146 * size, wide, 20 * size),
                   "Empurre: deixa aqui · Puxe: traz", 12 * size, theme.MUTED)  # fmt: skip

    def _offer(self, painter: QPainter, view: StageView) -> None:
        """No canto de baixo, onde quase nada importante fica: dá para ignorar."""
        size = theme.SCALE
        wide, tall = min(380 * size, self.width() - 40), 92 * size
        card = QRectF(self.width() - wide - 24, self.height() - tall - 64, wide, tall)
        holo.glass(painter, card, radius=16, alpha=244)
        bar = QRectF(card.left() + 12, card.top() + 16, 3, tall - 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.ACCENT))
        painter.drawRoundedRect(bar, 1.5, 1.5)
        left = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        how = "Polegar para cima aceita, varrer dispensa"
        lines = (
            (view.title, 15, theme.TEXT, 12, 24),
            (view.options[0].label, 13, theme.MUTED, 37, 20),
            (f"{how} · {view.reading}" if view.reading else how, 11, theme.MUTED, 62, 18),
        )
        for text, px, colour, top, height in lines:
            font = theme.font(round(px * size))
            painter.setFont(font)
            painter.setPen(theme.color(colour))
            row = QRectF(card.left() + 28, card.top() + top * size, wide - 44, height * size)
            short = QFontMetrics(font).elidedText(
                text, Qt.TextElideMode.ElideMiddle, int(row.width())
            )
            painter.drawText(row, int(left), short)

    def _ask(self, painter: QPainter, view: StageView) -> None:
        self._grow(painter, QPointF(self.width() / 2, self.height() * 0.36))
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
        how = "Segure a pinça ou o polegar para cima · feche a mão para cancelar"
        text_in(painter, hint, how, 14, theme.MUTED)

    def _listen(self, painter: QPainter, view: StageView) -> None:
        hint = "Feche a mão para cancelar" if view.sticky else "Solte os dedos quando terminar"
        center = QPointF(self.width() / 2, self.height() * 0.84)
        self._grow(painter, center)
        card = QRectF(center.x() - 190, center.y() - 38, 380, 76)
        holo.glass(painter, card, radius=38, alpha=242)
        dot = QPointF(card.left() + 40, center.y())
        holo.ticks(painter, dot, 22, 4, 24, theme.MUTED, 130)
        holo.glow(painter, dot, 18, theme.RECORD, 150)
        painter.setBrush(theme.color(theme.RECORD))
        painter.drawEllipse(dot, 6, 6)
        line = QRectF(card.left() + 72, card.top() + 13, 290, 26)
        text_in(painter, line, view.title, 18, theme.TEXT, left=True)
        text_in(painter, line.translated(0, 26), hint, 13, theme.MUTED, left=True)

    def _dial(self, painter: QPainter, view: StageView) -> None:
        center = self._at(*view.center)
        self._grow(painter, center)
        radius = 0.115 * self.height()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.BG, theme.glass(218)))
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

    @staticmethod
    def _grow(painter: QPainter, middle: QPointF) -> None:
        """O tamanho que a pessoa escolheu, em volta de um ponto."""
        painter.translate(middle)
        painter.scale(theme.SCALE, theme.SCALE)
        painter.translate(-middle)

    def _pill(self, painter: QPainter, text: str) -> None:
        self._grow(painter, QPointF(self.width() / 2, self.height() * 0.45 + 22))
        width = QFontMetrics(theme.font(16)).horizontalAdvance(text) + 56
        rect = QRectF((self.width() - width) / 2, self.height() * 0.45, width, 44)
        holo.glass(painter, rect, radius=22, alpha=240)
        text_in(painter, rect, text, 16, theme.TEXT)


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
