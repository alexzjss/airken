"""Estatísticas em janela deslizante, para montar o PipelineStats."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

import numpy as np


class RollingStats:
    """Amostras (instante, valor) dos últimos ``window`` segundos. Seguro entre threads."""

    def __init__(self, window: float = 2.0, clock: Callable[[], float] = time.perf_counter) -> None:
        self.window = window
        self._clock = clock
        self._items: deque[tuple[float, float]] = deque()
        self._lock = threading.Lock()

    def add(self, t: float, value: float = 0.0) -> None:
        with self._lock:
            self._items.append((t, value))
            self._prune(t)

    def _prune(self, now: float) -> None:
        while self._items and now - self._items[0][0] > self.window:
            self._items.popleft()

    def _snapshot(self, now: float | None) -> list[tuple[float, float]]:
        with self._lock:
            # Podar também na leitura: se os quadros pararem, o fps precisa cair a zero.
            self._prune(self._clock() if now is None else now)
            return list(self._items)

    def count(self, now: float | None = None) -> int:
        return len(self._snapshot(now))

    def fps(self, now: float | None = None) -> float:
        """Eventos por segundo, medidos entre a primeira e a última amostra."""
        items = self._snapshot(now)
        if len(items) < 2 or items[-1][0] <= items[0][0]:
            return 0.0
        return (len(items) - 1) / (items[-1][0] - items[0][0])

    def percentile(self, q: float, now: float | None = None) -> float:
        items = self._snapshot(now)
        return float(np.percentile([v for _, v in items], q)) if items else 0.0

    def median(self, now: float | None = None) -> float:
        return self.percentile(50, now)

    def p90(self, now: float | None = None) -> float:
        return self.percentile(90, now)
