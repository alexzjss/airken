"""O desenho do anel, dos ícones e dos textos dos menus: na tela, na prévia e no editor."""

from __future__ import annotations

import math

from PySide6.QtCore import QFileInfo, QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFileIconProvider

from airken.types import Option, StageView

from . import holo, icons, theme

RING_RADIUS = 0.145  # alturas da tela, até o centro das opções
BUBBLE = 0.042


def text_in(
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


class Ring:
    def __init__(self) -> None:
        self._known: dict[str, QPixmap] = {}
        self._provider = QFileIconProvider()

    def paint(
        self, painter: QPainter, view: StageView, center: QPointF, height: float, size: float = 1.0
    ) -> None:
        """O anel de ``view``. ``height`` é a da tela; ``size``, o tamanho dos textos."""
        radius, bubble = RING_RADIUS * height, BUBBLE * height
        outer, inner = radius + bubble + 16, radius - bubble - 12
        count = max(len(view.options), 1)
        chosen = view.options[view.selected] if 0 <= view.selected < count else None
        painter.setPen(QPen(theme.color(theme.LINE), 1))
        painter.setBrush(theme.color(theme.BG, theme.glass(218)))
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
        area = QRectF(center.x() - inner + 12, center.y() - 24 * size, 2 * inner - 24, 48 * size)
        text_in(painter, area, text, (18 if chosen else 14) * size,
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
        self.icon(painter, option, icon, on)
        line = QRectF(spot.x() - size * 1.05, spot.y() + size * 0.36, 2.1 * size, size * 0.42)
        faint = theme.GLASS > 0.85  # com o fundo ralo, o rótulo precisa de toda a luz
        tone = theme.MUTED if faint and not on else theme.TEXT
        text_in(painter, line, option.label, max(size * 0.27, 11), tone, fit=True, halo=not faint)

    def icon(self, painter: QPainter, option: Option, area: QRectF, on: bool) -> None:
        if option.path:
            pixmap = self._of(option.path)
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

    def _of(self, path: str) -> QPixmap:
        if path not in self._known:
            if len(self._known) > 200:
                self._known.clear()
            self._known[path] = self._provider.icon(QFileInfo(path)).pixmap(64, 64)
        return self._known[path]
