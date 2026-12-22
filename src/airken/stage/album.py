"""Os arquivos de uma pasta, um por vez: varrer folheia, jogar separa, puxar abre.

Separar aqui só anota. Os arquivos mudam de lugar quando a pessoa sai, então desfazer é na hora
e uma parada de emergência não mexe em nada.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    Command,
    Flick,
    MoveTo,
    Option,
    Shortcut,
    StageView,
    Target,
)

SIDES = {  # onde soltar, em telas; a interface desenha nos mesmos lugares
    "left": Target(0.0, 0.14, 0.15, 0.84, kind="left"),
    "right": Target(0.85, 0.14, 1.0, 0.84, kind="right"),
    "trash": Target(0.25, 0.86, 0.75, 1.0, kind="trash"),
}
CARD = Target(0.28, 0.14, 0.72, 0.78)
TAP = 0.02  # telas
WINDOW, THROW = 0.12, 1.1  # s e telas por segundo


@dataclass(frozen=True, slots=True)
class Folder:
    """O que o álbum mostra. Caminhos completos; a ordem é a de folhear."""

    title: str = ""
    files: tuple[str, ...] = ()
    left: tuple[str, str] = ("", "")  # nome e caminho
    right: tuple[str, str] = ("", "")


class Album:
    kind = "album"
    idle = 120.0

    def __init__(
        self, folder: Folder, aspect: float, sound: Callable[[str], None] = lambda name: None
    ) -> None:
        self.asked: list[str] = []
        self.over = False
        self._folder, self._aspect, self._sound = folder, aspect, sound
        self._files = list(folder.files)
        self._at = 0
        self._done: list[tuple[str, str, int]] = []  # arquivo, destino e a posição que tinha
        self._cursor = self._from = (0.5, 0.5)
        self._held = False
        self._path: deque[tuple[float, float, float]] = deque()

    # --- o que se vê ---

    @property
    def view(self) -> StageView:
        folder, count = self._folder, len(self._files)
        title = "Nada mais aqui" if self._done else "Nenhum arquivo"
        shown = self._files[max(self._at - 1, 0) : self._at + 2]
        selected = min(self._at, 1) if count else -1
        if count:
            title = f"{folder.title} · {self._at + 1} de {count}"
        dx = dy = 0.0
        if self._held:
            dx, dy = (a - b for a, b in zip(self._cursor, self._from, strict=True))
        where = self._where(0.0, 0.0) if self._held else ""
        names = {"left": folder.left[0], "right": folder.right[0], "trash": "Lixeira"}
        return StageView(
            self.kind,
            title,
            options=tuple(Option(f"file:{path}", _name(path), "file", path=path) for path in shown),
            selected=selected,
            sticky=True,
            boxes=tuple(SIDES.values()),
            poses=((round(dx, 4), round(dy, 4), 0.0, 0.0),),
            reading="|".join((*names.values(), where, str(len(self._done)))),
        )

    # --- comandos ---

    def take(self, command: Command, t: float) -> None:
        match command:
            case MoveTo(x, y):
                self._cursor = (x, y)
                if self._held:
                    self._path.append((t, x, y))
                    while t - self._path[0][0] > WINDOW:
                        self._path.popleft()
            case ButtonDown(x, y, "left") if self._files:
                self._cursor = self._from = (x, y)
                self._held = CARD.x0 <= x <= CARD.x1 and CARD.y0 <= y <= CARD.y1
                self._path = deque([(t, x, y)])
                if not self._held and SIDES["left"].y0 < y < SIDES["left"].y1:
                    self.turn(1 if x > 0.5 else -1)
            case ButtonUp(button="left") if self._held:
                self._drop(t)
            case Shortcut(Action.NEXT_WINDOW) | Shortcut(Action.SEEK_FORWARD):
                self.turn(1)
            case Shortcut(Action.PREV_WINDOW) | Shortcut(Action.SEEK_BACK):
                self.turn(-1)
            case Flick(dx=dx, dy=dy) if abs(dx) > abs(dy):
                self.turn(1 if dx > 0 else -1)

    def let_go(self) -> None:
        self._held = False

    def step(self, t: float) -> None: ...

    def turn(self, way: int) -> None:
        at = min(max(self._at + way, 0), max(len(self._files) - 1, 0))
        self._sound("tick" if at != self._at else "cancel")
        self._at, self._held = at, False

    def open(self) -> None:
        if self._files:
            self._held = False
            self.asked.append(f"obj:open:{self._files[self._at]}")
            self.over = True  # o arquivo abre no lugar do álbum

    def undo(self) -> bool:
        """O último arquivo separado volta ao lugar em que estava."""
        if not self._done:
            return False
        path, _, at = self._done.pop()
        self._files.insert(at, path)
        self._at, self._held = at, False
        self._sound("hop")
        return True

    def leaving(self) -> tuple[tuple[str, str], ...]:
        """O que fazer ao sair: arquivo e pasta de destino; ``""`` é a Lixeira."""
        folders = {"left": self._folder.left[1], "right": self._folder.right[1], "trash": ""}
        done, self._done = self._done, []
        return tuple((path, folders[where]) for path, where, _ in done)

    # --- soltar ---

    def _where(self, vx: float, vy: float) -> str:
        """O destino pela posição do cartão ou pelo impulso."""
        x, y = self._cursor
        if math.hypot(vx, vy) >= THROW:
            if abs(vx) > abs(vy):
                return "right" if vx > 0 else "left"
            return "trash" if vy > 0 else "open"
        found = (n for n, b in SIDES.items() if b.x0 <= x <= b.x1 and b.y0 <= y <= b.y1)
        return next(found, "")

    def _drop(self, t: float) -> None:
        self._held = False
        (t0, x0, y0), (x1, y1) = self._path[0], self._cursor
        if math.hypot((x1 - self._from[0]) * self._aspect, y1 - self._from[1]) < TAP:
            self.open()
            return
        span = max(t - t0, 0.02)
        where = self._where((x1 - x0) * self._aspect / span, (y1 - y0) / span)
        if where == "open":
            self.open()
        elif where:
            self._sound("snap")
            self._done.append((self._files.pop(self._at), where, self._at))
            self._at = min(self._at, max(len(self._files) - 1, 0))


def _name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]
