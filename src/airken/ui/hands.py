"""As mãos animadas que ensinam os gestos, no mesmo traço de luz do resto da interface."""

from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from airken.catalog import Gesture, Key
from airken.handmodel import Pose, joints

from . import holo, theme
from .widgets import CONNECTIONS

TIPS = (4, 8, 12, 16, 20)
SPAN = 0.21  # metros que cabem no lado menor da figura
FRAME_MS = 33
STEPS = 24  # quantização da mistura de poses: o cálculo fica em cache
CENTER = np.array([0.004, -0.085])  # meio da mão aberta


def sample(clip: tuple[Key, ...], seconds: float) -> tuple[np.ndarray, Key, float]:
    """Pontos da mão (metros, em volta do meio), o instante de chegada e quanto falta (0..1)."""
    seconds %= sum(key.secs for key in clip)
    before = clip[-1]
    for key in clip:
        if seconds < key.secs:
            break
        seconds -= key.secs
        before = key
    u = min(seconds / key.secs, 1.0)
    s = u * u * (3 - 2 * u)
    points = joints(before.pose, key.pose, round(s * STEPS) / STEPS)[:, :2] - CENTER
    turn = math.radians(before.turn + (key.turn - before.turn) * s)
    if turn:
        c, n = math.cos(turn), math.sin(turn)
        points = points @ np.array([[c, n], [-n, c]])
    shift = (before.x + (key.x - before.x) * s, before.y + (key.y - before.y) * s)
    return points + shift, key, s


def still(clip: tuple[Key, ...]) -> float:
    """Um instante que resume o gesto: o meio da chave mais longa entre as que têm toque."""
    marked = [key for key in clip if key.spark] or list(clip)
    best = max(marked, key=lambda key: key.secs)
    return sum(key.secs for key in clip[: clip.index(best)]) + best.secs * 0.7


def draw_points(
    painter: QPainter, points: np.ndarray, rect: QRectF, *, span: float = SPAN, alpha: int = 200,
    spark: tuple[int, ...] = (), tone: str = "", mirror: bool = False,
) -> None:  # fmt: skip
    tone = tone or theme.ACCENT
    size = min(rect.width(), rect.height()) / span
    sign = -1 if mirror else 1
    middle = rect.center()
    spots = [middle + QPointF(sign * float(x) * size, float(y) * size) for x, y in points]
    thin = max(size * 0.0022, 1.2)
    for a, b in CONNECTIONS:
        holo.stroke(
            painter, lambda a=a, b=b: painter.drawLine(spots[a], spots[b]), tone, thin, alpha
        )
    painter.setPen(Qt.PenStyle.NoPen)
    for index, spot in enumerate(spots):
        tip = index in TIPS
        painter.setBrush(theme.color(theme.TEXT if tip else tone, 255 if alpha > 150 else alpha))
        side = thin * (1.5 if tip else 1.0)
        painter.drawEllipse(spot, side, side)
    if spark:
        spot = sum((spots[i] for i in spark), QPointF()) / len(spark)
        holo.glow(painter, spot, size * 0.032, tone, 210)


def draw_pose(painter: QPainter, pose: Pose, rect: QRectF, **options) -> None:
    draw_points(painter, joints(pose)[:, :2] - CENTER, rect, **options)


