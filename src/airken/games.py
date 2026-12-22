"""Jogos curtos para treinar a mão. Enquanto se joga, o airken mede e acerta o controle.

Recebem os comandos no lugar do Windows, como o tutorial: nada do que se faz aqui chega aos
programas. ``feed`` vem da thread dos gestos; ``view`` é lido pela interface.
"""

from __future__ import annotations

import math
import random
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from airken.config import GestureConfig
from airken.types import (
    ButtonDown,
    CloseGrabbed,
    Command,
    EngineState,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    Mode,
)

NAMES = {"aim": "Alvos", "flick": "Petelecos", "grab": "Encaixe"}
HOW = {
    "aim": "Leve o cursor até o círculo e clique com a pinça",
    "flick": "Dê um peteleco para o lado da seta",
    "grab": "Feche a mão no bloco, leve até o contorno e abra",
}
COUNTDOWN = 1.6  # s com a mão à vista até valer
REST = 0.45  # s entre um e outro
# Botões do fim, em tela normalizada: (x0, y0, x1, y1)
AGAIN, LEAVE = (0.30, 0.72, 0.48, 0.82), (0.52, 0.72, 0.70, 0.82)

SIZES = (0.060, 0.060, 0.050, 0.050, 0.042, 0.042, 0.035, 0.035, 0.030, 0.030, 0.026, 0.026,
         0.022, 0.022, 0.020, 0.020)  # fmt: skip
FORGIVE = 1.15  # raio que ainda conta como acerto
ARROWS = 16
ARROW_SECONDS = 3.0
SAME_HAND = 0.35  # s em que o movimento contrário é só a mão voltando
BLOCKS = 7
BLOCK = 0.075  # meio lado, em alturas de tela
FIT = 0.055

OVERSHOOT, SHORT = 0.14, 0.03  # frações da distância
STROKES = 1.5  # empurrões por alvo; mais que isto é cursor lento
SHAKE = 0.0035  # alturas de tela de vaivém com a mão mirando
ALMOST = (0.55, 0.12)  # pinça que chegou perto de clicar, e quando conta outra
SPEED_LIMITS = (0.4, 2.5)
SIDES = ((0, -1), (1, 0), (0, 1), (-1, 0))


@dataclass(frozen=True, slots=True)
class GameView:
    game: str
    phase: str = "wait"  # wait, ready, play, done
    index: int = 0
    total: int = 0
    score: int = 0
    combo: int = 0
    gained: int = 0  # pontos do último acerto; negativo = erro
    count: float = 0.0  # 0..1 da contagem inicial, ou do tempo da seta
    spot: tuple[float, float] | None = None  # alvo, ou onde o bloco está
    size: float = 0.0
    slot: tuple[float, float] | None = None
    held: bool = False
    arrow: tuple[int, int] | None = None
    cursor: tuple[float, float] | None = None
    pinch: float = 0.0
    advice: tuple[str, ...] = ()
    hover: str = ""  # "again" ou "leave"
    choice: str = ""


@dataclass(slots=True)
class _Try:
    """O caminho até um alvo."""

    start: tuple[float, float]
    goal: tuple[float, float]
    since: float
    path: list[tuple[float, float, float]] = field(default_factory=list)


