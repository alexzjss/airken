"""Um objeto no ar: girar com uma pinça, aproximar com duas, desmontar com dois punhos."""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from airken.types import (
    ButtonDown,
    ButtonUp,
    Command,
    MoveTo,
    Option,
    Resize,
    ResizeStart,
    Scroll,
    StageView,
    Target,
    Zoom,
)

FULL_TURN = 260.0  # graus ao atravessar uma altura de tela
SPIN_KEEP = 0.9  # s até o embalo cair a um terço
SPIN_MOST = 400.0  # graus/s
WINDOW = 0.1  # s de movimento que contam para o embalo
SIZES = (0.3, 5.0)
START = (-32.0, 18.0, 1.0)  # volta, altura e tamanho
FACING = (0.0, 0.0, 1.0)  # uma imagem começa de frente
OPENING = 6.0  # por segundo: quão depressa abre ou fecha
ROW, BUTTON = (0.90, 0.965), 0.13


@dataclass(frozen=True, slots=True)
class Model:
    """O que se sabe do objeto aberto; ``name`` vazio enquanto ele carrega."""

    name: str = ""
    parts: int = 1
    flat: bool = False  # uma imagem


class Viewer:
    kind = "model"
    idle = 240.0

    def __init__(
        self,
        model: Callable[[], Model],
        aspect: float,
        sound: Callable[[str], None] = lambda name: None,
    ) -> None:
        self.asked: list[str] = []
        self.over = False
        self._model, self._aspect, self._sound = model, aspect, sound
        self._yaw, self._pitch, self._size = START
        self._open = self._goal = 0.0
        self._from = 0.0  # abertura quando os dois punhos fecharam
        self._spin = (0.0, 0.0)
        self._cursor = (0.5, 0.5)
        self._dragging = False
        self._path: deque[tuple[float, float, float]] = deque()
        self._t: float | None = None
        self._name = ""  # o que já foi mostrado

    @property
    def view(self) -> StageView:
        options, boxes = self._buttons()
        model = self._model()
        return StageView(
            self.kind,
            model.name or "Abrindo…",
            options=options,
            selected=-1 if self._dragging else self._under(),
            sticky=True,
            boxes=boxes,
            reading="" if model.parts < 2 else f"{model.parts} peças",
            poses=((round(self._yaw, 1), round(self._pitch, 1), round(self._size, 3),
                    round(self._open, 3)),),
        )  # fmt: skip

    def _buttons(self) -> tuple[tuple[Option, ...], tuple[Target, ...]]:
        options = [Option("reset", "Recomeçar", "undo"), Option("close", "Fechar", "close")]
        if self._model().parts > 1:
            name = "Montar" if self._goal > 0.3 else "Desmontar"
            options.insert(0, Option("open", name, "expand"))
        left = 0.5 - len(options) * BUTTON / 2
        boxes = tuple(
            Target(left + n * BUTTON + 0.005, ROW[0], left + (n + 1) * BUTTON - 0.005, ROW[1])
            for n in range(len(options))
        )
        return tuple(options), boxes

    def _under(self) -> int:
        x, y = self._cursor
        boxes = self._buttons()[1]
        return next((n for n, b in enumerate(boxes) if b.x0 <= x <= b.x1 and b.y0 <= y <= b.y1), -1)

    def take(self, command: Command, t: float) -> None:
        match command:
            case MoveTo(x, y):
                dx, dy = (x - self._cursor[0]) * self._aspect, y - self._cursor[1]
                self._cursor = (x, y)
                if self._dragging:
                    self._turn(dx * FULL_TURN, dy * FULL_TURN)
                    self._path.append((t, dx, dy))
            case ButtonDown(x, y, "left"):
                self._cursor, self._spin = (x, y), (0.0, 0.0)
                if (found := self._under()) >= 0:
                    self._press(self._buttons()[0][found].id)
                else:
                    self._dragging = True
                    self._path.clear()
            case ButtonUp(button="left") if self._dragging:
                self._dragging = False
                recent = [p for p in self._path if t - p[0] <= WINDOW]
                # O que ainda andava quando a pinça abriu continua girando
                self._spin = tuple(
                    min(max(sum(p[axis] for p in recent) / WINDOW * FULL_TURN, -SPIN_MOST),
                        SPIN_MOST)
                    for axis in (1, 2)
                )  # fmt: skip
            case Zoom(amount, turn):
                self._scale(amount / 5)
                self._turn(turn, 0.0)
            case Scroll(_, dy):
                self._scale(dy / 8)
            case ResizeStart():
                self._from = self._goal
            case Resize(scale_x, scale_y) if self._model().parts > 1:
                wide = max(scale_x, scale_y) if scale_x * scale_y >= 1 else min(scale_x, scale_y)
                self._goal = min(max(self._from + (wide - 1) * 0.8, 0.0), 1.0)

    def let_go(self) -> None:
        self._dragging = False

    def step(self, t: float) -> None:
        dt, self._t = min(t - (self._t or t), 0.1), t
        if (model := self._model()).name != self._name:
            self._name = model.name
            self._restart()
        if any(self._spin):
            self._turn(self._spin[0] * dt, self._spin[1] * dt)
            keep = math.exp(-dt / SPIN_KEEP)
            self._spin = tuple(v * keep if abs(v) > 2 else 0.0 for v in self._spin)
        self._open += (self._goal - self._open) * (1 - math.exp(-OPENING * dt))
        if abs(self._goal - self._open) < 0.002:
            self._open = self._goal

    def _restart(self) -> None:
        self._yaw, self._pitch, self._size = FACING if self._model().flat else START
        self._goal = 0.0

    def _turn(self, yaw: float, pitch: float) -> None:
        self._yaw = (self._yaw + yaw + 180) % 360 - 180
        self._pitch = min(max(self._pitch + pitch, -88.0), 88.0)

    def _scale(self, doublings: float) -> None:
        self._size = min(max(self._size * 2**doublings, SIZES[0]), SIZES[1])

    def _press(self, name: str) -> None:
        self._sound("choose")
        if name == "open":
            self._goal = 0.0 if self._goal > 0.3 else 1.0
        elif name == "reset":
            self._restart()
        else:
            self.over = True
