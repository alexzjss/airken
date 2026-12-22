"""Mão apoiada junto do teclado: dois toques do polegar num dedo valem um atalho.

Vale só com o controle em repouso, sem erguer a palma. São dois toques porque um só acontece
sozinho: nas gravações reais, três vezes em um minuto de mão parada; dois, nenhuma.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from airken.gestures.features import THUMB_TIP, WRIST, _gap, extract
from airken.types import Hand, HandFrame

TIPS = (8, 12, 16, 20)
APART, TOUCH, LEAVE = 0.42, 0.23, 0.38  # palmas
CLEAR = 0.12  # quanto os outros dedos ficam mais longe que o tocado
SHORTEST, LONGEST = 0.03, 0.40  # s de contato
AGAIN = 0.65  # s entre o começo dos dois toques
STEADY = 0.035  # m; a mão está apoiada, não gesticulando
REST = 0.8  # s depois de valer
LOST = 0.25


@dataclass(slots=True)
class _One:
    t: float
    ready: bool = False  # os dedos foram vistos separados
    down: tuple[float, int, tuple[float, float]] | None = None
    first: tuple[float, int, tuple[float, float]] | None = None


class Desk:
    """``update`` devolve o dedo tocado duas vezes (0 = indicador .. 3 = mínimo) ou -1."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._hands: dict[str, _One] = {}
        self._free = -math.inf

    def update(self, frame: HandFrame) -> int:
        fired = -1
        for hand in frame.hands:
            found = self._read(hand, frame)
            if found >= 0 and frame.t >= self._free:
                fired, self._free = found, frame.t + REST
        return fired

    def _read(self, hand: Hand, frame: HandFrame) -> int:
        t = frame.t
        one = self._hands.get(hand.side)
        if one is None or t - one.t > LOST:
            one = self._hands[hand.side] = _One(t)
        one.t = t
        f = extract(hand, frame.aspect)
        if f is None:
            return -1
        gaps, place = _gaps(hand, frame.aspect, f.scale), _place(f, frame.aspect)
        if one.first is not None and t - one.first[0] > AGAIN:
            one.first = None
        near = int(np.argmin(gaps))
        others = min(g for i, g in enumerate(gaps) if i != near)
        if one.down is None:
            if gaps[near] > APART:
                one.ready = True
            elif gaps[near] < TOUCH:
                if one.ready and others - gaps[near] > CLEAR:
                    one.down = (t, near, place)
                one.ready = False
            return -1
        since, finger, where = one.down
        if gaps[finger] < LEAVE:
            if t - since > LONGEST:
                one.down = one.first = None
            return -1
        one.down = None
        one.ready = min(gaps) > APART
        if not SHORTEST <= t - since <= LONGEST or math.dist(place, where) > STEADY:
            one.first = None
            return -1
        first, one.first = one.first, (since, finger, where)
        if first is None or first[1] != finger or math.dist(first[2], where) > STEADY:
            return -1
        one.first = None
        return finger


def _gaps(hand: Hand, aspect: float, scale: float) -> list[float]:
    image = np.asarray(hand.points, dtype=float)[:, :2] * (aspect, 1.0)
    world = np.asarray(hand.world, dtype=float)
    palm = float(np.linalg.norm(world[[5, 9, 17]] - world[WRIST], axis=1).mean())
    return [_gap(image, world, THUMB_TIP, tip, scale, palm) for tip in TIPS]


def _place(f, aspect: float) -> tuple[float, float]:
    return f.anchor[0] * aspect / f.scale, f.anchor[1] / f.scale
