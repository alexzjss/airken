"""O que os gestos grandes precisam saber de cada mão, em unidades com sentido físico.

Posições em alturas de imagem (x já corrigido pela proporção) e distâncias em metros: os
limiares valem igual com o celular em retrato ou em paisagem.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from airken.gestures.features import HandFeatures, extract
from airken.types import Hand, HandFrame

SPREAD_ON = 0.80  # indicador ao mínimo, em palmas; dedos juntos ficam perto de 0,7
FLAT_ON, FLAT_KEEP = 0.78, 0.60


@dataclass(frozen=True, slots=True, eq=False)
class Seen:
    hand: Hand
    f: HandFeatures
    x: float  # em alturas de imagem, para distâncias valerem igual nos dois eixos
    y: float
    spread: float
    facing: float  # sem o sinal do rótulo: + se for a palma de uma mão direita

    def flat(self, keep: bool = False) -> bool:
        """Cinco dedos esticados e separados, sem olhar para que lado a palma está."""
        if keep:
            return min(self.f.fingers) > FLAT_KEEP and self.f.pinch_index > 0.50
        return (
            min(self.f.fingers) > FLAT_ON
            and self.f.pinch_index > 0.65
            and self.f.upright > 0.45
            and self.spread > SPREAD_ON
        )


def raised(s: Seen) -> bool:
    """Erguida e de frente: apoiada na mesa ou largada no colo, a mão não comanda nada."""
    return s.y < 0.85 and s.f.upright > 0.45 and abs(s.facing) > 0.5


def look(frame: HandFrame) -> list[Seen]:
    seen = []
    for hand in frame.hands:
        f = extract(hand, frame.aspect)
        if f is None or not all(map(math.isfinite, (*f.anchor, f.scale, f.pinch_index))):
            continue
        world = np.asarray(hand.world, dtype=float)
        palm = float(np.linalg.norm(world[[5, 9, 17]] - world[0], axis=1).mean())
        spread = float(np.linalg.norm(world[8] - world[20])) / max(palm, 1e-6)
        facing = f.facing if hand.side == "right" else -f.facing
        seen.append(Seen(hand, f, f.anchor[0] * frame.aspect, f.anchor[1], spread, facing))
    return seen


def gap(a: Seen, b: Seen) -> float:
    """Distância entre mãos, em metros."""
    return math.hypot(a.x - b.x, a.y - b.y) / math.sqrt(a.f.scale * b.f.scale)
