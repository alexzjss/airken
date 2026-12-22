"""Onde a pessoa costuma clicar em cada programa, para a mira preferir esses lugares.

Guarda distâncias até a borda mais próxima da janela, um peso e uma data: nada do que estava lá.
Presos à borda, os botões de uma barra continuam no lugar quando a janela muda de tamanho.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from airken.types import Target

log = logging.getLogger(__name__)

HALF_LIFE = 14 * 24 * 3600.0  # s
MOST_SPOTS, MOST_APPS = 40, 60
SAME = 0.012  # alturas de tela: o mesmo botão
USUAL = 3.0  # cliques que já valem metade da preferência máxima
SAVE_EVERY = 60.0

Box = tuple[float, float, float, float]


class Places:
    """``front`` diz o programa em primeiro plano e a janela dele, em telas; vazio = não sei."""

    def __init__(
        self,
        path: Path | None = None,
        front: Callable[[], tuple[str, Box] | None] = lambda: None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._path = path
        self.front = front
        self._clock = clock
        self.enabled = True
        self._lock = threading.Lock()
        # programa: [lado x, distância x, lado y, distância y, peso, quando]
        self._apps: dict[str, list[list[float]]] = {}
        self._dirty = False
        self._saved_at = 0.0
        self._load()

    def learn(self, target: Target, aspect: float) -> None:
        """Um clique neste elemento."""
        where = self.front() if self.enabled else None
        if where is None:
            return
        app, box = where
        spot = _anchored(target, box, aspect)
        if spot is None:
            return
        now = self._clock()
        with self._lock:
            spots = self._apps.pop(app, [])
            self._apps[app] = spots  # o usado por último vai para o fim
            found = next((s for s in spots if _same(s, spot)), None)
            if found is None:
                spots.append([*spot, 1.0, now])
            else:
                found[:4] = [
                    a if i in (0, 2) else a + 0.3 * (b - a)
                    for i, (a, b) in enumerate(zip(found[:4], spot, strict=True))
                ]
                found[4], found[5] = self._weight(found, now) + 1.0, now
            spots.sort(key=lambda s: -self._weight(s, now))
            del spots[MOST_SPOTS:]
            while len(self._apps) > MOST_APPS:
                self._apps.pop(next(iter(self._apps)))
            self._dirty = True
        if time.monotonic() - self._saved_at > SAVE_EVERY:
            self._saved_at = time.monotonic()
            self.save()

    def scorer(self, aspect: float) -> Callable[[Target], float]:
        """Função que dá a cada elemento, de 0 a 1, o quanto ele é um lugar de costume."""
        where = self.front() if self.enabled else None
        if where is None:
            return _nowhere
        app, box = where
        with self._lock:
            spots = [list(s) for s in self._apps.get(app, ())]
        if not spots:
            return _nowhere
        now = self._clock()

        def score(target: Target) -> float:
            spot = _anchored(target, box, aspect)
            if spot is None:
                return 0.0
            weight = sum(self._weight(s, now) for s in spots if _same(s, spot))
            return weight / (weight + USUAL)

        return score

    def forget(self) -> None:
        with self._lock:
            self._apps.clear()
            self._dirty = True
        self.save()

    def save(self) -> None:
        if self._path is None or not self._dirty:
            return
        with self._lock:
            text = json.dumps(
                {a: [[round(v, 4) for v in s[:5]] + [round(s[5])] for s in spots]
                 for a, spots in self._apps.items()},
                ensure_ascii=False,
            )  # fmt: skip
            self._dirty = False
        try:
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(text, "utf-8")
            temporary.replace(self._path)
        except OSError:
            log.warning("Não foi possível guardar os lugares", exc_info=True)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            self._apps = {
                str(app): [[float(v) for v in spot] for spot in spots if len(spot) == 6]
                for app, spots in data.items()
            }
        except (OSError, ValueError, TypeError, AttributeError):
            log.warning("Lugares salvos ilegíveis; começando do zero")

    @staticmethod
    def _weight(spot: list[float], now: float) -> float:
        return spot[4] * 0.5 ** (max(now - spot[5], 0.0) / HALF_LIFE)


def _nowhere(target: Target) -> float:
    return 0.0


def _anchored(target: Target, box: Box, aspect: float) -> tuple[float, float, float, float] | None:
    x, y = (target.x0 + target.x1) / 2, (target.y0 + target.y1) / 2
    left, top, right, bottom = box
    if not (left <= x <= right and top <= y <= bottom):
        return None
    side_x, side_y = float(x - left > right - x), float(y - top > bottom - y)
    away_x = (right - x if side_x else x - left) * aspect
    away_y = bottom - y if side_y else y - top
    return side_x, away_x, side_y, away_y


def _same(a, b) -> bool:
    return a[0] == b[0] and a[2] == b[2] and abs(a[1] - b[1]) < SAME and abs(a[3] - b[3]) < SAME
