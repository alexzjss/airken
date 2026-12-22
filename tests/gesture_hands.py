"""Simulador de movimentos para testar os gestos, com a mão de ``airken.handmodel``."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

import numpy as np

from airken.config import GestureConfig
from airken.gestures import GestureEngine
from airken.handmodel import (  # noqa: F401
    FIST,
    GRIP,
    LOOSE,
    LOOSE_MIDDLE,
    LOOSE_TAP,
    LOOSE_TWO,
    LOOSE_V,
    LOOSE_V_TAP,
    MIDDLE_PINCH,
    OPEN,
    PINCH,
    POINT,
    POINT_PINCH,
    TWO,
    Pose,
    joints,
)
from airken.types import Hand, HandFrame

OBLIQUE = dict(roll=-32, pitch=-38, yaw=18, aspect=9 / 16, scale=1.2, noise=1.5 / 1280)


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
        self.config = config or GestureConfig(move="push")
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
