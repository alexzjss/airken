"""Cursor relativo: metros percorridos pela mão -> tela, com ganho que cresce com a velocidade.

A posição da mão é a SOMA dos deslocamentos em metros, então não importa onde ela está na
imagem, a que distância, nem se o celular está em pé ou deitado.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.gestures.filters import OneEuroFilter

# Alturas de tela por metro de mão. Devagar: ~2 px por mm em 1080p; com o dobro disso, nas
# gravações reais, o tremor da mão no ar já era maior que um botão pequeno. Rápido: ~11 cm
# cruzam uma tela 16:9.
GAIN_SLOW, GAIN_FAST = 1.8, 19.0
GAIN_SPEED = 0.26  # m/s no meio da curva
# Quem atravessa a tela segue na mesma direção; quem mira faz curtos vaivéns. Nas gravações
# reais quase todo o percurso é feito a menos de 0,2 m/s, onde só a velocidade não bastava:
# depois destes metros seguidos, o meio da curva desce a esta fração.
RUN_FROM, RUN_FULL, RUN_EASE = 0.015, 0.055, 0.38
RUN_REST, RUN_TAU = 0.05, 0.08  # m/s; s. Freando, a mira volta ao normal
SPEED_TAU = 0.035  # s; o ganho não pode depender da taxa de quadros
LEASH = 0.0009  # m com smoothing = 1; folga que engole o tremor da mão parada
LEASH_SPEED = 0.08  # m/s; acima disto não há folga
TREMOR_LEASH = 0.0022  # m a mais com ``steady`` = 1
HISTORY = 1.4  # s
# Posição direta: um quadro desta largura, no ar, vale a tela. Devagar o cursor anda menos que
# o quadro pede, para mirar; a diferença se desfaz nos movimentos grandes, sem salto.
BOX = 0.20  # m
BOX_SPEED = 0.17  # m/s no meio da curva
BOX_PULL = 0.025  # m andados depressa para a mão e a tela voltarem a coincidir


def _haste(speed: float, run: float, middle: float) -> float:
    """0 mirando, 1 atravessando a tela."""
    far = min(max((run - RUN_FROM) / (RUN_FULL - RUN_FROM), 0.0), 1.0)
    middle *= 1.0 - (1.0 - RUN_EASE) * far
    return speed * speed / (speed * speed + middle * middle)


def gain(speed: float, run: float = 0.0) -> float:
    """``run``: metros já andados seguidos na mesma direção."""
    s = _haste(speed, run, GAIN_SPEED)
    return GAIN_SLOW + (GAIN_FAST - GAIN_SLOW) * s


class Motion:
    """Caminho da mão em metros: cru para medir velocidade, filtrado para mover."""

    def __init__(self) -> None:
        self._filter = OneEuroFilter()
        self.speed = 0.0  # do caminho filtrado, suavizada
        self.raw = np.zeros(2)
        self.pos = np.zeros(2)
        self._run = np.zeros(2)
        self.trail: deque[tuple[float, float, float]] = deque()  # t, x, y crus

    def update(self, step: np.ndarray, t: float, smoothing: float) -> None:
        self._filter.min_cutoff = 5.0 * 0.1**smoothing
        self._filter.beta = 60.0 * 0.2**smoothing  # Hz por m/s
        self.raw = self.raw + step
        before, self.pos = self.pos, self._filter(self.raw, t)
        if self.trail:
            dt = max(t - self.trail[-1][0], 1e-3)
            now = float(np.linalg.norm(self.pos - before)) / dt
            self.speed += (1.0 - math.exp(-dt / SPEED_TAU)) * (now - self.speed)
            self._advance(self.pos - before, dt)
        self.trail.append((t, float(self.raw[0]), float(self.raw[1])))
        while self.trail[0][0] < t - HISTORY:
            self.trail.popleft()

    def _advance(self, step: np.ndarray, dt: float) -> None:
        if float(self._run @ step) < 0.0:
            self._run = np.zeros(2)
        self._run = self._run + step
        if self.speed < RUN_REST:
            self._run = self._run * math.exp(-dt / RUN_TAU)

    @property
    def run(self) -> float:
        """Metros seguidos na mesma direção, até agora."""
        return float(np.linalg.norm(self._run))

    def average_speed(self, window: float = 0.15) -> float:
        """m/s na janela; infinita sem histórico suficiente."""
        t = self.trail[-1][0]
        old = next(p for p in self.trail if p[0] >= t - window - 1e-6)
        if t - old[0] < window * 0.5:
            return math.inf
        return math.dist(self.trail[-1][1:], old[1:]) / (t - old[0])

    def velocity(self, until: float, window: float = 0.08) -> np.ndarray:
        """Velocidade média (m/s) na janela que termina em ``until``."""
        points = [p for p in self.trail if until - window - 0.02 <= p[0] <= until + 1e-6]
        if len(points) < 2 or points[-1][0] - points[0][0] < 0.02:
            return np.zeros(2)
        a, b = points[0], points[-1]
        return np.array([b[1] - a[1], b[2] - a[2]]) / (b[0] - a[0])


class Pointer:
    def __init__(self, start: tuple[float, float]):
        self.xy = np.clip(np.array(start, dtype=float), 0.0, 1.0)
        self._ref: np.ndarray | None = None  # metros; ponto da mão que o cursor já seguiu
        self._history: deque[tuple[float, np.ndarray]] = deque()
        self._middle: np.ndarray | None = None  # metros; onde a mão vale o centro da tela

    def hold(self, pos: np.ndarray, t: float) -> None:
        """A mão anda e o cursor não."""
        self._ref = pos
        self._remember(t)

    def follow(
        self, motion: Motion, t: float, speed: float, aspect: float, smoothing: float,
        steady: float = 0.0, direct: bool = False,
    ) -> None:  # fmt: skip
        if self._ref is None:
            self._ref = motion.pos
        gap = motion.pos - self._ref
        distance = float(np.linalg.norm(gap))
        # Folga em vez de zona morta: vencida uma vez, todo o resto do movimento passa, por
        # mais lento que seja, e a mão parada não faz o cursor caminhar.
        leash = LEASH * smoothing + TREMOR_LEASH * steady
        slack = leash * max(0.0, 1.0 - motion.speed / (LEASH_SPEED * (1.0 + steady)))
        if distance > slack:
            step = gap * (1.0 - slack / distance)
            self._ref = self._ref + step
            if direct:
                self._direct(motion, step, speed, aspect)
                self._remember(t)
                return
            step = step * gain(motion.speed, motion.run) * speed
            # O que passaria da borda é descartado: ao voltar, o cursor responde na hora.
            self.xy = np.clip(self.xy + step / (aspect, 1.0), 0.0, 1.0)
        self._remember(t)

    def _direct(self, motion: Motion, step: np.ndarray, speed: float, aspect: float) -> None:
        if speed <= 0.0:
            return
        size = np.array((BOX, BOX / aspect)) / speed
        if self._middle is None:
            self._middle = self._ref - (self.xy - 0.5) * size
        place = (self._ref - self._middle) / size + 0.5
        inside = np.clip(place, 0.0, 1.0)
        self._middle = self._middle + (place - inside) * size  # além da borda, o quadro vem junto
        s = _haste(motion.speed, motion.run, BOX_SPEED)
        full = aspect / BOX
        self.xy = self.xy + step * (GAIN_SLOW + (full - GAIN_SLOW) * s) * speed / (aspect, 1.0)
        pull = 1.0 - math.exp(-float(np.linalg.norm(step)) / BOX_PULL * s * s)
        self.xy = np.clip(self.xy + (inside - self.xy) * pull, 0.0, 1.0)

    def _remember(self, t: float) -> None:
        self._history.append((t, self.xy))
        while self._history[0][0] < t - HISTORY:
            self._history.popleft()

    def at(self, t: float) -> np.ndarray:
        """Onde o cursor estava em ``t``."""
        found = self._history[0][1] if self._history else self.xy
        for when, xy in self._history:
            if when > t + 1e-6:
                break
            found = xy
        return found

    def rewind(self, t: float) -> None:
        self.xy = self.at(t)
        self._history.clear()

    def jump(self, xy: np.ndarray) -> None:
        self.xy = xy
        self._middle = None
        self._history.clear()

    def detach(self) -> None:
        """O movimento recomeça do zero: a referência antiga viraria um salto."""
        self._ref = self._middle = None
        self._history.clear()
