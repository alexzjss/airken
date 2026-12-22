"""A palma aberta como botão e como alavanca: girar no lugar conta passos, inclinar rola.

Tudo é medido a partir de como a mão estava quando parou aberta, então cada pessoa tem o seu
neutro. Só vale parada: quem leva a mão a outro lugar está apontando ou varrendo.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import median

import numpy as np

from airken.big.hands import Seen, raised

SETTLE = 0.7  # s de palma parada até o neutro valer
STILL = 0.035  # m que ela pode andar até lá
CALM = 12.0  # graus que ela pode oscilar até lá
AWAY = 0.12  # m; daqui a mão está indo a outro lugar
LOST = 0.15
TURN, TURN_STEP = 25.0, 5.0  # graus até engatar; graus por passo
TILT, TILT_KEEP, TILT_FULL = 28.0, 14.0, 50.0
SPEED = 22.0  # cliques de roda por segundo com a mão toda inclinada
TAU = 0.08  # s; a profundidade estimada treme mais que a imagem
ENGAGE = 0.15  # s além do limite


@dataclass(frozen=True, slots=True)
class Steering:
    kind: str = ""  # "turn" ou "tilt", enquanto a mão está engatada
    steps: int = 0  # + no sentido horário, para quem usa
    scroll: float = 0.0  # cliques de roda; + avança a leitura


class Steer:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._t: float | None = None
        self._since = 0.0
        self._place = (0.0, 0.0)
        self._first: list[tuple[float, float]] = []
        self._zero: tuple[float, float] | None = None
        self._now = (0.0, 0.0)
        self._kind = ""
        self._over: float | None = None
        self._sent = 0

    @property
    def settling(self) -> bool:
        """A palma parou aberta e o neutro está se formando, ou já valeu."""
        return len(self._first) > 3

    def update(self, t: float, seen: list[Seen], turn: bool, tilt: bool) -> Steering:
        """``turn`` e ``tilt``: o que tem efeito agora."""
        hand = seen[0] if len(seen) == 1 else None
        # Inclinada para a frente a mão encurta na imagem, e os dedos parecem menos esticados
        open_ = hand is not None and min(hand.f.fingers) > 0.60 and abs(hand.facing) > 0.3
        if not open_ or (not self._kind and not hand.flat(True)):
            if self._t is None or t - self._t > LOST:
                self.reset()
                return Steering()
            return Steering(self._kind)
        dt = min(max(t - self._t, 0.0), 0.1) if self._t is not None else 0.0
        if self._t is None:
            self._since, self._place, self._now = t, (hand.x, hand.y), _angles(hand)
        self._t = t
        angles = _angles(hand)
        alpha = 1 - math.exp(-dt / TAU)
        self._now = tuple(
            n + alpha * ((a - n + 180) % 360 - 180) for n, a in zip(self._now, angles, strict=True)
        )
        gone = math.dist((hand.x, hand.y), self._place) / hand.f.scale
        if self._zero is None:
            turned = max(
                abs(a - b) for a, b in zip(angles, (self._first or [angles])[0], strict=True)
            )
            if gone > STILL or turned > CALM or not raised(hand):
                self._since, self._place, self._first = t, (hand.x, hand.y), []
                self._now = angles
                return Steering()
            self._first.append(angles)
            if t - self._since >= SETTLE:
                self._zero = tuple(median(v) for v in zip(*self._first, strict=True))
            return Steering()
        if gone > AWAY:
            self.reset()
            return Steering()
        rolled, tilted = (n - z for n, z in zip(self._now, self._zero, strict=True))
        if not self._kind:
            kind = "turn" if turn and abs(rolled) > TURN else ""
            if not kind and tilt and abs(tilted) > TILT and abs(rolled) < TURN:
                kind = "tilt"
            self._over = (self._over if self._over is not None else t) if kind else None
            if not kind or t - self._over < ENGAGE:
                return Steering()
            self._kind, self._sent = kind, 0
        if max(abs(rolled) / TURN, abs(tilted) / TILT) < 0.45:
            self._kind = ""  # de volta ao neutro
            return Steering()
        if self._kind == "turn":
            # Como uma catraca: voltar ao neutro não desfaz, e girar de novo continua a conta
            side = 1 if rolled > 0 else -1
            level = int((abs(rolled) - TURN) / TURN_STEP + 1) if abs(rolled) > TURN else 0
            if self._sent * side < 0:
                self._sent = 0
            steps = max(level - abs(self._sent), 0) * side
            self._sent += steps
            return Steering("turn", steps)
        reach = max(abs(tilted) - TILT_KEEP, 0.0) / (TILT_FULL - TILT_KEEP)
        speed = math.copysign(min(reach, 1.0) ** 1.5 * SPEED, tilted)
        return Steering("tilt", scroll=speed * dt)


def _angles(hand: Seen) -> tuple[float, float]:
    """Giro no plano da imagem e inclinação para a câmera, em graus."""
    world = np.asarray(hand.hand.world, dtype=float)
    ratio = hand.x / max(hand.f.anchor[0], 1e-6)
    image = np.asarray(hand.hand.points, dtype=float)[:, :2] * (ratio, 1.0)
    up = image[[5, 9, 13, 17]].mean(axis=0) - image[0]
    deep = world[[5, 9, 13, 17]].mean(axis=0) - world[0]
    return (
        math.degrees(math.atan2(up[0], -up[1])),
        math.degrees(math.atan2(-deep[2], math.hypot(deep[0], deep[1]))),
    )
