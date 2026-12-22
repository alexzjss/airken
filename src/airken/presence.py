"""Percebe se a pessoa está diante do PC, há quanto tempo, e se está curvada.

Puro: recebe o tempo e o que a câmera e o teclado dizem, devolve o que aconteceu. Na dúvida não
faz nada: bloquear a tela de quem está ali é pior que não bloquear a de quem saiu.
"""

from __future__ import annotations

import math
import statistics
from collections import deque

from airken.config import PresenceConfig
from airken.types import Face

PAUSE_AFTER = 10.0  # s sem ninguém
WARN_BEFORE = 15.0  # s de aviso antes de bloquear
TYPED = 2.0  # s; quem acabou de usar o teclado ou o mouse está ali
RETURNED = 0.7  # s vista de novo para contar como volta
TRUST_WINDOW, TRUST_SPAN, TRUST = 30.0, 15.0, 0.7
BREAK = 180.0  # s fora que contam como descanso
SLOUCH_LEARN = 120.0  # s no começo que dizem como a pessoa senta
SLOUCH_DROP, SLOUCH_SECONDS, SLOUCH_AGAIN = 0.40, 300.0, 1500.0  # alturas de rosto; s; s
MOVED = 1.5  # alturas de rosto: mexeram no celular, não na postura


class Presence:
    """``update`` devolve ``pause``, ``warn``, ``lock``, ``back``, ``rest`` ou ``slouch``."""

    def __init__(self, config: PresenceConfig) -> None:
        self.config = config
        self.reset()

    def reset(self) -> None:
        self.gone = 0.0  # s que durou a última ausência
        self._here_t: float | None = None  # última vez vista
        self._seen: deque[tuple[float, bool]] = deque()
        self._trusted = False
        self._done: set[str] = set()  # o que esta ausência já causou
        self._back_t: float | None = None
        self._sat: float | None = None  # sentada desde
        self._faces: deque[tuple[float, float, float]] = deque()
        self._base: tuple[float, float] | None = None  # altura do rosto e tamanho dele
        self._low_t: float | None = None
        self._slouched_t = -math.inf

    @property
    def away(self) -> bool:
        return bool(self._done)

    @property
    def _lock_after(self) -> float:
        return max(self.config.lock_minutes * 60.0, PAUSE_AFTER + WARN_BEFORE + 5)

    def update(
        self, t: float, seen: bool | None, idle: float, face: Face | None = None
    ) -> list[str]:
        """``seen=None``: a câmera não sabe (escura, parada, desconectada)."""
        events: list[str] = []
        if seen is not None:
            self._seen.append((t, seen))
        while self._seen and self._seen[0][0] < t - TRUST_WINDOW:
            self._seen.popleft()
        here = bool(seen) or idle < TYPED
        if here or (seen is None and not self._done):
            if self._done:
                self._back_t = self._back_t if self._back_t is not None else t
                if t - self._back_t < RETURNED and idle >= TYPED:
                    return events
                events.append("back")
                self.gone = t - (self._here_t if self._here_t is not None else t)
                if self.gone >= BREAK:
                    self._sat = None
            self._done.clear()
            self._back_t = None
            self._here_t = t
            self._trusted = self._trust()
            events += self._sitting(t, face) if here else []
            return events
        self._back_t = None
        if self._here_t is None or seen is None or not self._trusted:
            return events
        gone = t - self._here_t
        if gone >= PAUSE_AFTER and "pause" not in self._done:
            self._done.add("pause")
            events.append("pause")
        if self.config.lock:
            if gone >= self._lock_after:
                if "lock" not in self._done:
                    self._done.add("lock")
                    events.append("lock")
            elif gone >= self._lock_after - WARN_BEFORE and "warn" not in self._done:
                self._done.add("warn")
                events.append("warn")
        return events

    def _trust(self) -> bool:
        """A câmera vinha vendo a pessoa quase o tempo todo; se não, sumir não quer dizer nada."""
        if len(self._seen) < 5 or self._seen[-1][0] - self._seen[0][0] < TRUST_SPAN:
            return False
        return sum(on for _, on in self._seen) / len(self._seen) >= TRUST

    # --- descanso e postura ---

    def _sitting(self, t: float, face: Face | None) -> list[str]:
        if self._sat is None:
            self._sat = t
            self._faces.clear()
            self._base = self._low_t = None
        events = []
        if self.config.rest and t - self._sat >= self.config.rest_minutes * 60:
            self._sat = t
            events.append("rest")
        if self.config.rest and face is not None and self._slouch(t, face):
            events.append("slouch")
        return events

    def _slouch(self, t: float, face: Face) -> bool:
        self._faces.append((t, face.y, face.size))
        keep = SLOUCH_LEARN if self._base is None else 20.0
        while self._faces[0][0] < t - keep:
            self._faces.popleft()
        if self._base is None:
            if t - self._sat >= SLOUCH_LEARN and len(self._faces) >= 20:
                self._base = self._usual()
            return False
        y, size = self._usual()
        drop = (y - self._base[0]) / max(self._base[1], 1e-3)
        if abs(drop) > MOVED:
            self._sat_again(t)
            return False
        if drop < SLOUCH_DROP:
            self._low_t = None
            return False
        self._low_t = self._low_t if self._low_t is not None else t
        if t - self._low_t < SLOUCH_SECONDS or t - self._slouched_t < SLOUCH_AGAIN:
            return False
        self._slouched_t = t
        return True

    def _sat_again(self, t: float) -> None:
        self._base = self._low_t = None
        self._faces.clear()

    def _usual(self) -> tuple[float, float]:
        ys, sizes = zip(*((y, size) for _, y, size in self._faces), strict=True)
        return statistics.median(ys), statistics.median(sizes)
