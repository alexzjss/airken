"""Rolagem com dois dedos: a página segue a mão como numa tela de toque.

No ar não dá para "levantar o dedo" sem esforço. Por isso, além de separar os dedos, um
impulso seguido de volta imediata também solta a página: a volta não desfaz a rolagem.
"""

from __future__ import annotations

import math

import numpy as np

from airken.gestures.pointer import Motion
from airken.types import Command, Scroll, ScrollEnd, ScrollStart

CLICKS_PER_METER = 130.0  # ~100 px por clique: 7 cm de mão passam ~900 px
START = 0.005  # m até escolher o eixo
RAIL = 1.7  # razão entre eixos acima da qual a rolagem trava em um deles
PAUSE = 0.25  # s parado até poder trocar de eixo
MIN_THROW, MAX_THROW = 0.12, 2.5  # m/s; abaixo do mínimo, soltar não embala
FLICK = 0.45  # m/s; só um impulso rápido tem direito a volta livre
FLICK_MEMORY = 0.35  # s entre o pico e a volta
BACK = 0.008  # m
REST_SPEED, REST = 0.05, 0.12


class Scroller:
    def __init__(self, motion: Motion):
        self._motion = motion
        self._begin(motion.pos)

    def _begin(self, ref: np.ndarray) -> None:
        self._ref = self._from = ref
        self._axes: np.ndarray | None = None
        self._moved_t = -math.inf
        self._peak = (0.0, -math.inf, np.zeros(2))  # m/s, quando, direção
        self.stroke = np.zeros(2)  # metros desde que os dedos tocaram ou pararam
        self.air = False
        self._still_t: float | None = None
        self._rested = False

    def update(self, t: float, factor: float) -> list[Command]:
        pos = self._motion.pos
        if self.air:
            return self._return(t, pos)
        self.stroke = pos - self._from
        delta = pos - self._ref
        size = float(np.linalg.norm(delta))
        if self._axes is None:
            if size >= START:
                both = np.abs(delta)
                self._axes = (both * RAIL > both[::-1]).astype(float)
                self._ref, self._moved_t = pos, t
            return []

        velocity = self._motion.velocity(t) * self._axes
        speed = float(np.linalg.norm(velocity))
        if speed > self._peak[0] or t - self._peak[1] > FLICK_MEMORY:
            self._peak = (speed, t, velocity / max(speed, 1e-9))
        top, when, way = self._peak
        back = -float(delta @ way)
        if top >= FLICK and t - when <= FLICK_MEMORY and back > 0:
            # Pode ser a volta de um impulso; segura até saber, para a página não recuar.
            if back < BACK:
                return []
            self.air, self._ref = True, pos
            return [_end(way * top * 0.8, factor)]

        if size < 4e-4:
            if t - self._moved_t > PAUSE:
                self._axes = None
                self._from = pos
            return []
        self._ref, self._moved_t = pos, t
        # O conteúdo acompanha a mão: para baixo mostra o topo (roda positiva); para a
        # direita mostra o que está à esquerda (roda horizontal negativa).
        x, y = delta * self._axes * CLICKS_PER_METER * factor
        return [Scroll(-float(x), float(y))] if x or y else []

    def _return(self, t: float, pos: np.ndarray) -> list[Command]:
        """Dedos no ar: volta a tocar ao repetir o impulso ou ao mover depois de parar."""
        if self._motion.speed > REST_SPEED:
            self._still_t = None
        elif self._still_t is None:
            self._still_t = t
        elif t - self._still_t >= REST and not self._rested:
            self._rested, self._ref = True, pos
        forward = float((pos - self._ref) @ self._peak[2])
        if not self._rested and forward < 0:
            self._ref = pos
        if (float(np.linalg.norm(pos - self._ref)) if self._rested else forward) < BACK:
            return []
        self._begin(self._ref)
        return [ScrollStart()]

    def finish(self, until: float, factor: float) -> list[Command]:
        """Os dedos começaram a se separar em ``until``; o que veio depois não conta."""
        if self.air:
            return []
        velocity = self._motion.velocity(until)
        if self._axes is None or np.linalg.norm(velocity * self._axes) < MIN_THROW:
            return [ScrollEnd()]
        return [_end(velocity * self._axes, factor)]


def _end(velocity: np.ndarray, factor: float) -> ScrollEnd:
    size = float(np.linalg.norm(velocity))
    x, y = velocity * min(1.0, MAX_THROW / max(size, 1e-9)) * CLICKS_PER_METER * factor
    return ScrollEnd(-float(x), float(y))
