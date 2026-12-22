"""Empurrar e puxar a mão, só enquanto há um menu ou uma pergunta aberta.

A câmera quase não vê profundidade: o que se mede é a mão crescer ou encolher na imagem. Isso
também acontece sem querer, uma ou duas vezes por minuto de uso, então aqui nada age sozinho.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.types import Hand, HandFrame

WINDOW = 0.40  # s
PUSH, PULL = 1.30, 1.25  # quanto a mão cresce ou encolhe na janela
LEAN = 1.12  # daqui a tela já diz o que vai acontecer
ASIDE = 0.06  # m; quem anda para o lado está escolhendo, não empurrando
SETTLE = 0.5  # s de menu aberto antes de valer; abrir já mexe a mão
AGAIN = 0.8


class Reach:
    def __init__(self) -> None:
        self._trail: deque[tuple[float, float, float, float]] = deque()
        self._since: float | None = None
        self._free = -math.inf
        self.lean = ""  # para onde a mão começou a ir

    def forget(self) -> None:
        self._trail.clear()
        self._since = None

    def update(self, frame: HandFrame) -> str:
        """``push``, ``pull`` ou nada."""
        t, self.lean = frame.t, ""
        if self._since is None:
            self._since = t
        size = _size(frame.hands[0], frame.aspect) if len(frame.hands) == 1 else 0.0
        if not size:
            self._trail.clear()
            return ""
        x, y = np.asarray(frame.hands[0].points, dtype=float)[[0, 5, 9, 17], :2].mean(axis=0)
        self._trail.append((t, size, x * frame.aspect, y))
        while self._trail[0][0] < t - WINDOW:
            self._trail.popleft()
        if t - self._since < SETTLE or t < self._free or len(self._trail) < 5:
            return ""
        now = sorted(s for _, s, _, _ in list(self._trail)[-3:])[1]  # um quadro ruim não decide
        start = sorted(s for _, s, _, _ in list(self._trail)[:3])[1]
        self.lean = "push" if now >= LEAN * start else "pull" if now * LEAN <= start else ""
        name = "push" if now >= PUSH * start else "pull" if now * PULL <= start else ""
        _, _, x0, y0 = self._trail[0]
        if not name or math.hypot(self._trail[-1][2] - x0, y - y0) / now > ASIDE:
            return ""
        self._free = t + AGAIN
        self._trail.clear()
        return name


def _size(hand: Hand, aspect: float) -> float:
    """Alturas de imagem por metro: não muda ao fechar nem ao inclinar a mão."""
    image = np.asarray(hand.points, dtype=float)[:, :2] * (aspect, 1.0)
    flat = np.asarray(hand.world, dtype=float)[:, :2]
    spread = float(np.linalg.norm(flat - flat.mean(axis=0)))
    seen = float(np.linalg.norm(image - image.mean(axis=0)))
    return seen / spread if spread > 1e-3 and math.isfinite(seen) else 0.0
