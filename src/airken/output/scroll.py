"""Rolagem contínua com embalo de celular. Sem relógio próprio."""

from __future__ import annotations

import math

from airken.output.motion import CameraClock

INERTIA_SECONDS = 0.325  # constante de tempo do embalo do iOS e do Android
MIN_START = 2.0  # cliques/s; abaixo disso o dedo parou, não lançou
MIN_KEEP = 0.4  # cliques/s; mais lento que isso só arrasta o fim
MAX_SPEED = 60.0
CARRY_SECONDS = 0.5  # toque mais longo que isso é outra rolagem, não um novo impulso
MAX_SPREAD = 0.05

Delta = tuple[float, float]


class Spreader:
    """Entrega cada quantidade ao longo de um intervalo de câmera, sem perder nada."""

    def __init__(self) -> None:
        self._clock = CameraClock()
        self._fed = -math.inf
        self._at = 0.0
        self._left: Delta = (0.0, 0.0)
        self._remaining = 0.0  # segundos até entregar tudo

    @property
    def active(self) -> bool:
        return self._left != (0.0, 0.0)

    def feed(self, t: float, dx: float, dy: float = 0.0) -> None:
        if t - self._fed < 0.15:
            self._clock.add(t - self._fed)
        self._fed = t
        if not self.active:
            self._at = t
        self._left = (self._left[0] + dx, self._left[1] + dy)
        self._remaining = min(self._clock.interval, MAX_SPREAD)

    def advance(self, t: float) -> Delta:
        elapsed, self._at = max(t - self._at, 0.0), t
        if not self.active or elapsed == 0.0:
            return 0.0, 0.0
        if elapsed >= self._remaining - 1e-6:
            return self.take()
        share = elapsed / self._remaining
        self._remaining -= elapsed
        out = (self._left[0] * share, self._left[1] * share)
        self._left = (self._left[0] - out[0], self._left[1] - out[1])
        return out

    def take(self) -> Delta:
        """Tudo o que falta, de uma vez."""
        out, self._left = self._left, (0.0, 0.0)
        return out


class ScrollMotion:
    def __init__(self) -> None:
        self._spread = Spreader()
        self._velocity: Delta = (0.0, 0.0)  # embalo, em cliques/s
        self._tau = INERTIA_SECONDS
        self._at = 0.0
        self._carried: Delta = (0.0, 0.0)  # embalo interrompido pelo último toque
        self._touched = -math.inf

    @property
    def active(self) -> bool:
        return self._spread.active or self._velocity != (0.0, 0.0)

    def touch(self, t: float) -> None:
        self._carried, self._velocity = self._velocity, (0.0, 0.0)
        self._touched = t

    def feed(self, t: float, dx: float, dy: float) -> None:
        self._velocity = (0.0, 0.0)
        self._spread.feed(t, dx, dy)

    def fling(self, t: float, vx: float, vy: float, inertia: float) -> None:
        speed = math.hypot(vx, vy)
        carried, self._carried = self._carried, (0.0, 0.0)
        if inertia <= 0 or speed < MIN_START:
            return
        # Impulsos seguidos no mesmo sentido somam, como no celular
        same_way = vx * carried[0] + vy * carried[1] > 0
        if same_way and t - self._touched < CARRY_SECONDS:
            vx, vy = vx + carried[0], vy + carried[1]
            speed = math.hypot(vx, vy)
        scale = min(MAX_SPEED / speed, 1.0)
        self._velocity = (vx * scale, vy * scale)
        self._tau = INERTIA_SECONDS * inertia
        self._at = t

    def stop(self) -> None:
        self._spread.take()
        self._velocity = self._carried = (0.0, 0.0)

    def advance(self, t: float) -> Delta:
        if self._spread.active:
            self._at = t  # o embalo continua de onde os dedos pararam, sem somar velocidades
            return self._spread.advance(t)
        elapsed, self._at = max(t - self._at, 0.0), t
        vx, vy = self._velocity
        if (vx, vy) == (0.0, 0.0):
            return 0.0, 0.0
        decay = math.exp(-elapsed / self._tau)
        travel = self._tau * (1 - decay)
        self._velocity = (vx * decay, vy * decay)
        if math.hypot(*self._velocity) < MIN_KEEP:
            self._velocity = (0.0, 0.0)
        return vx * travel, vy * travel
