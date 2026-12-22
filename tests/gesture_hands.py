"""Mão sintética (cinemática direta) e simulador de movimentos para testar os gestos.

Referencial da mão direita com a palma para a câmera, já espelhada: x para a direita, y para
baixo, z para longe da câmera. O polegar fica em x negativo e os dedos dobram para -z.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

from airken.config import GestureConfig
from airken.gestures import GestureEngine
from airken.types import Hand, HandFrame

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
OBLIQUE = dict(roll=-32, pitch=-38, yaw=18, aspect=9 / 16, scale=1.2, noise=1.5 / 1280)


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


@dataclass(frozen=True)
class View:
    side: str = "right"
    scale: float = 1.6  # alturas de imagem por metro: ~60 cm da câmera
    roll: float = 0.0  # graus, no plano da imagem
    pitch: float = 0.0  # dedos para a câmera (positivo) ou para longe
    yaw: float = 0.0
    aspect: float = 16 / 9
    noise: float = 0.0  # desvio padrão em alturas de imagem; o 3D recebe o equivalente ×2


def render(hand: np.ndarray, anchor, view: View, rng: np.random.Generator | None = None) -> Hand:
    world = hand.copy()
    if view.side == "left":
        world[:, 0] *= -1
    cx, sx = math.cos(math.radians(view.pitch)), math.sin(math.radians(view.pitch))
    cy, sy = math.cos(math.radians(view.yaw)), math.sin(math.radians(view.yaw))
    cz, sz = math.cos(math.radians(view.roll)), math.sin(math.radians(view.roll))
    rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    world = world @ (rz @ ry @ rx).T
    pivot = 0.75 * world[[5, 9, 13, 17]].mean(axis=0) + 0.25 * world[0]
    image = np.asarray(anchor) * (view.aspect, 1.0) + (world - pivot)[:, :2] * view.scale
    if rng is not None and view.noise:
        image = image + rng.normal(0, view.noise, image.shape)
        world = world + rng.normal(0, 2 * view.noise / view.scale, world.shape)
    return Hand(
        side=view.side,
        score=0.95,
        points=(image / (view.aspect, 1.0)).astype(np.float32),
        world=(world - world.mean(axis=0)).astype(np.float32),
    )


class Sim:
    """Conduz um motor com movimentos suaves; posições em METROS a partir do centro da imagem."""

    def __init__(
        self, fps: float = 30, config: GestureConfig | None = None, seed=0, flicker=0.0, **view
    ):
        self.config = config or GestureConfig()
        self.engine = GestureEngine(self.config)
        self.view = View(**view)
        self.rng = np.random.default_rng(seed)
        self.fps = fps
        self.flicker = flicker  # fração dos quadros com o rótulo da mão trocado
        self.t = 100.0
        self.pose = OPEN
        self.at = np.zeros(2)
        self.log: list[tuple[float, object]] = []
        self.states: list = []

    def anchor(self, at) -> np.ndarray:
        return 0.5 + np.asarray(at) * self.view.scale / (self.view.aspect, 1.0)

    def hand(self, pose: Pose | None = None, at=None, target: Pose | None = None, mix=0.0) -> Hand:
        at = self.at if at is None else at
        hand = render(joints(pose or self.pose, target, mix), self.anchor(at), self.view, self.rng)
        if self.flicker and self.rng.random() < self.flicker:
            hand = replace(hand, side="left" if hand.side == "right" else "right")
        return hand

    def feed(self, *hands: Hand) -> list:
        """Um quadro. Sem mãos, um quadro vazio."""
        self.t += 1 / self.fps
        out = self.engine.process(HandFrame(0, self.t, self.view.aspect, hands))
        return self._record(out)

    def _record(self, out) -> list:
        self.states.append(out.state)
        self.log += [(self.t, c) for c in out.commands]
        return list(out.commands)

    def go(self, pose: Pose | None = None, to=None, secs: float = 0.2, linear=False) -> list:
        """Interpola pose e posição ao mesmo tempo; devolve os comandos emitidos."""
        pose, to = pose or self.pose, self.at if to is None else np.asarray(to, dtype=float)
        frames = max(1, round(secs * self.fps))
        commands, start = [], self.at
        for i in range(1, frames + 1):
            u = i / frames
            s = u if linear else u**3 * (10 - 15 * u + 6 * u * u)
            commands += self.feed(self.hand(self.pose, start + (to - start) * s, pose, s))
        self.pose, self.at = pose, to
        return commands

    def hold(self, secs: float) -> list:
        return self.go(secs=secs)

    def gone(self, secs: float) -> list:
        return [c for _ in range(max(1, round(secs * self.fps))) for c in self.feed()]

    def tick(self, secs: float) -> list:
        self.t += secs
        return self._record(self.engine.tick(self.t))

    def arm(self, at=(0.0, 0.0)) -> Sim:
        self.at, self.pose = np.asarray(at, dtype=float), OPEN
        self.hold(self.config.arm_seconds + 0.3)
        assert self.mode.value == "pointing", self.mode
        self.log.clear()
        self.states.clear()
        return self

    def turn(self, **view) -> None:
        self.view = replace(self.view, **view)

    @property
    def mode(self):
        return self.engine._state().mode

    @property
    def cursor(self) -> np.ndarray:
        return np.array(self.engine._state().cursor)


def kinds(commands, *ignore) -> list[str]:
    """Nomes dos comandos, sem os contínuos."""
    skip = {"MoveTo", "GrabMove", "Scroll", *ignore}
    return [n for c in commands if (n := type(c).__name__) not in skip]
