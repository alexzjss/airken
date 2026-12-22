"""A central em tela cheia: janelas, música, volume, lembretes, bandeja e o estado do PC."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from airken.types import ButtonDown, ButtonUp, Command, MoveTo, Option, StageView, Target

REFRESH = 1.0  # s entre leituras das janelas e da bandeja
WINDOWS, ITEMS = 6, 4
# Onde fica cada parte, em frações da tela; a interface desenha nos mesmos lugares
AREAS = {
    "windows": Target(0.045, 0.10, 0.365, 0.80),
    "clock": Target(0.395, 0.10, 0.605, 0.30),
    "music": Target(0.395, 0.33, 0.605, 0.55),
    "levels": Target(0.395, 0.58, 0.605, 0.80),
    "reminders": Target(0.635, 0.10, 0.955, 0.33),
    "machine": Target(0.635, 0.36, 0.955, 0.55),
    "tray": Target(0.635, 0.58, 0.955, 0.80),
}
MEDIA = (
    Option("key:media_prev", "Anterior", "prev"),
    Option("key:play_pause", "Tocar ou pausar", "play"),
    Option("key:media_next", "Próxima", "next"),
)
LEVELS = (
    Option("level:volume", "Volume", "volume_up"),
    Option("level:brightness", "Brilho", "sun"),
)
DOCK = (
    Option("do:space", "Espaço", "space", menu="space"),
    Option("obj:view", "Ver em 3D", "cube"),
    Option("obj:album", "Folhear", "file"),
    Option("do:draw", "Desenhar", "pen", menu="draw"),
    Option("do:keys", "Teclado", "keyboard", menu="keys"),
    Option("do:layouts", "Arranjos", "layout", menu="layouts"),
    Option("close", "Fechar", "close"),
)


class Hub:
    kind = "hub"
    idle = 60.0

    def __init__(
        self,
        windows: Callable[[], Sequence[Option]],
        tray: Callable[[], Sequence[Option]],
        level: Callable[[str], float | None],
        set_level: Callable[[str, float], None],
        sound: Callable[[str], None] = lambda name: None,
    ) -> None:
        self.asked: list[str] = []
        self.over = False
        self.menu = ""  # pediu para abrir outro menu no lugar deste
        self._windows, self._tray = windows, tray
        self._level, self._set_level, self._sound = level, set_level, sound
        self._cursor = (0.5, 0.5)
        self._sliding: int | None = None
        self._read_t = 0.0
        self._options: tuple[Option, ...] = ()
        self._boxes: tuple[Target, ...] = ()
        self._read()

    def _read(self) -> None:
        windows = tuple(self._windows())[:WINDOWS]
        items = tuple(self._tray())[:ITEMS]
        self._options = (*windows, *items, *MEDIA, *LEVELS, *DOCK)
        self._boxes = (
            *_cells(AREAS["windows"], len(windows), 2, 3, top=0.05),
            *_cells(AREAS["tray"], len(items), 1, ITEMS, top=0.045),
            *_cells(AREAS["music"], 3, 3, 1, top=0.13),
            *_cells(AREAS["levels"], 2, 1, 2, top=0.02),
            *_cells(Target(0.045, 0.84, 0.955, 0.94), len(DOCK), len(DOCK), 1),
        )

    @property
    def view(self) -> StageView:
        levels = tuple(self._level(name) for name in ("volume", "brightness"))
        return StageView(
            self.kind,
            options=self._options,
            selected=self._under(*self._cursor) if self._sliding is None else self._sliding,
            sticky=True,
            boxes=self._boxes,
            poses=tuple((-1.0 if v is None else round(v, 2), 0.0, 0.0, 0.0) for v in levels),
        )

    def _under(self, x: float, y: float) -> int:
        boxes = enumerate(self._boxes)
        return next((n for n, b in boxes if b.x0 <= x <= b.x1 and b.y0 <= y <= b.y1), -1)

    def take(self, command: Command, t: float) -> None:
        match command:
            case MoveTo(x, y):
                self._cursor = (x, y)
                self._slide()
            case ButtonDown(x, y, "left"):
                self._cursor = (x, y)
                if (found := self._under(x, y)) >= 0:
                    self._press(found)
            case ButtonUp():
                self._sliding = None

    def let_go(self) -> None:
        self._sliding = None

    def step(self, t: float) -> None:
        if t - self._read_t >= REFRESH and self._sliding is None:
            self._read_t = t
            self._read()

    def _press(self, index: int) -> None:
        option = self._options[index]
        kind = option.id.partition(":")[0]
        self._sound("tick" if kind == "level" else "choose")
        if kind == "level":
            self._sliding = index
            self._slide()
        elif option.menu:
            self.menu = option.menu
        elif option.id == "close":
            self.over = True
        else:
            self.asked.append(option.id)
            self.over = kind != "key"  # a música muda sem fechar a central

    def _slide(self) -> None:
        if self._sliding is None:
            return
        box, name = self._boxes[self._sliding], self._options[self._sliding].id.partition(":")[2]
        if self._level(name) is not None:
            left, width = track(box)
            self._set_level(name, min(max((self._cursor[0] - left) / width, 0.0), 1.0))


def track(box: Target) -> tuple[float, float]:
    """Começo e comprimento da barra de volume ou brilho dentro do espaço dela."""
    return box.x0 + 0.035, box.x1 - box.x0 - 0.08


def _cells(
    area: Target, count: int, columns: int, rows: int, top: float = 0.0, gap: float = 0.008
) -> tuple[Target, ...]:
    y0 = area.y0 + top
    width, height = (area.x1 - area.x0) / columns, (area.y1 - y0) / rows
    return tuple(
        Target(
            area.x0 + (n % columns) * width + gap,
            y0 + (n // columns) * height + gap,
            area.x0 + (n % columns + 1) * width - gap,
            y0 + (n // columns + 1) * height - gap,
            "hub",
        )
        for n in range(count)
    )
