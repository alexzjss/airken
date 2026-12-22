"""Conversa: mãos que não param de andar e não fazem nada são de quem está falando."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence

from airken.gestures.features import extract
from airken.types import (
    ButtonDown,
    Command,
    GrabStart,
    HandFrame,
    RingStart,
    ScrollStart,
    Shortcut,
)

WINDOW = 8.0  # s
FAST = 0.25  # m/s
SHARE = 0.65  # parte da janela em que alguma mão anda depressa
TURNS = 10  # trocas de sentido na janela
LOST = 0.25  # s
USEFUL = (ButtonDown, GrabStart, RingStart, ScrollStart, Shortcut)


class Talk:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._past: deque[tuple[float, float, bool, bool]] = deque()  # t, dt, depressa, virou
        self._last: dict[str, tuple[float, float, float]] = {}
        self._way: dict[str, int] = {}

    def update(self, frame: HandFrame, commands: Sequence[Command]) -> bool:
        """Verdadeiro uma vez, quando já não parece alguém controlando o PC."""
        if any(isinstance(c, USEFUL) for c in commands):
            self.reset()
            return False
        fast = turned = False
        dt = 0.0
        for hand in frame.hands:
            f = extract(hand, frame.aspect)
            if f is None:
                continue
            x, y = f.anchor[0] * frame.aspect / f.scale, f.anchor[1] / f.scale
            before, self._last[hand.side] = self._last.get(hand.side), (frame.t, x, y)
            if before is None or not 0 < frame.t - before[0] < LOST:
                continue
            dt = max(dt, frame.t - before[0])
            speed = math.hypot(x - before[1], y - before[2]) / (frame.t - before[0])
            if speed < FAST:
                continue
            fast = True
            across = x - before[1] if abs(x - before[1]) > abs(y - before[2]) else y - before[2]
            way = 1 if across > 0 else -1
            turned = turned or self._way.get(hand.side, way) != way
            self._way[hand.side] = way
        past = self._past
        past.append((frame.t, dt, fast, turned))
        while past[0][0] < frame.t - WINDOW:
            past.popleft()
        if frame.t - past[0][0] < WINDOW * 0.9:
            return False
        busy = sum(step for _, step, quick, _ in past if quick)
        if busy < SHARE * WINDOW or sum(turn for *_, turn in past) < TURNS:
            return False
        self.reset()
        return True
