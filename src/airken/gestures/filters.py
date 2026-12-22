"""Filtro One Euro (Casiez et al., 2012): suave parado, rápido em movimento."""

from __future__ import annotations

import math

import numpy as np


def _alpha(cutoff: np.ndarray | float, dt: float) -> np.ndarray | float:
    r = 2.0 * math.pi * cutoff * dt
    return r / (r + 1.0)


class OneEuroFilter:
    """Aceita escalar ou vetor. ``beta`` depende da unidade do sinal.

    Em vetores o corte usa a norma da velocidade: um corte por eixo entortaria
    trajetórias diagonais.
    """

    def __init__(self, min_cutoff: float = 1.2, beta: float = 0.02, d_cutoff: float = 4.0):
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.reset()

    def reset(self) -> None:
        self._t = 0.0
        self._x: np.ndarray | None = None
        self._dx: np.ndarray | None = None

    def __call__(self, value, t: float):
        x = np.asarray(value, dtype=float)
        if not np.all(np.isfinite(x)):
            return self._out(x if self._x is None else self._x)
        if self._x is None:
            self._x, self._dx, self._t = x.copy(), np.zeros_like(x), t
            return self._out(x)
        dt = t - self._t
        if dt <= 0.0:  # quadro repetido ou fora de ordem: não há derivada possível
            return self._out(self._x)
        # Piso de 1 ms: dois quadros colados pela rede explodiriam a derivada.
        a_d = _alpha(self.d_cutoff, dt)
        self._dx = self._dx + a_d * ((x - self._x) / max(dt, 1e-3) - self._dx)
        cutoff = max(self.min_cutoff, 1e-3) + self.beta * float(np.linalg.norm(self._dx))
        self._x = self._x + _alpha(cutoff, dt) * (x - self._x)
        self._t = t
        return self._out(self._x)

    @staticmethod
    def _out(x: np.ndarray):
        return float(x) if x.ndim == 0 else x.copy()
