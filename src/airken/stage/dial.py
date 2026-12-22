"""Botão giratório: com o anel aberto, girar a mão muda um valor; levá-la ao lado troca de botão."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from airken.types import Action, Command, Option, Shortcut, Zoom

OPENS = 20.0  # graus; com a mão parada, 99% das leituras reais ficam abaixo de 13
OPENS_WITHIN = 0.03  # m; quem já foi para um lado está escolhendo no anel
SIDEWAYS = 0.04  # m por botão
PER_DEGREE = 0.007  # do curso inteiro por grau: meia volta confortável cobre quase tudo
ZOOM_DEGREES, SEEK_DEGREES = 14.0, 12.0  # por passo
SEEK_EVERY = 0.10  # s; os players perdem setas mais rápidas
DETENT = 0.10
STEP_SHOWN = 0.04  # do mostrador por passo

KNOBS = (
    Option("volume", "Volume", "volume_up"),
    Option("brightness", "Brilho", "sun"),
    Option("zoom", "Zoom", "zoom"),
    Option("seek", "Tempo", "next"),
)
LEVELS = ("volume", "brightness")


@dataclass(slots=True)
class Dial:
    """``turn`` recebe o giro acumulado e devolve comandos; volume e brilho vão a ``set_level``."""

    get_level: Callable[[str], float | None]
    set_level: Callable[[str, float], None]
    knob: int = 0
    _angle: float = 0.0
    _x: float = 0.0
    _start: float = 0.0  # ângulo e nível de quando este botão foi escolhido
    _level: float | None = None
    value: float | None = None  # 0..1
    steps: int = 0
    _sent: int = 0
    _step_t: float = -1.0

    @property
    def name(self) -> str:
        return KNOBS[self.knob].id

    def open(self, angle: float, x: float) -> None:
        # O giro que abriu o botão não conta: o valor parte de onde estava
        self._x = x
        self._begin(angle)

    def _begin(self, angle: float) -> None:
        self._start = self._angle = angle
        self._level = self.value = None
        self.steps = self._sent = 0

    def move(self, x: float) -> bool:
        """Verdadeiro se trocou de botão."""
        away = x - self._x
        if abs(away) < SIDEWAYS:
            return False
        self._x = x
        self.knob = (self.knob + (1 if away > 0 else -1)) % len(KNOBS)
        self._begin(self._angle)
        return True

    def turn(self, angle: float, t: float) -> tuple[list[Command], bool]:
        """Comandos e se passou por uma marca, que faz um tique."""
        self._angle = angle
        turned = angle - self._start
        if self.name in LEVELS:
            if self._level is None:
                self._level = self.get_level(self.name)
                self._start = angle
                self.value = self._level
                return [], False
            raw = self._level + turned * PER_DEGREE
            value = min(max(raw, 0.0), 1.0)
            if raw != value:  # no fim do curso, voltar responde na hora
                self._level, self._start = value, angle
            before, self.value = self.value or 0.0, value
            if round(value * 100) != round(before * 100):
                self.set_level(self.name, value)
            return [], int(value / DETENT + 1e-6) != int(before / DETENT + 1e-6)
        self.steps = round(turned / (ZOOM_DEGREES if self.name == "zoom" else SEEK_DEGREES))
        missing = self.steps - self._sent
        if not missing:
            return [], False
        if self.name == "zoom":
            self._sent = self.steps
            return [Zoom(float(missing))], True
        if t - self._step_t < SEEK_EVERY:
            return [], False
        self._step_t = t
        self._sent += 1 if missing > 0 else -1
        return [Shortcut(Action.SEEK_FORWARD if missing > 0 else Action.SEEK_BACK)], True

    @property
    def place(self) -> float:
        """Onde o ponto fica no mostrador, de 0 a 1; contagens partem do meio."""
        if self.name in LEVELS:
            return self.value or 0.0
        return min(max(0.5 + self.steps * STEP_SHOWN, 0.0), 1.0)

    @property
    def reading(self) -> str:
        if self.name in LEVELS:
            return "–" if self.value is None else f"{self.value * 100:.0f}%"
        return f"{self.steps:+d}" if self.steps else "0"
