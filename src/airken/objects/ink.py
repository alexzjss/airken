"""Riscos por cima da tela, enquanto o modo de desenho está aberto."""

from __future__ import annotations

import math

STEP = 0.0015  # alturas de tela entre pontos guardados
MOST = 60_000  # pontos ao todo

Point = tuple[float, float]


class Ink:
    """Quem desenha e quem pinta estão em threads diferentes: as listas prontas não mudam."""

    def __init__(self) -> None:
        self.done: tuple[tuple[Point, ...], ...] = ()
        self.live: tuple[Point, ...] = ()
        self.revision = 0  # muda a cada traço, para a tela saber que precisa pintar
        self.aspect = 16 / 9

    @property
    def empty(self) -> bool:
        return not self.done and not self.live

    def start(self, x: float, y: float) -> None:
        self.end()
        self.live = ((x, y),)
        self.revision += 1

    def move(self, x: float, y: float) -> None:
        if not self.live:
            return
        lx, ly = self.live[-1]
        if math.hypot((x - lx) * self.aspect, y - ly) >= STEP and len(self.live) < MOST:
            self.live = (*self.live, (x, y))
            self.revision += 1

    def end(self) -> None:
        if self.live:
            self.done, self.live = (*self.done, self.live), ()
            while sum(map(len, self.done)) > MOST:
                self.done = self.done[1:]
            self.revision += 1

    @property
    def size(self) -> float:
        """Do traço em curso: o maior afastamento do ponto onde começou."""
        if not self.live:
            return math.inf
        x0, y0 = self.live[0]
        return max(math.hypot((x - x0) * self.aspect, y - y0) for x, y in self.live)

    def undo(self) -> None:
        self.live, self.done = (), self.done if self.live else self.done[:-1]
        self.revision += 1

    def clear(self) -> None:
        self.live, self.done = (), ()
        self.revision += 1
