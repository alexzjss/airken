"""Virar o rosto para outra janela leva o teclado para ela.

Não estima para onde os olhos vão, só percebe que a cabeça parou, virou e parou de novo mais para
um lado. Por comparar duas paradas seguidas, não depende de saber qual é a posição "de frente".
"""

from __future__ import annotations

import statistics
from collections import deque
from typing import Literal

from airken.types import Face

WINDOW, STEADY = 0.40, 5.0  # s e graus: cabeça parada
FEWEST = 3
TURN = 9.0  # graus entre as duas paradas; ler uma janela inteira mexe menos que isso
PITCH = 14.0  # olhar o teclado ou o teto não é trocar de janela
FOLLOW = 0.1
GONE = 1.5  # s sem rosto: recomeça


class Gaze:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._recent: deque[tuple[float, float, float]] = deque()
        self._rest: tuple[float, float] | None = None

    def update(self, t: float, face: Face | None) -> Literal["", "left", "right"]:
        """``face`` só quando há leitura nova."""
        if self._recent and t - self._recent[-1][0] > GONE:
            self.reset()
        if face is None:
            return ""
        self._recent.append((t, face.yaw, face.pitch))
        while self._recent[0][0] < t - WINDOW:
            self._recent.popleft()
        yaws, pitches = ([p[i] for p in self._recent] for i in (1, 2))
        if len(yaws) < FEWEST or t - self._recent[0][0] < WINDOW * 0.6:
            return ""
        if max(yaws) - min(yaws) > STEADY or max(pitches) - min(pitches) > STEADY:
            return ""
        yaw, pitch = statistics.median(yaws), statistics.median(pitches)
        if self._rest is None:
            self._rest = (yaw, pitch)
            return ""
        turned, tilted = yaw - self._rest[0], pitch - self._rest[1]
        if abs(tilted) > PITCH:
            return ""  # está olhando para baixo: a parada anterior continua valendo
        if abs(turned) < TURN:
            self._rest = (self._rest[0] + FOLLOW * turned, self._rest[1] + FOLLOW * tilted)
            return ""
        self._rest = (yaw, pitch)
        return "right" if turned > 0 else "left"