class Game:
    """O que os três têm em comum: contagem, pontos, sequência e o fim."""

    name = ""
    total = 0
    flicks = False  # o peteleco vale; sem isto, ir rápido até um alvo seria tomado por um

    def __init__(self, aspect: float = 16 / 9, rng: random.Random | None = None) -> None:
        self.aspect = aspect
        self._rng = rng or random.Random()
        self._lock = threading.Lock()
        self._view = GameView(self.name, total=self.total)
        self._ready: float | None = None
        self._next: float | None = None
        self._since = 0.0

    @property
    def view(self) -> GameView:
        with self._lock:
            return self._view

    def _show(self, **changes) -> None:
        self._view = replace(self._view, **changes)

    def pose(self, name: str) -> None:
        pass

    def feed(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        with self._lock:
            self._show(cursor=state.cursor, pinch=state.pinch)
            seen = state.mode not in (Mode.IDLE, Mode.ARMING)
            match self._view.phase:
                case "wait" | "ready":
                    self._ready = (t if self._ready is None else self._ready) if seen else None
                    done = 0.0 if self._ready is None else (t - self._ready) / COUNTDOWN
                    self._show(phase="ready" if seen else "wait", count=min(done, 1.0))
                    if done >= 1:
                        self._show(phase="play", count=0.0)
                        self._deal(t)
                case "play":
                    if self._next is not None:
                        if t < self._next:
                            return
                        self._next = None
                        if self._view.index >= self.total:
                            self._show(phase="done", advice=self._advice(), count=0.0)
                            return
                        self._deal(t)
                    self._play(commands, state, t)
                case "done":
                    self._finish(commands, state)

    def _finish(self, commands: Sequence[Command], state: EngineState) -> None:
        over = ""
        if state.cursor is not None:
            x, y = state.cursor
            for name, (x0, y0, x1, y1) in (("again", AGAIN), ("leave", LEAVE)):
                if x0 <= x <= x1 and y0 <= y <= y1:
                    over = name
        self._show(hover=over)
        if over and any(isinstance(c, ButtonDown) for c in commands):
            self._show(choice=over)

    def _score(self, points: int, t: float) -> None:
        view = self._view
        combo = view.combo + 1 if points > 0 else 0
        gained = round(points * (1 + min(combo - 1, 5) / 10)) if points > 0 else -1
        self._show(
            score=view.score + max(gained, 0), combo=combo, gained=gained, index=view.index + 1
        )
        self._next = t + REST

    def _away(self, a: tuple[float, float], b: tuple[float, float]) -> float:
        return math.hypot((a[0] - b[0]) * self.aspect, a[1] - b[1])

    def _place(self, away_from: tuple[float, float], least: float) -> tuple[float, float]:
        for _ in range(40):
            spot = self._rng.uniform(0.10, 0.90), self._rng.uniform(0.18, 0.86)
            if self._away(spot, away_from) >= least:
                break
        return spot

    # cada jogo

    def _deal(self, t: float) -> None:
        raise NotImplementedError

    def _play(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        raise NotImplementedError

    def _advice(self) -> tuple[str, ...]:
        return ()

    def tuned(self, config: GestureConfig) -> tuple[dict[str, float], tuple[str, ...]]:
        """O que mudar no controle, com a explicação de cada mudança."""
        return {}, ()


class Aim(Game):
    name = "aim"
    total = len(SIZES)

    def __init__(self, *args, **options) -> None:
        super().__init__(*args, **options)
        self._tries: list[_Try] = []
        self._misses = 0
        self._almost = 0
        self._rising = False
        self._peak = 0.0

    def _deal(self, t: float) -> None:
        here = self._view.cursor or (0.5, 0.5)
        spot = self._place(here, 0.28)
        self._tries.append(_Try(here, spot, t))
        self._show(spot=spot, size=SIZES[self._view.index])

    def _play(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        now, view = self._tries[-1], self._view
        if state.cursor is not None:
            now.path.append((t, *state.cursor))
        on = state.cursor is not None and self._away(state.cursor, now.goal) <= view.size * 1.5
        self._watch_pinch(state.pinch if on else 0.0)
        for command in commands:
            if isinstance(command, ButtonDown) and command.button == "left":
                self._peak = 0.0  # este toque deu certo
                if self._away((command.x, command.y), now.goal) > view.size * FORGIVE:
                    self._misses += 1
                    self._show(gained=-1, combo=0)
                    continue
                hard = math.log2(self._away(now.start, now.goal) / (2 * view.size) + 1)
                self._score(min(round(100 * hard / max(1.1 * (t - now.since), 0.3)), 300), t)
                self._show(spot=None)
                return

    def _watch_pinch(self, pinch: float) -> None:
        """Conta os toques que quase clicaram: subiram, não chegaram e voltaram."""
        self._peak = max(self._peak, pinch)
        if self._peak >= ALMOST[0] and pinch <= self._peak - 0.35:
            self._almost += self._peak < 1.0
            self._peak = 0.0

    def tuned(self, config: GestureConfig) -> tuple[dict[str, float], tuple[str, ...]]:
        done = [self._measure(one) for one in self._tries if len(one.path) >= 5]
        if len(done) < self.total // 2:
            return {}, ()
        over, strokes, shake = (_median([one[i] for one in done]) for i in range(3))
        changes, why = {}, []
        speed = config.pointer_speed
        if over > OVERSHOOT:
            speed *= 0.88
            why.append("Cursor um pouco mais lento: você passava dos alvos")
        elif over < SHORT and strokes > STROKES:
            speed *= 1.12
            why.append("Cursor um pouco mais rápido: a mão precisava de vários empurrões")
        speed = round(min(max(speed, SPEED_LIMITS[0]), SPEED_LIMITS[1]), 2)
        if speed != config.pointer_speed:
            changes["pointer_speed"] = speed
        else:
            why.clear()
        if shake > SHAKE and config.steady < 0.8:
            changes["steady"] = round(config.steady + 0.15, 2)
            why.append("Mais firmeza: a mão tremia na hora de mirar")
        if self._almost >= 4 and config.ease < 0.8:
            changes["ease"] = round(config.ease + 0.15, 2)
            why.append("Toque mais leve: algumas pinças quase clicaram")
        return changes, tuple(why)

    def _measure(self, one: _Try) -> tuple[float, float, float]:
        """Quanto passou do alvo, quantos empurrões e quanto tremeu mirando."""
        gx, gy = (one.goal[0] - one.start[0]) * self.aspect, one.goal[1] - one.start[1]
        length = max(math.hypot(gx, gy), 1e-6)
        along = [
            ((x - one.start[0]) * self.aspect * gx + (y - one.start[1]) * gy) / length**2
            for _, x, y in one.path
        ]
        # Um empurrão termina quando a mão para longe do alvo
        strokes, moving, still = 0, False, 0.0
        for before, after in zip(one.path, one.path[1:], strict=False):
            dt = max(after[0] - before[0], 1e-3)
            fast = self._away(before[1:], after[1:]) / dt > 0.12
            still = 0.0 if fast else still + dt
            if fast and not moving:
                moving, strokes = True, strokes + 1
            elif moving and still > 0.08:
                moving = False
        end = one.path[-1][0]
        aiming = [p for p in one.path if end - 0.45 <= p[0] <= end - 0.10]
        shake = 0.0
        if len(aiming) >= 5:
            steps = [
                ((b[1] - a[1]) * self.aspect, b[2] - a[2])
                for a, b in zip(aiming, aiming[1:], strict=False)
            ]
            # Só conta o que volta atrás: frear ao chegar não é tremer
            turns = [
                (bx - ax) ** 2 + (by - ay) ** 2 if ax * bx + ay * by < 0 else 0.0
                for (ax, ay), (bx, by) in zip(steps, steps[1:], strict=False)
            ]
            shake = math.sqrt(sum(turns) / len(turns))
        return max(max(along) - 1, 0.0), strokes, shake

    def _advice(self) -> tuple[str, ...]:
        if self._misses >= 5:
            return ("Pare em cima do alvo antes de pinçar",)
        return ()


class Flicks(Game):
    name = "flick"
    total = ARROWS
    flicks = True

    def __init__(self, *args, **options) -> None:
        super().__init__(*args, **options)
        self._times: list[float] = []
        self._wrong = self.late = 0
        self._last: tuple[int, int] | None = None

    def _deal(self, t: float) -> None:
        # Nunca a volta do anterior: a mão ainda está por lá
        back = None if self._last is None else (-self._last[0], -self._last[1])
        self._last = self._rng.choice([side for side in SIDES if side != back])
        self._since = t
        self._show(arrow=self._last, count=0.0)

    def _play(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        side = self._view.arrow
        self._show(count=min((t - self._since) / ARROW_SECONDS, 1.0))
        for command in commands:
            if not isinstance(command, Flick):
                continue
            size = math.hypot(command.dx, command.dy) or 1.0
            match_ = (command.dx * side[0] + command.dy * side[1]) / size
            if match_ < -0.6 and t - self._since < SAME_HAND:
                continue
            self._times.append(t - self._since)
            right = match_ >= math.cos(math.radians(45))
            self._wrong += not right
            self._score(max(round(140 - 60 * (t - self._since)), 20) if right else 0, t)
            self._show(arrow=None)
            return
        if t - self._since >= ARROW_SECONDS:
            self.late += 1
            self._score(0, t)
            self._show(arrow=None)

    def _advice(self) -> tuple[str, ...]:
        if self.late >= 4:
            return ("Mais curto e mais rápido: dois centímetros, de uma vez, e pare",)
        if self._wrong >= 4:
            return ("Mova a mão toda, reto para o lado da seta",)
        return ()


class Fit(Game):
    name = "grab"
    total = BLOCKS

    def __init__(self, *args, **options) -> None:
        super().__init__(*args, **options)
        self._grip: tuple[float, float] | None = None  # do cursor ao centro do bloco
        self._empty = 0

    def _deal(self, t: float) -> None:
        block = self._place((0.5, 0.5), 0.1)
        self._since = t
        self._show(spot=block, slot=self._place(block, 0.40), size=BLOCK, held=False)

    def _play(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        for command in commands:
            view = self._view
            match command:
                case GrabStart(x, y):
                    dx, dy = view.spot[0] - x, view.spot[1] - y
                    if max(abs(dx) * self.aspect, abs(dy)) <= BLOCK * 1.3:
                        self._grip = dx, dy
                        self._show(held=True)
                    else:
                        self._empty += 1
                case GrabMove(x, y) if self._grip:
                    self._show(spot=(x + self._grip[0], y + self._grip[1]))
                case GrabEnd() | CloseGrabbed() if self._grip:
                    self._grip = None
                    self._show(held=False)
                    if self._away(view.spot, view.slot) <= FIT:
                        took = t - self._since
                        self._score(max(round(260 - 40 * took), 40), t)
                        self._show(spot=None, slot=None)
                        return

    def _advice(self) -> tuple[str, ...]:
        if self._empty >= 3:
            return ("Pare o cursor sobre o bloco e feche a mão de uma vez",)
        return ()


GAMES = {game.name: game for game in (Aim, Flicks, Fit)}


def _median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]
