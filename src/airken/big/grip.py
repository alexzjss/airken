"""O que a mão pede no modo do olhar: clicar, pegar e soltar, contar. Onde ela está não importa."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from airken.big.hands import Seen
from airken.gestures.features import FIST_OFF, FIST_ON

TOUCH, APART = 0.27, 0.48  # polegar à ponta do dedo, em palmas
FREE = 0.45  # os outros dedos: num punho o polegar também encosta no indicador
SURE = 0.05  # s
READY = 0.10  # s de dedos separados antes de valer: a mão que chega fechada não pede nada
LOST = 0.25
STAY = 0.06  # m que o punho pode andar e ainda ser um clique
QUICK = 0.60  # s de punho que ainda valem como clique
COUNT_FOR = 0.35
STRAIGHT, CURLED = 0.70, 0.42


@dataclass(frozen=True, slots=True)
class Ask:
    kind: Literal["", "click", "right", "take", "drop"] = ""
    back: float = 0.0  # s desde a decisão
    still: bool = True  # em ``drop``: rápido e no lugar
    moved: float = 0.0  # m para cima, em ``drop``


class Grip:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._t = -math.inf
        self._free: float | None = None
        self._touch: tuple[str, float] | None = None
        self._armed = False
        self._fist: tuple[float, float, float] | None = None  # quando, x e y em metros
        self._closing: float | None = None
        self._count: tuple[int, float] = (0, 0.0)
        self._told = 0

    @property
    def closed(self) -> bool:
        return self._fist is not None

    def void(self) -> None:
        """Este punho já serviu a outro gesto."""
        self._fist = self._closing = None
        self._armed, self._free = False, None

    def update(self, t: float, seen: list[Seen]) -> Ask:
        if len(seen) != 1:
            if len(seen) > 1 or t - self._t > LOST:
                self.reset()
            return Ask()
        if t - self._t > LOST:
            self.reset()
        self._t = t
        f = seen[0].f
        x, y = seen[0].x / f.scale, seen[0].y / f.scale
        if self._fist is not None:
            if f.openness < FIST_OFF:
                return Ask()
            since, x0, y0 = self._fist
            self.void()
            still = t - since <= QUICK and math.hypot(x - x0, y - y0) < STAY
            return Ask("drop", t - since, still, y0 - y)
        apart = min(f.pinch_index, f.pinch_middle) > APART and f.openness > FIST_OFF
        if apart:
            self._free = self._free if self._free is not None else t
            self._armed = self._armed or t - self._free >= READY
            self._touch = self._closing = None
            return Ask()
        self._free = None
        if not self._armed:
            return Ask()
        if f.openness < FIST_ON:
            self._touch = None
            self._closing = self._closing if self._closing is not None else t
            if t - self._closing >= SURE:
                self._fist, self._armed = (self._closing, x, y), False
                return Ask("take", t - self._closing + 0.1)
            return Ask()
        self._closing = None
        middle, ring, pinky = f.fingers[1:]
        kind = ""
        if f.pinch_index < TOUCH and f.pinch_index <= f.pinch_middle:
            kind = "click" if max(middle, ring, pinky) > FREE else ""
        elif f.pinch_middle < TOUCH:
            kind = "right" if max(ring, pinky) > FREE else ""
        if not kind:
            self._touch = None
            return Ask()
        if self._touch is None or self._touch[0] != kind:
            self._touch = kind, t
        if t - self._touch[1] < SURE:
            return Ask()
        since, self._touch, self._armed = self._touch[1], None, False
        return Ask(kind, t - since + 0.1)

    def count(self, t: float, seen: list[Seen]) -> int:
        """Um a quatro dedos erguidos, parados; uma vez por pose."""
        n = 0
        if len(seen) == 1 and seen[0].f.upright > 0.45:
            up = [v > STRAIGHT for v in seen[0].f.fingers]
            down = [v < CURLED for v in seen[0].f.fingers]
            thumb_in = seen[0].f.side < 0.45
            for k in range(1, 5):
                if all(up[:k]) and all(down[k:]) and (k < 4 or thumb_in):
                    n = k
        if n != self._count[0]:
            self._count, self._told = (n, t), 0
        if not n or self._told or t - self._count[1] < COUNT_FOR:
            return 0
        self._told = n
        return n