def _figure(painter: QPainter, name: str, rect: QRectF, seconds: float) -> None:
    """Rosto, corpo e telas: poucas linhas, com o movimento que importa."""
    side = min(rect.width(), rect.height())
    c, u = rect.center(), side / 100
    wave = math.sin(seconds * 2.2)
    at = lambda x, y: c + QPointF(x * u, y * u)  # noqa: E731
    line = lambda a, b, w=2.4: holo.stroke(  # noqa: E731
        painter, lambda: painter.drawLine(a, b), theme.ACCENT, w * max(u, 0.6), 210
    )
    if name == "head":
        turn = 14 * wave
        head = QRectF(at(-19, -30), at(19, 20))
        holo.stroke(painter, lambda: painter.drawEllipse(head), theme.ACCENT, 2.4 * u, 210)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.TEXT))
        for x in (-7, 7):
            painter.drawEllipse(at(x + turn * 0.75, -9), 2.2 * u, 2.2 * u)
        line(at(turn * 1.05, -4), at(turn * 1.3, 3))
        line(at(-7, 24), at(-24, 38))
        line(at(7, 24), at(24, 38))
        way = 1 if turn > 0 else -1
        holo.glow(painter, at(38 * way, -5), 9 * u, theme.ACCENT, round(170 * abs(wave)))
    elif name == "body":
        cross = (wave + 1) / 2
        holo.stroke(painter, lambda: painter.drawEllipse(at(0, -30), 10 * u, 11 * u),
                    theme.ACCENT, 2.4 * u, 210)  # fmt: skip
        line(at(-20, -12), at(20, -12))
        line(at(0, -12), at(0, 32))
        for sign in (-1, 1):
            elbow = at(sign * (26 - 4 * cross), 10)
            line(at(sign * 20, -12), elbow)
            line(elbow, at(sign * (30 - 46 * cross), 30 - 28 * cross))
    else:  # apps
        for index, (x, y) in enumerate(((-22, -16), (22, -16), (0, 18))):
            box = QRectF(at(x - 17, y - 12), at(x + 17, y + 12))
            on = int(seconds / 0.9) % 3 == index
            painter.setPen(holo.pen(theme.ACCENT if on else theme.LINE, 2 * u))
            painter.setBrush(theme.color(theme.ACCENT, 46 if on else 0))
            painter.drawRoundedRect(box, 3 * u, 3 * u)


def draw_gesture(painter: QPainter, gesture: Gesture, rect: QRectF, seconds: float,
                 *, dim: bool = False) -> None:  # fmt: skip
    if gesture.figure:
        painter.setOpacity(0.4 if dim else 1)
        _figure(painter, gesture.figure, rect, seconds)
        painter.setOpacity(1)
        return
    if gesture.points:
        points = np.array(gesture.points)
        draw_points(painter, points, rect, span=SPAN + 0.02, alpha=80 if dim else 200)
        return
    points, key, near = sample(gesture.clip, seconds)
    alpha = 80 if dim else 200
    span = SPAN + 0.02
    if gesture.other is not None:
        half = rect.width() / 2
        left = QRectF(rect.x(), rect.y(), half, rect.height())
        draw_pose(painter, gesture.other, left, span=span, alpha=alpha * 6 // 10, mirror=True)
        rect = QRectF(rect.x() + half, rect.y(), half, rect.height())
    spark = key.spark if near > 0.6 and not dim else ()
    draw_points(painter, points, rect, span=span, alpha=alpha, spark=spark)


class HandClip(QWidget):
    """Uma mão que repete o gesto. Parada, mostra o instante que o resume."""

    def __init__(self, gesture: Gesture | None = None, *, playing: bool = False) -> None:
        super().__init__()
        self.gesture = gesture
        self.dim = False
        self._start = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.update)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(80, 80)
        self._playing = False
        self.play(playing)

    def sizeHint(self) -> QSize:
        return QSize(150, 120)

    def set_gesture(self, gesture: Gesture | None) -> None:
        if gesture is not self.gesture:
            self.gesture = gesture
            self._start = time.monotonic()
            self.setAccessibleName(gesture.title if gesture else "")
            self.update()

    def play(self, on: bool) -> None:
        if on == self._playing:
            return
        self._playing = on
        self._start = time.monotonic()
        if on and self.isVisible():
            self._timer.start()
        elif not on:
            self._timer.stop()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._playing:
            self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def paintEvent(self, event) -> None:
        if self.gesture is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._playing:
            seconds = time.monotonic() - self._start
        else:
            seconds = still(self.gesture.clip) if self.gesture.clip else 0.6
        draw_gesture(painter, self.gesture, QRectF(self.rect()), seconds, dim=self.dim)
