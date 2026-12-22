"""Quanto a mão girou, como quem gira um botão, em graus; + é no sentido horário de quem a gira.

Vale nos dois jeitos de girar: com o braço apontado para a tela o giro aparece na imagem; com a
mão erguida ele é em torno do antebraço e só o 3D o vê. Por isso a conta soma as rotações entre
quadros vizinhos em torno dos dois eixos, em vez de medir um ângulo na imagem.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.types import Hand

TAU = 0.05  # s; o 3D treme mais que a imagem
GAP = 0.25  # s sem ver a mão: recomeça sem somar
JUMP = 35.0  # graus num quadro só: erro do rastreador


class Twist:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.angle = 0.0
        self._t: float | None = None
        self._frame: np.ndarray | None = None
        self._recent: deque[tuple[float, float]] = deque(maxlen=60)

    def since(self, t: float) -> float:
        """Quanto girou de ``t`` até agora."""
        start = next((a for when, a in self._recent if when >= t - 1e-6), self.angle)
        return self.angle - start

    def update(self, hand: Hand, t: float) -> float:
        frame = _basis(np.asarray(hand.world, dtype=float))
        if frame is None:
            return self.angle
        if self._t is None or self._frame is None or t - self._t > GAP:
            self._t, self._frame = t, frame
        else:
            alpha = 1 - math.exp(-(t - self._t) / TAU)
            smooth = _straighten(self._frame + alpha * (frame - self._frame))
            step = _turned(self._frame, smooth)
            if abs(step) < JUMP:
                self.angle += step
            self._t, self._frame = t, smooth
        self._recent.append((t, self.angle))
        return self.angle


def _basis(world: np.ndarray) -> np.ndarray | None:
    """Linhas: do pulso às juntas, do indicador ao mínimo, e a normal."""
    return _straighten(np.array([world[[5, 9, 13, 17]].mean(axis=0) - world[0],
                                 world[17] - world[5], np.zeros(3)]))  # fmt: skip


def _straighten(rows: np.ndarray) -> np.ndarray | None:
    along = rows[0]
    size = float(np.linalg.norm(along))
    if not size > 1e-6:
        return None
    along = along / size
    across = rows[1] - along * float(rows[1] @ along)
    size = float(np.linalg.norm(across))
    if not size > 1e-6:
        return None
    across = across / size
    return np.array([along, across, np.cross(along, across)])


def _turned(before: np.ndarray, after: np.ndarray) -> float:
    # Rotação pequena: a soma dos produtos vetoriais dá o eixo vezes o ângulo
    spin = sum(np.cross(a, b) for a, b in zip(before, after, strict=True)) / 2
    along = before[0]
    around = -float(spin @ along)  # o antebraço aponta para longe de quem gira
    aside = spin - along * float(spin @ along)
    return math.degrees(around + float(aside[2]))
