"""A linguagem visual do airken: luz azul fina sobre vidro escuro, e poucas palavras.

Todo elemento da tela sai destas formas. O símbolo são dois arcos que quase se fecham em volta de
um ponto: polegar e indicador prestes a pinçar. Fechados, é um clique. Marcas de grau só aparecem
onde medem algo ou dizem que o anel está ativo; brilho, só no que está escolhido.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen, QRadialGradient

from . import theme

HALO = "#04080c"  # contorno escuro: o traço precisa aparecer também sobre janelas claras


def pen(hex_code: str, width: float, alpha: int = 255) -> QPen:
    result = QPen(theme.color(hex_code, alpha), width)
    result.setCapStyle(Qt.PenCapStyle.RoundCap)
    result.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return result


def stroke(painter: QPainter, draw, hex_code: str, width: float, alpha: int = 255) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for each in (pen(HALO, width + 2.4, alpha * 130 // 255), pen(hex_code, width, alpha)):
        painter.setPen(each)
        draw()


def ring(painter, center: QPointF, radius: float, hex_code, width, alpha: int = 255) -> None:
    stroke(painter, lambda: painter.drawEllipse(center, radius, radius), hex_code, width, alpha)


def arc(
    painter, radius: float, start: float, span: float, hex_code, width,
    alpha: int = 255, center: QPointF | None = None,
) -> None:  # fmt: skip
    """Graus como no Qt: zero à direita, anti-horário."""
    if span == 0:
        return
    center = center or QPointF(0, 0)
    rect = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
    a, b = round(start * 16), round(span * 16)
    stroke(painter, lambda: painter.drawArc(rect, a, b), hex_code, width, alpha)


def glow(painter: QPainter, center: QPointF, radius: float, hex_code: str, alpha: int) -> None:
    light = QRadialGradient(center, radius)
    light.setColorAt(0, theme.color(hex_code, alpha))
    light.setColorAt(1, theme.color(hex_code, 0))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(light)
    painter.drawEllipse(center, radius, radius)


def ticks(
    painter: QPainter, center: QPointF, radius: float, length: float, count: int,
    hex_code: str, alpha: int = 255, *, start: float = 0.0, sweep: float = 360.0, lit: float = 0.0,
) -> None:  # fmt: skip
    """Marcas para dentro do raio, em sentido horário a partir do alto; ``lit`` acende uma parte."""
    whole = sweep >= 360
    for index in range(count):
        part = index / (count if whole else max(count - 1, 1))
        angle = math.radians(start + part * sweep)
        way = QPointF(math.sin(angle), -math.cos(angle))
        on = lit > 0 and part <= lit
        painter.setPen(pen(theme.ACCENT if on else hex_code, 1.6 if on else 1.1,
                           255 if on else alpha))  # fmt: skip
        painter.drawLine(center + way * radius, center + way * (radius - length))


def glass(
    painter: QPainter, rect: QRectF, hex_code: str = "", *, radius: float = 10,
    alpha: int = 236, on: bool = True,
) -> None:  # fmt: skip
    """Vidro escuro com a linha fina e quatro cantos acesos."""
    hex_code = hex_code or theme.ACCENT
    painter.setPen(QPen(theme.color(hex_code if on else theme.LINE, 90 if on else 200), 1))
    painter.setBrush(theme.color(theme.BG, theme.glass(alpha)))
    painter.drawRoundedRect(rect, radius, radius)
    if on:
        corners(painter, rect, radius, hex_code)


def corners(painter: QPainter, rect: QRectF, radius: float, hex_code: str, width=2.0) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(pen(hex_code, width))
    d = 2 * radius
    for x, y, start in (
        (rect.right() - d, rect.top(), 0),
        (rect.left(), rect.top(), 90),
        (rect.left(), rect.bottom() - d, 180),
        (rect.right() - d, rect.bottom() - d, 270),
    ):
        painter.drawArc(QRectF(x, y, d, d), start * 16, 90 * 16)


def write(
    painter: QPainter, rect: QRectF, text: str, size: float, tone: str = "", *,
    number: bool = False, bold: bool = True, left: bool = False, spacing: float = 0.0,
) -> None:  # fmt: skip
    if not text:
        return
    font = theme.hud(round(size)) if number else theme.font(round(size))
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    if spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    painter.setFont(font)
    painter.setPen(theme.color(tone or theme.TEXT))
    side = Qt.AlignmentFlag.AlignLeft if left else Qt.AlignmentFlag.AlignHCenter
    text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, round(rect.width()))
    painter.drawText(rect, int(side | Qt.AlignmentFlag.AlignVCenter), text)


def dial(
    painter: QPainter, center: QPointF, radius: float, value: float, reading: str, caption: str,
    tone: str = "",
) -> None:  # fmt: skip
    """Mostrador de um valor de 0 a 1, com 270 graus de curso e a abertura embaixo."""
    tone = tone or theme.ACCENT
    value = min(max(value, 0.0), 1.0)
    painter.setPen(QPen(theme.color(theme.LINE, 220), 1))
    painter.setBrush(theme.color(theme.BG, theme.glass(228)))
    painter.drawEllipse(center, radius, radius)
    ticks(painter, center, radius - 7, 7, 46, theme.MUTED, 110, start=-135, sweep=270, lit=value)
    inner = radius * 0.76
    arc(painter, inner, 225, -270, theme.LINE, 3, center=center)
    if value > 0:
        arc(painter, inner, 225, -270 * value, tone, 4.5, center=center)
    angle = math.radians(-135 + 270 * value)
    tip = center + QPointF(math.sin(angle), -math.cos(angle)) * inner
    glow(painter, tip, radius * 0.16, tone, 130)
    painter.setBrush(theme.color(theme.TEXT))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(tip, 4, 4)
    middle = QRectF(center.x() - inner * 0.8, center.y() - radius * 0.32, inner * 1.6, radius * 0.5)
    write(painter, middle, reading, radius * 0.42, number=True)
    low = QRectF(center.x() - inner * 0.8, center.y() + radius * 0.5, inner * 1.6, radius * 0.26)
    write(painter, low, caption.upper(), max(radius * 0.14, 11), theme.MUTED, spacing=1.2)


def symbol(
    painter: QPainter, center: QPointF, radius: float, *, on: bool = True, plain: bool = False,
    close: float = 0.0, tone: str = "",
) -> None:  # fmt: skip
    """Dois arcos em volta de um ponto. ``close`` de 0 a 1 fecha a pinça; ``plain`` sem marcas."""
    tone = tone or (theme.ACCENT if on else theme.MUTED)
    half = 58 + 32 * close
    width = radius * (0.24 if plain else 0.15)
    size = radius * (0.86 if plain else 0.66)
    if not plain:
        painter.setPen(pen(tone, radius * 0.035, 150 if on else 90))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(center, radius, radius)
        for index in range(36):
            angle = math.radians(index * 10)
            way = QPointF(math.cos(angle), math.sin(angle))
            major = index % 9 == 0
            painter.setPen(pen(tone, radius * (0.05 if major else 0.03), 230 if major else 120))
            painter.drawLine(
                center + way * radius * 0.94, center + way * radius * (0.82 if major else 0.88)
            )
    painter.setBrush(Qt.BrushStyle.NoBrush)
    rect = QRectF(center.x() - size, center.y() - size, 2 * size, 2 * size)
    # Inclinado como a mão: o polegar embaixo à esquerda, o indicador em cima à direita
    for middle in (45, 225):
        painter.setPen(pen(tone, width))
        painter.drawArc(rect, round((middle - half) * 16), round(2 * half * 16))
    if on:
        glow(painter, center, size * 0.62, tone, 110)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.TEXT))
        core = radius * (0.24 if plain else 0.15)
        painter.drawEllipse(center, core, core)
