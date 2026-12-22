"""A cabeça como mouse: virar o rosto move o cursor; piscar devagar ou a mão clicam.

O movimento é relativo, como o da mão: só importa quanto o rosto virou, nunca para onde ele
aponta. Passar da borda descarta o excesso, e é assim que se recentraliza.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.gestures.filters import OneEuroFilter
from airken.types import BodyFrame, ButtonDown, ButtonUp, Command, MoveTo

# Alturas de tela por grau. Devagar, ~20 px por grau em 1080p; depressa, ~12 graus cruzam a tela
GAIN_SLOW, GAIN_FAST = 0.018, 0.15
GAIN_SPEED = 22.0  # graus/s no meio da curva
LEASH, LEASH_SPEED = 0.30, 6.0  # graus, graus/s; engole o balanço de quem está parado
SHUT, OPEN = 0.45, 0.30  # quanto os olhos estão fechados
# Piscada natural: 0,1 a 0,25 s. Uma de propósito é mais longa; muito longa, é descanso.
BLINK, SLEEP = 0.30, 1.2  # s
LOOK_BACK = 0.12  # s; ao fechar os olhos a cabeça já tinha começado a mexer
SETTLE = 0.30  # s com o cursor preso depois de abrir os olhos
JAW_OPEN, JAW_SHUT, JAW_HOLD = 0.45, 0.25, 0.35  # boca aberta, s: botão direito
GAP = 0.4  # s sem rosto: recomeça de onde estiver
TAKEN, TAKEN_FOR = 0.02, 1.0  # telas; s. O mouse de verdade andou: a vez é dele
DOUBLE, NEAR = 1.3, 0.05  # s, telas; o segundo clique cai no mesmo ponto
HISTORY = 1.0


def gain(speed: float) -> float:
    s = speed * speed / (speed * speed + GAIN_SPEED * GAIN_SPEED)
    return GAIN_SLOW + (GAIN_FAST - GAIN_SLOW) * s


class HeadPointer:
    """Alimente com ``update`` a cada leitura; ``xy`` é onde o cursor deve estar."""

    def __init__(self) -> None:
        self.aspect = 16 / 9
        self.asleep = False  # parado por uma piscada bem longa; outra acorda
        self.reset()

    def reset(self) -> None:
        self.xy: tuple[float, float] | None = None
        self._filter = OneEuroFilter(min_cutoff=1.0, beta=0.06, d_cutoff=3.0)
        self._t = -math.inf
        self._face: np.ndarray | None = None  # yaw e pitch filtrados
        self._ref: np.ndarray | None = None
        self._speed = 0.0
        self._trail: deque[tuple[float, tuple[float, float]]] = deque()
        self._shut_t: float | None = None
        self._held_until = -math.inf
        self._jaw_t: float | None = None
        self._jaw_ready = False
        self._click: tuple[float, tuple[float, float]] | None = None

    def update(
        self,
        body: BodyFrame | None,
        real: tuple[float, float] | None,
        speed: float = 1.0,
        clicks: bool = True,
        steady: float = 0.0,
    ) -> tuple[Command, ...]:
        """``real``: onde o cursor do Windows está. ``clicks``: olhos e boca apertam botões."""
        if body is None or body.t <= self._t:
            return ()
        t, face = body.t, body.face
        if face is None:
            return ()
        if t - self._t > GAP:
            self._detach()
        dt, self._t = min(t - self._t, GAP), t
        if self.xy is None or (real is not None and self._away(real) > TAKEN):
            first, self.xy = self.xy is None, real or (0.5, 0.5)
            self._trail.clear()
            if not first:
                self._held_until = t + TAKEN_FOR
        out = self._eyes(t, face.blink, clicks)
        if self.asleep:
            self._detach()
            return tuple(out)
        moved = self._follow(t, dt, np.array([face.yaw, face.pitch]), speed, steady)
        if clicks:
            out += self._mouth(t, face.mouth)
        if moved:
            out.insert(0, MoveTo(*self.xy))
        return tuple(out)

    def _away(self, spot: tuple[float, float]) -> float:
        return math.hypot((spot[0] - self.xy[0]) * self.aspect, spot[1] - self.xy[1])

    def _detach(self) -> None:
        self._filter.reset()
        self._face = self._ref = None
        self._speed = 0.0

    def _follow(self, t: float, dt: float, raw: np.ndarray, speed: float, steady: float) -> bool:
        self._filter.min_cutoff = 1.0 - 0.6 * steady
        before, self._face = self._face, self._filter(raw, t)
        if before is None or self._ref is None:
            self._ref = self._face
            return False
        now = float(np.linalg.norm(self._face - before)) / max(dt, 1e-3)
        self._speed += (1.0 - math.exp(-dt / 0.06)) * (now - self._speed)
        if self._shut_t is not None or t < self._held_until:
            self._ref = self._face
            return False
        gap = self._face - self._ref
        distance = float(np.linalg.norm(gap))
        slack = LEASH * (1.0 + 2.0 * steady) * max(0.0, 1.0 - self._speed / LEASH_SPEED)
        if distance <= slack:
            return False
        step = gap * (1.0 - slack / distance)
        self._ref = self._ref + step
        step = step * gain(self._speed) * speed
        x = min(max(self.xy[0] + float(step[0]) / self.aspect, 0.0), 1.0)
        y = min(max(self.xy[1] - float(step[1]), 0.0), 1.0)
        moved = (x, y) != self.xy
        self.xy = (x, y)
        self._trail.append((t, self.xy))
        while self._trail[0][0] < t - HISTORY:
            self._trail.popleft()
        return moved

    def _eyes(self, t: float, blink: float, clicks: bool) -> list[Command]:
        if self._shut_t is None:
            if blink > SHUT:
                self._shut_t = t
                self._go_back(t - LOOK_BACK)
            return []
        if blink > OPEN:
            return []
        shut, self._shut_t = t - self._shut_t, None
        self._held_until = max(self._held_until, t + SETTLE)
        if shut >= SLEEP:
            self.asleep = not self.asleep
            return []
        if shut < BLINK or not clicks or self.asleep:
            return []
        if self._click is not None:
            when, where = self._click
            if t - when < DOUBLE and self._away(where) < NEAR:
                self.xy = where
        self._click = (t, self.xy)
        return [MoveTo(*self.xy, exact=True), ButtonDown(*self.xy), ButtonUp(*self.xy)]

    def _go_back(self, t: float) -> None:
        past = [spot for when, spot in self._trail if when <= t]
        if past and self._away(past[-1]) < NEAR:
            self.xy = past[-1]

    def _mouth(self, t: float, mouth: float) -> list[Command]:
        """Aberta e parada: falar abre e fecha a boca depressa demais para contar."""
        if mouth < JAW_SHUT:
            self._jaw_t, self._jaw_ready = None, True
            return []
        if mouth < JAW_OPEN or not self._jaw_ready:
            self._jaw_t = None
            return []
        self._jaw_t = self._jaw_t if self._jaw_t is not None else t
        if t - self._jaw_t < JAW_HOLD:
            return []
        self._jaw_ready = False
        return [ButtonDown(*self.xy, "right"), ButtonUp(*self.xy, "right")]
