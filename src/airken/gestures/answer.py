"""Sim e não: polegar para cima ou para baixo, ou a cabeça que acena.

O polegar vale segurado, com os outros dedos fechados. A cabeça só é ouvida quando há uma pergunta
na tela, porque acenar é o que todo mundo faz conversando.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.gestures.features import extract
from airken.types import Face, HandFrame

HOLD = 0.7  # s
LOST = 0.15
STEEP = 0.82  # cosseno: até ~35 graus da vertical
LONG = 0.42  # palmas da base à ponta do polegar
SHUT = 0.42  # extensão dos outros dedos
SEEN = 0.2  # s segurando até a tela dizer o que vai acontecer

NOD, SHAKE = 5.0, 8.0  # graus de cada ida
WITHIN = 2.0  # s para quatro idas e voltas
TURNS = 4


class Thumb:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._way = ""
        self._since = self._seen = -math.inf
        self._fired = False

    @property
    def way(self) -> str:
        """O que está sendo dito, antes de valer: ``yes``, ``no`` ou nada."""
        return self._way if self._way and self._seen - self._since >= SEEN else ""

    @property
    def done(self) -> bool:
        return self._fired

    def update(self, frame: HandFrame) -> str:
        t, way = frame.t, _thumb(frame)
        if way and way == self._way:
            self._seen = t
        elif way:
            self._way, self._since, self._seen, self._fired = way, t, t, False
        elif self._way and t - self._seen > LOST:
            self.reset()
        if self._fired or not self._way or self._seen - self._since < HOLD:
            return ""
        self._fired = True
        return self._way


def _thumb(frame: HandFrame) -> str:
    if len(frame.hands) != 1:
        return ""
    hand = frame.hands[0]
    f = extract(hand, frame.aspect)
    if f is None or max(f.fingers) > SHUT:
        return ""
    points = np.asarray(hand.points, dtype=float)[:, :2] * (frame.aspect, 1.0)
    palm = float(np.linalg.norm(points[[5, 9, 17]] - points[0], axis=1).mean())
    along = points[4] - points[2]
    length = float(np.linalg.norm(along))
    if length < LONG * palm:
        return ""
    steep = -along[1] / length
    # A ponta também passa de todos os nós dos dedos: um punho comum tem o polegar atravessado
    knuckles = points[[5, 6, 9, 10, 13, 17], 1]
    if steep > STEEP and points[4, 1] < knuckles.min() - 0.15 * palm:
        return "yes"
    if steep < -STEEP and points[4, 1] > knuckles.max() + 0.15 * palm:
        return "no"
    return ""


class Nod:
    """Quatro idas e voltas seguidas no mesmo eixo: para cima e para baixo é sim."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._axes = [_Swing(SHAKE), _Swing(NOD)]
        self._t = -math.inf

    def update(self, t: float, face: Face | None) -> str:
        if face is None or t <= self._t:
            return ""
        if t - self._t > 0.6:
            self.reset()
        self._t = t
        no, yes = (
            swing.update(t, value)
            for swing, value in zip(self._axes, (face.yaw, face.pitch), strict=True)
        )
        if yes == no:
            return ""
        self.reset()
        return "yes" if yes else "no"


class _Swing:
    def __init__(self, size: float) -> None:
        self._size = size
        self._edge: float | None = None
        self._way = 0
        self._turns: deque[float] = deque(maxlen=TURNS)

    def update(self, t: float, value: float) -> bool:
        if self._edge is None:
            self._edge = value
        moved = value - self._edge
        if self._way and moved * self._way >= 0:
            self._edge = value
        elif abs(moved) >= self._size:
            self._way, self._edge = (1 if moved > 0 else -1), value
            self._turns.append(t)
            return len(self._turns) == TURNS and t - self._turns[0] <= WITHIN
        return False
