"""Duas mãos: punhos redimensionam a janela, pinças dão zoom.

As duas precisam fechar quase juntas e ter sido vistas abertas antes. Sem isso, um punho
apoiado na mesa viraria redimensionamento enquanto a outra mão move uma janela.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from airken.big.hands import Seen, gap
from airken.types import Command, Mode, ReleaseAll, Resize, ResizeEnd, ResizeStart, Zoom
from airken.zones import stretched

Kind = Literal["fist", "pinch"]

LOST = 0.20
TOGETHER = 0.80  # s entre o fechamento de uma e da outra
CONFIRM, CONFIRM_IDLE = 0.12, 0.30
OPEN_CONFIRM = 0.08
APART, APART_ACTIVE, APART_MAX = 0.12, 0.06, 1.30  # m; duplicata da mesma mão fica a < 5 cm
SAME_PERSON = 1.6  # razão máxima de tamanho aparente
TAU = 0.07
DEAD = 0.025  # m
SIZE_REACH = 0.35  # m de separação a mais = +100% do tamanho
MOVE_REACH = (0.45, 0.30)  # m para atravessar a tela
FATES = {
    "": "Redimensionando", "full": "Solte: tela cheia", "minimize": "Solte: minimizar"
}  # fmt: skip
SCALE_LIMITS = (0.25, 4.0)
ZOOM_CLICKS = 5.0  # cliques ao dobrar a distância
ZOOM_DEAD = 0.06  # em log2
ZOOM_RATE = 15.0  # cliques/s
TURN_DEAD, TURN_STEP = 10.0, 1.0  # graus


@dataclass(slots=True)
class _Slot:
    seen: Seen
    t: float
    kind: Kind | None = None
    was_open: bool = False
    open_since: float | None = None
    closed_since: float | None = None
    palm_since: float | None = None
    palm_t: float = -math.inf  # última vez com a palma aberta por 0,3 s

    def update(self, seen: Seen, t: float) -> None:
        self.seen, self.t = seen, t
        f = seen.f
        raw: Kind | None = None
        if f.openness < (0.45 if self.kind == "fist" else 0.25):
            raw = "fist"
        elif f.pinch_index < (0.65 if self.kind == "pinch" else 0.42) and f.openness > 0.28:
            raw = "pinch"
        if raw is None:
            self.open_since = self.open_since if self.open_since is not None else t
            if t - self.open_since >= OPEN_CONFIRM:
                self.kind, self.closed_since, self.was_open = None, None, True
        else:
            self.open_since = None
            if self.kind is None and self.was_open:
                self.closed_since = t
            self.kind = raw
        if seen.flat():
            self.palm_since = self.palm_since if self.palm_since is not None else t
            if t - self.palm_since >= 0.3:
                self.palm_t = t
        else:
            self.palm_since = None

    @property
    def opening(self) -> bool:
        return self.open_since is not None


class TwoHands:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.active: Kind | None = None
        self._slots: list[_Slot | None] = [None, None]
        self._tail: float | None = None
        self._controlled = -math.inf

    def stop(self) -> tuple[Command, ...]:
        ended = (ResizeEnd(),) if self.active == "fist" else ()
        self.active = None
        return ended

    def update(
        self,
        t: float,
        seen: list[Seen],
        mode: Mode,
        cursor: tuple[float, float] | None,
        wrists: list[tuple[float, float]] | None,
    ) -> tuple[tuple[Command, ...], bool, str]:
        if mode is not Mode.IDLE:
            self._controlled = t
        self._assign(t, self._distinct(seen))
        a, b = self._slots
        if self.active:
            if a is None or b is None or a.kind is None or b.kind is None:
                self._tail = t
                return self.stop(), True, ""
            commands: tuple[Command, ...] = ()
            label = "Zoom"
            if self.active == "fist":
                label = FATES[stretched(*self._sent[:2])]
            # Abrir a mão desloca os pontos: congela até saber se abriu mesmo
            if a.t == b.t == t and not (a.opening or b.opening):
                commands = self._move(t, a.seen, b.seen)
            return commands, True, label

        if self._tail is not None:
            # Uma mão ainda fechada viraria agarre ou clique no motor fino
            if t - self._tail < 1.0 and any(s is not None and s.kind for s in self._slots):
                return (), True, ""
            self._tail = None
        if a is None or b is None or not self._ready(t, a, b, wrists):
            return (), False, ""
        idle = t - self._controlled > 1.0
        if t - max(a.closed_since, b.closed_since) < (CONFIRM_IDLE if idle else CONFIRM):
            return (), not idle, ""
        self.active = a.kind
        self._begin(t, a.seen, b.seen)
        # A primeira mão a fechar pode já ter agarrado ou clicado algo
        held = mode not in (Mode.IDLE, Mode.ARMING, Mode.POINTING)
        commands = (ReleaseAll(),) if held else ()
        if self.active == "fist":
            x, y = cursor or (0.5, 0.5)
            return (*commands, ResizeStart(x, y)), True, "Redimensionando"
        return commands, True, "Zoom"

    def _distinct(self, seen: list[Seen]) -> list[Seen]:
        nearest = APART_ACTIVE if self.active else APART
        kept: list[Seen] = []
        for hand in sorted(seen, key=lambda s: -s.hand.score):
            if all(gap(hand, other) > nearest for other in kept):
                kept.append(hand)
        return kept[:2]

    def _assign(self, t: float, seen: list[Seen]) -> None:
        slots = self._slots
        for i, slot in enumerate(slots):
            if slot is not None and t - slot.t > LOST:
                slots[i] = None

        def cost(i: int, hand: Seen) -> float:
            slot = slots[i]
            return 0.35 if slot is None else min(gap(slot.seen, hand), 1.0)

        order = [0, 1]
        if len(seen) == 2:
            if cost(0, seen[0]) + cost(1, seen[1]) > cost(0, seen[1]) + cost(1, seen[0]):
                order = [1, 0]
        elif seen and cost(0, seen[0]) > cost(1, seen[0]):
            order = [1]
        for i, hand in zip(order, seen, strict=False):
            slot = slots[i]
            if slot is None or gap(slot.seen, hand) > 0.35:
                slot = slots[i] = _Slot(hand, t)
            slot.update(hand, t)

    def _ready(
        self, t: float, a: _Slot, b: _Slot, wrists: list[tuple[float, float]] | None
    ) -> bool:
        if a.kind is None or a.kind != b.kind or a.opening or b.opening:
            return False
        if a.closed_since is None or b.closed_since is None or not a.t == b.t == t:
            return False
        if abs(a.closed_since - b.closed_since) > TOGETHER:
            return False
        if t - self._controlled > 1.0 and min(a.palm_t, b.palm_t) < t - 1.0:
            return False  # sem controle ativo, as duas palmas abertas fazem o papel de armar
        ratio = a.seen.f.scale / b.seen.f.scale
        distance = gap(a.seen, b.seen)
        if not 1 / SAME_PERSON < ratio < SAME_PERSON or not APART < distance < APART_MAX:
            return False
        if a.seen.hand.side == b.seen.hand.side and distance < 0.15:
            return False
        if wrists is None:
            return True

        # Com o esqueleto disponível, cada mão precisa pertencer a um pulso diferente
        def off(slot: _Slot, wrist: tuple[float, float]) -> float:
            return math.dist((slot.seen.x, slot.seen.y), wrist) / slot.seen.f.scale

        left, right = wrists
        return min(max(off(a, left), off(b, right)), max(off(a, right), off(b, left))) < 0.25

    @staticmethod
    def _measure(a: Seen, b: Seen) -> list[float]:
        scale = math.sqrt(a.f.scale * b.f.scale)
        return [
            abs(a.x - b.x) / scale,
            abs(a.y - b.y) / scale,
            (a.x + b.x) / 2 / scale,
            (a.y + b.y) / 2 / scale,
            math.log2(max(gap(a, b), 0.05)),
        ]

    def _begin(self, t: float, a: Seen, b: Seen) -> None:
        self._t = t
        self._first = self._measure(a, b)
        self._now = list(self._first)
        self._sent = (1.0, 1.0, 0.0, 0.0)
        self._zoomed = self._turned = 0.0
        self._angle, self._turn = _angle(a, b), 0.0

    def _move(self, t: float, a: Seen, b: Seen) -> tuple[Command, ...]:
        dt = min(max(t - self._t, 0.0), 0.1)
        self._t = t
        alpha = 1 - math.exp(-dt / TAU)
        raw = self._measure(a, b)
        self._now = [n + alpha * (r - n) for n, r in zip(self._now, raw, strict=True)]
        w, h, x, y, log = (n - f for n, f in zip(self._now, self._first, strict=True))
        if self.active == "pinch":
            pending = ZOOM_CLICKS * _dead(log, ZOOM_DEAD) - self._zoomed
            amount = _clamp(pending, -ZOOM_RATE * dt, ZOOM_RATE * dt)
            angle = _angle(a, b)
            self._turn += alpha * ((angle - self._angle - self._turn + 180) % 360 - 180)
            turn = _dead(self._turn, TURN_DEAD) - self._turned
            if abs(amount) < 0.05:
                amount = 0.0
            if abs(turn) < TURN_STEP:
                turn = 0.0
            if not amount and not turn:
                return ()
            self._zoomed += amount
            self._turned += turn
            return (Zoom(amount, turn),)
        target = (
            _clamp(1 + _dead(w, DEAD) / SIZE_REACH, *SCALE_LIMITS),
            _clamp(1 + _dead(h, DEAD) / SIZE_REACH, *SCALE_LIMITS),
            _clamp(_dead(x, DEAD) / MOVE_REACH[0], -1, 1),
            _clamp(_dead(y, DEAD) / MOVE_REACH[1], -1, 1),
        )
        if max(abs(p - q) for p, q in zip(target, self._sent, strict=True)) < 0.002:
            return ()
        self._sent = target
        return (Resize(*target),)


def _angle(a: Seen, b: Seen) -> float:
    return math.degrees(math.atan2(b.y - a.y, b.x - a.x))


def _dead(value: float, band: float) -> float:
    """Zona morta contínua: ao sair dela o valor começa em zero, sem salto."""
    return math.copysign(max(abs(value) - band, 0.0), value)


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)
