"""O gesto largo: duas mãos fechadas que se abrem para cima e para fora, ou que se recolhem.

É rápido, borra a imagem e as mãos somem por um instante. Por isso contam só o começo e o fim.
"""

from __future__ import annotations

import math
from typing import Literal

from airken.big.hands import Seen, gap

# Medidas em quem fez o gesto à vontade: fechadas a 10-23 cm, abertas a 25-38 cm
CLOSED, OPENED = 0.60, 0.80  # abertura da mão
NEAR, FAR = 0.24, 0.25  # m entre as mãos
RISE, DROP = 0.05, 0.05  # m
WITHIN = 0.80  # s entre uma ponta do gesto e a outra
OPEN_FOR = 0.15  # s de mãos abertas para poder recolhê-las
HOLD = 0.06  # s na ponta final: um quadro ruim não basta
AGAIN = 0.45


class Burst:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._closed: tuple[float, float] | None = None  # quando e a altura das mãos
        self._opened: tuple[float, float, float] | None = None  # começo, fim e altura
        self._since: tuple[str, float] | None = None
        self._quiet = -math.inf

    def update(self, t: float, seen: list[Seen]) -> Literal["", "spread", "gather"]:
        if self._closed is not None and t - self._closed[0] > WITHIN:
            self._closed = None
        if self._opened is not None and t - self._opened[1] > WITHIN:
            self._opened = None
        if not seen or len(seen) > 2:
            return ""
        height = sum(s.y for s in seen) / len(seen)
        scale = sum(s.f.scale for s in seen) / len(seen)
        flat = all(s.flat(True) and s.f.openness > OPENED for s in seen)
        shut = min(s.f.openness for s in seen) < CLOSED and not flat
        apart = gap(*seen) if len(seen) == 2 else None
        # Uma das mãos pode ter saído da imagem; sozinha, ela só completa o que as duas começaram
        ended = ""
        if flat and self._closed is not None and (apart is None or apart > FAR):
            if self._closed[1] - height > RISE * scale:
                ended = "spread"
        elif shut and self._opened is not None and (apart is None or apart < NEAR + 0.03):
            since, until, was = self._opened
            if until - since >= OPEN_FOR and height - was > DROP * scale:
                ended = "gather"
        if ended:
            if self._since is None or self._since[0] != ended:
                self._since = (ended, t)
        else:
            self._since = None
        fired = bool(ended) and t - self._since[1] >= HOLD - 1e-6 and t >= self._quiet
        if apart is not None:
            if flat and apart > FAR:
                since = self._opened[0] if self._opened is not None else t
                self._opened = (since, t, height)
            elif shut and apart < NEAR:
                self._closed = (t, height)
        if not fired:
            return ""
        self._since, self._quiet = None, t + AGAIN
        if ended == "spread":
            self._closed = None
        else:
            self._opened = None
        return ended
