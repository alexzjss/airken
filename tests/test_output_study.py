"""Usuário simulado apontando em telas densas: a mira ajuda sem trocar o alvo."""

import math
import random
from types import SimpleNamespace

import pytest

from airken.config import AssistConfig
from airken.output import driver as driver_module
from airken.output.driver import OutputDriver
from airken.types import ButtonDown, ButtonUp, MoveTo, Target, TargetSet

ASPECT = 16 / 9
PX = 1 / 1080


def box(x: float, y: float, w: float, h: float, kind: str = "button") -> Target:
    """Pixels de uma tela 1920x1080 -> normalizado."""
    return Target(x / 1920, y / 1080, (x + w) / 1920, (y + h) / 1080, kind)


TOOLBAR = tuple(box(500 + i * 32, 90 + r * 32, 28, 28) for i in range(14) for r in range(2))
LINKS = tuple(box(300, 200 + i * 26, 140 + 37 * i % 160, 18, "link") for i in range(24))
SPARSE = (
    box(300, 300, 90, 32),
    box(1200, 250, 120, 32),
    box(900, 700, 28, 28),
    box(1500, 850, 60, 24),
    box(500, 800, 80, 24, "link"),
    box(100, 100, 1700, 900, "document"),
)
LAYOUTS = {"toolbar": TOOLBAR, "links": LINKS, "sparse": SPARSE}


class Source:
    def __init__(self, clock: SimpleNamespace, targets: tuple[Target, ...]) -> None:
        self.clock, self.all, self.set, self.asked = clock, targets, TargetSet(), []

    def look_at(self, x: float, y: float, radius: float) -> None:
        self.asked.append((self.clock.now, x, y, radius))
        near = tuple(
            t
            for t in self.all
            if math.hypot(max(t.x0 - x, 0, x - t.x1) * ASPECT, max(t.y0 - y, 0, y - t.y1)) < radius
        )
        self.set = TargetSet(self.clock.now + 0.04, near)  # a leitura leva 40 ms

    def latest(self) -> TargetSet:
        return self.set

    def close(self) -> None: ...


class Screen:
    def __init__(self) -> None:
        self.log: list[object] = []

    def execute(self, command: object) -> None:
        self.log.append(command)

    def release_all(self) -> None:
        self.log.append("release")

    def close(self) -> None: ...


class Rig:
    """Driver sem thread, com o tempo na mão."""

    def __init__(self, monkeypatch, targets=(), **config) -> None:
        self.clock = SimpleNamespace(now=100.0)
        monkeypatch.setattr(
            driver_module, "time", SimpleNamespace(perf_counter=lambda: self.clock.now)
        )
        self.screen, self.source = Screen(), Source(self.clock, tuple(targets))
        self.driver = OutputDriver(self.screen, AssistConfig(**config), self.source)

    def do(self, *commands) -> None:
        for command in commands:
            self.driver.execute(command)
        self.driver._cycle()

    def run(self, seconds: float) -> None:
        for _ in range(round(seconds * 120)):
            self.clock.now += 1 / 120
            self.driver._cycle()


def attempt(rig: Rig, rng: random.Random, goal: Target, fps: float = 30.0) -> int:
    """Um alcance balístico, correções vistas com atraso e um clique que empurra a mão.

    Devolve 1 no alvo, -1 em outro alvo e 0 no vazio.
    """
    hand = [rng.uniform(0.2, 0.7) * ASPECT, rng.uniform(0.35, 0.9)]
    centre = ((goal.x0 + goal.x1) / 2 * ASPECT, (goal.y0 + goal.y1) / 2)
    half = ((goal.x1 - goal.x0) / 2 * ASPECT, (goal.y1 - goal.y0) / 2)
    rig.clock.now += 1.0

    def frame() -> None:
        rig.do(MoveTo((hand[0] + rng.gauss(0, 0.0008)) / ASPECT, hand[1] + rng.gauss(0, 0.0008)))
        rig.run(1 / fps)

    for _ in range(3):
        frame()
    for stroke in range(4):
        shown = rig.driver.cursor
        gap = [centre[0] - shown[0] * ASPECT, centre[1] - shown[1]]
        if stroke and abs(gap[0]) < half[0] + 4 * PX and abs(gap[1]) < half[1] + 4 * PX:
            break
        distance = math.hypot(*gap)
        length = rng.gauss(0.97, 0.07)
        side = rng.gauss(0, 0.04)
        move = (gap[0] * length - gap[1] * side, gap[1] * length + gap[0] * side)
        start, frames = tuple(hand), round((0.25 + 0.5 * distance) * fps)
        for i in range(1, frames + 1):
            u = i / frames
            s = u**3 * (10 - 15 * u + 6 * u * u)
            hand[:] = start[0] + move[0] * s, start[1] + move[1] * s
            frame()
        for _ in range(round(0.2 * fps)):
            frame()
    push = (rng.gauss(0, 5 * PX), rng.gauss(0, 5 * PX))  # a pinça desloca a mão
    hand = [hand[0] + push[0], hand[1] + push[1]]
    rig.screen.log.clear()
    x, y = hand[0] / ASPECT, hand[1]
    rig.do(ButtonDown(x, y))
    rig.run(0.08)
    rig.do(ButtonUp(x, y))
    down, up = (c for c in rig.screen.log if isinstance(c, ButtonDown | ButtonUp))
    assert (down.x, down.y) == (up.x, up.y), (down, up, rig.driver._offset)
    for item in rig.source.all:
        if (
            item.kind != "document"
            and item.x0 <= down.x <= item.x1
            and item.y0 <= down.y <= item.y1
        ):
            return 1 if item is goal else -1
    return 0


def study(monkeypatch, layout: str, magnet: float, trials: int) -> tuple[float, float]:
    rng = random.Random(7)
    results = []
    goals = [t for t in LAYOUTS[layout] if t.kind != "document"]
    rig = Rig(monkeypatch, LAYOUTS[layout], magnet=magnet)
    for i in range(trials):
        results.append(attempt(rig, random.Random(i), rng.choice(goals)))
    return results.count(1) / trials, results.count(-1) / trials


@pytest.mark.parametrize("layout", LAYOUTS)
def test_assist_raises_hits_without_raising_wrong_ones(monkeypatch, layout: str) -> None:
    plain_hits, plain_wrong = study(monkeypatch, layout, 0.0, 60)
    hits, wrong = study(monkeypatch, layout, 0.6, 60)
    assert hits > plain_hits
    assert wrong <= plain_wrong
