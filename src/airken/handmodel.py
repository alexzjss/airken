"""Mão sintética por cinemática direta: anima os gestos na interface e os simula nos testes.

Referencial da mão direita com a palma para a câmera, já espelhada: x para a direita, y para
baixo, z para longe da câmera. O polegar fica em x negativo e os dedos dobram para -z.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

# Metros, medidas de uma mão adulta: base, e comprimentos das falanges de cada dedo
_BASES = np.array(
    [[-0.026, -0.088, 0], [-0.004, -0.092, 0], [0.017, -0.086, 0], [0.036, -0.075, 0]]
)
_BONES = np.array(
    [[0.040, 0.025, 0.021], [0.044, 0.028, 0.022], [0.040, 0.027, 0.022], [0.032, 0.020, 0.019]]
)
_SPREAD = np.radians([-7, 0, 6, 14])
_THUMB_BASE = np.array([-0.025, -0.022, -0.012])
_THUMB_BONES = (0.036, 0.032, 0.026)


@dataclass(frozen=True)
class Pose:
    curls: tuple[float, float, float, float]  # 0 esticado .. 1 punho
    thumb: tuple[float, float, float]  # deslocamento da ponta em relação a ``touch``
    touch: int | None = None  # ponto da mão que a ponta do polegar segue
    splay: float = 1.0  # abertura lateral do indicador; negativa = encostado no médio


OPEN = Pose((0.0, 0.0, 0.0, 0.0), (-0.085, -0.080, -0.015))
CORNER = Pose((0.0, 0.95, 0.95, 0.95), (-0.085, -0.080, -0.015))  # um L
POINT = Pose((0.0, 0.85, 0.95, 0.95), (0.0, 0.0, -0.014), 10)
PINCH = Pose((0.42, 0.15, 0.08, 0.05), (-0.004, 0.004, -0.012), 8)
GRIP = Pose((0.52, 0.55, 0.58, 0.60), (-0.004, 0.004, -0.012), 8)  # pinça com dedos dobrados
POINT_PINCH = Pose((0.48, 0.85, 0.95, 0.95), (-0.004, 0.004, -0.012), 8)
MIDDLE_PINCH = Pose((0.05, 0.52, 0.10, 0.05), (-0.004, 0.004, -0.012), 12)
FIST = Pose((1.0, 1.0, 1.0, 1.0), (0.004, 0.0, -0.014), 6)
TWO = Pose((0.0, 0.0, 0.90, 0.92), (0.0, 0.0, -0.014), 14, -0.5)

# Como o usuário do primeiro teste usa a mão: dedos soltos, polegar descansando por perto e
# pinça em que as pontas mal se encostam.
LOOSE = Pose((0.08, 0.68, 0.74, 0.72), (-0.024, 0.008, -0.012), 10)  # um dedo
LOOSE_V = Pose((0.05, 0.08, 0.62, 0.60), (-0.022, 0.010, -0.010), 6, 2.4)  # dois separados
LOOSE_TWO = Pose((0.08, 0.10, 0.62, 0.60), (-0.022, 0.010, -0.010), 6, -0.4)  # dois juntos
LOOSE_TAP = Pose((0.42, 0.68, 0.74, 0.72), (-0.004, 0.005, -0.012), 8)
LOOSE_V_TAP = Pose((0.42, 0.25, 0.62, 0.60), (-0.006, 0.007, -0.013), 8, 1.0)
LOOSE_MIDDLE = Pose((0.05, 0.50, 0.62, 0.60), (-0.006, 0.007, -0.013), 12)


def _finger(i: int, curl: float, splay: float = 1.0) -> np.ndarray:
    joints, angle, side = [_BASES[i]], 0.0, _SPREAD[i] * (1 - curl) * splay
    for bone, limit in zip(_BONES[i], (80, 100, 65), strict=True):
        angle += math.radians(limit) * curl
        along = math.cos(angle)
        step = np.array([math.sin(side) * along, -math.cos(side) * along, -math.sin(angle)])
        joints.append(joints[-1] + bone * step)
    return np.array(joints)


def _thumb(target: np.ndarray) -> np.ndarray:
    """FABRIK: basta que a ponta chegue ao alvo com ossos de comprimento certo."""
    p = np.linspace(_THUMB_BASE, target, 4) + np.array(
        [[0, 0, 0], [-0.01, 0, 0], [-0.008, 0, 0], [0, 0, 0]]
    )
    for _ in range(6):
        p[3] = target
        for i in (2, 1, 0):
            p[i] = p[i + 1] + (p[i] - p[i + 1]) * (_THUMB_BONES[i] / math.dist(p[i], p[i + 1]))
        p[0] = _THUMB_BASE
        for i in (0, 1, 2):
            p[i + 1] = p[i] + (p[i + 1] - p[i]) * (_THUMB_BONES[i] / math.dist(p[i], p[i + 1]))
    return p


def _tip(pose: Pose, hand: np.ndarray) -> np.ndarray:
    base = np.zeros(3) if pose.touch is None else hand[pose.touch]
    return base + np.array(pose.thumb)


@lru_cache(maxsize=4096)
def joints(a: Pose, b: Pose | None = None, mix: float = 0.0) -> np.ndarray:
    """21 pontos em metros, interpolando entre duas poses."""
    b = b or a
    hand = np.zeros((21, 3))
    for i in range(4):
        curl = a.curls[i] + (b.curls[i] - a.curls[i]) * mix
        splay = a.splay + (b.splay - a.splay) * mix if i == 0 else 1.0
        hand[5 + 4 * i : 9 + 4 * i] = _finger(i, curl, splay)
    hand[1:5] = _thumb(_tip(a, hand) * (1 - mix) + _tip(b, hand) * mix)
    return hand
