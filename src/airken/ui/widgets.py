"""Widgets próprios do painel: QR code, preview da câmera e a chave de controle."""

from __future__ import annotations

import numpy as np
import qrcode
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics, QImage, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from airken.types import HandFrame

from . import theme

# Ossos da mão na numeração de 21 pontos do MediaPipe.
CONNECTIONS = (
    *((0, 1), (1, 2), (2, 3), (3, 4)),
    *((0, 5), (5, 6), (6, 7), (7, 8)),
    *((5, 9), (9, 10), (10, 11), (11, 12)),
    *((9, 13), (13, 14), (14, 15), (15, 16)),
    *((13, 17), (0, 17), (17, 18), (18, 19), (19, 20)),
)


class QrView(QWidget):
    """Sempre escuro sobre branco, com zona de silêncio: é o que os leitores esperam."""

    def __init__(self) -> None:
        super().__init__()
        self.data = ""
        self._matrix: list[list[bool]] = []
        self.setMinimumSize(232, 232)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("QR code para abrir a câmera no celular")

    def set_data(self, data: str) -> None:
        if data == self.data:
            return
        self.data = data
        self._matrix = []
        if data:
            code = qrcode.QRCode(error_correction=qrcode.ERROR_CORRECT_M, border=4)
            code.add_data(data)
            code.make(fit=True)
            self._matrix = code.get_matrix()  # já inclui a borda de 4 módulos
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(320, 320)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        side = min(self.width(), self.height(), 420)
        left, top = (self.width() - side) // 2, (self.height() - side) // 2
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        if not self._matrix:
            painter.setBrush(theme.color(theme.SURFACE))
            painter.drawRoundedRect(QRectF(left, top, side, side), 12, 12)
            painter.setPen(theme.color(theme.MUTED))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Preparando o endereço…")
            return
        painter.setBrush(Qt.GlobalColor.white)
        painter.drawRoundedRect(QRectF(left, top, side, side), 12, 12)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        count = len(self._matrix)
        module = max(side // count, 1)  # módulos inteiros evitam bordas borradas
        offset = (side - module * count) // 2
        painter.setBrush(Qt.GlobalColor.black)
        for row, values in enumerate(self._matrix):
            for column, dark in enumerate(values):
                if dark:
                    painter.drawRect(
                        left + offset + column * module,
                        top + offset + row * module,
                        module,
                        module,
                    )


class PreviewView(QWidget):
    """Imagem espelhada da câmera com a zona calibrada e os pontos da mão."""

    def __init__(self, gestures) -> None:
        super().__init__()
        self._gestures = gestures
        self._image: QImage | None = None
        self.hand_frame: HandFrame | None = None
        self.badge = ""  # estado do motor, no canto
        self.setMinimumSize(320, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Prévia espelhada da câmera")

    def set_frame(self, image: np.ndarray, hand_frame: HandFrame | None) -> None:
        mirrored = np.ascontiguousarray(image[:, ::-1])
        height, width = mirrored.shape[:2]
        # copy(): o QImage não pode depender da memória do array
        self._image = QImage(
            mirrored.data, width, height, width * 3, QImage.Format.Format_RGB888
        ).copy()
        self.hand_frame = hand_frame
        self.update()

    def clear(self) -> None:
        self._image = None
        self.hand_frame = None
        self.update()

    @property
    def image(self) -> QImage | None:
        return self._image

    def image_rect(self) -> QRectF:
        if self._image is None:
            return QRectF(self.rect())
        scale = min(self.width() / self._image.width(), self.height() / self._image.height())
        width, height = self._image.width() * scale, self._image.height() * scale
        return QRectF((self.width() - width) / 2, (self.height() - height) / 2, width, height)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        rect = self.image_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color("#07090c"))
        painter.drawRoundedRect(rect, 10, 10)
        if self._image is None:
            painter.setPen(theme.color(theme.MUTED))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Aguardando o primeiro quadro…")
            return
        painter.drawImage(rect, self._image)

        def at(x: float, y: float) -> QPointF:
            return QPointF(rect.x() + x * rect.width(), rect.y() + y * rect.height())

        zone = self._gestures
        area = QRectF(at(zone.zone_x0, zone.zone_y0), at(zone.zone_x1, zone.zone_y1))
        painter.setBrush(theme.color(theme.ACCENT, 16))
        painter.setPen(QPen(theme.color(theme.ACCENT, 220), 1.5, Qt.PenStyle.DashLine))
        painter.drawRoundedRect(area, 6, 6)
        self._chip(painter, area.topLeft() + QPointF(6, 6), "Zona de controle", theme.ACCENT)

        hands = self.hand_frame.hands if self.hand_frame else ()
        for hand in hands:
            points = [at(float(x), float(y)) for x, y in hand.points]
            painter.setPen(QPen(theme.color("#05070a", 150), 4.5))
            for a, b in CONNECTIONS:
                painter.drawLine(points[a], points[b])
            painter.setPen(QPen(theme.color(theme.ACCENT), 2))
            for a, b in CONNECTIONS:
                painter.drawLine(points[a], points[b])
            painter.setPen(QPen(theme.color(theme.BG), 1))
            painter.setBrush(theme.color(theme.TEXT))
            for index, point in enumerate(points):
                size = 4.2 if index in (4, 8, 12) else 2.8  # pontas usadas nas pinças
                painter.drawEllipse(point, size, size)
            name = "Mão esquerda" if hand.side == "left" else "Mão direita"
            self._chip(painter, points[0] + QPointF(-40, 12), name, theme.TEXT)

        if not hands:
            text = "Nenhuma mão visível"
            width = QFontMetrics(theme.font(12)).horizontalAdvance(text) + 20
            self._chip(
                painter,
                QPointF(rect.center().x() - width / 2, rect.bottom() - 36),
                text,
                theme.WARN,
            )
        if self.badge:
            self._chip(painter, rect.topLeft() + QPointF(10, 10), self.badge, theme.TEXT)

    def _chip(self, painter: QPainter, origin: QPointF, text: str, hex_code: str) -> None:
        painter.setFont(theme.font(12, QFont.Weight.DemiBold))
        width = painter.fontMetrics().horizontalAdvance(text) + 20
        rect = QRectF(origin.x(), origin.y(), width, 24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.BG, 215))
        painter.drawRoundedRect(rect, 12, 12)
        painter.setPen(theme.color(hex_code))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class Switch(QAbstractButton):
    """Chave liga/desliga grande: estado dito por texto, posição e cor."""

    def __init__(self) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Controle por gestos")
        self.setAccessibleDescription("Liga ou desliga o controle do computador pelas mãos")

    def sizeHint(self) -> QSize:
        return QSize(232, 44)

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        body = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        edge = theme.ACCENT if on else theme.BORDER
        if self.hasFocus():
            painter.setPen(QPen(theme.color(theme.TEXT), 2))
        else:
            painter.setPen(QPen(theme.color(edge), 1.5))
        painter.setBrush(theme.color("#123240" if on else theme.RAISED))
        painter.drawRoundedRect(body, body.height() / 2, body.height() / 2)

        track = QRectF(body.x() + 7, body.center().y() - 13, 50, 26)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.ACCENT if on else theme.BORDER))
        painter.drawRoundedRect(track, 13, 13)
        knob = track.right() - 13 if on else track.left() + 13
        painter.setBrush(theme.color(theme.TEXT if enabled else theme.FAINT))
        painter.drawEllipse(QPointF(knob, track.center().y()), 10, 10)

        painter.setFont(theme.font(13, QFont.Weight.Bold))
        painter.setPen(theme.color(theme.ACCENT if on else theme.TEXT if enabled else theme.FAINT))
        text_rect = body.adjusted(68, 0, -10, 0)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            "Controle LIGADO" if on else "Controle desligado",
        )
