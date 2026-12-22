"""Prática guiada: um gesto por vez, e só avança quando ele sai.

Recebe os mesmos comandos que iriam para o Windows, mas nada chega lá: a pessoa treina numa
tela própria. O que está desligado no perfil dela não é ensinado.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass

from airken.config import Config
from airken.types import (
    ButtonDown,
    Command,
    EngineState,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    Mode,
    RingEnd,
    RingStart,
    Scroll,
)

REACH = 0.075  # alturas de tela: raio dos alvos, folgado de propósito
STUCK = 14.0  # s sem conseguir até mudar a explicação
CHEER = 1.1  # s comemorando antes do próximo
DOTS = ((0.24, 0.36), (0.74, 0.30), (0.52, 0.74))
SCROLLED = 5.0  # cliques de roda para cada lado
DRAGGED = 0.14


@dataclass(frozen=True, slots=True)
class Lesson:
    gesture: str  # id em ``catalog``
    text: str
    again: str  # se a pessoa empacar
    steps: int = 1
    dots: bool = False


LESSONS = (
    Lesson("arm", "Abra a mão, com a palma para o celular", "Afaste os dedos e segure meio segundo"),
    Lesson("move", "Relaxe a mão e leve o cursor até os pontos",
           "Mova só um pouco: a mão empurra o cursor. Acabou o espaço? Volte devagar", 3, True),
    Lesson("click", "Clique em cada ponto juntando polegar e indicador",
           "Pare em cima do ponto antes de pinçar", 3, True),
    Lesson("right", "Abra os dedos, toque o polegar no médio e solte logo", "Os outros dedos ficam esticados o tempo todo"),
    Lesson("scroll", "Dois dedos juntos: suba e desça a mão",
           "Encoste o indicador no médio e dobre os outros dois", 2),
    Lesson("flick", "Dê um peteleco: um movimento curto e bem rápido", "Dois centímetros, de uma vez"),
    Lesson("ring", "Dedos abertos: segure polegar no médio, suba a mão e abra",
           "Segure até o anel aparecer; só então mova e solte"),
    Lesson("grab", "Feche a mão de uma vez, mova e abra", "Feche todos os dedos juntos, rápido"),
    Lesson("three", "Estique três dedos, com o mínimo dobrado", "O polegar segura o mínimo"),
    Lesson("horns", "Estique o indicador e o mínimo", "Dobre bem os dois do meio"),
    Lesson("pinky", "Estique só o mínimo", "Feche os outros três por completo"),
    Lesson("rest", "Agora baixe a mão: o controle desliga sozinho", "Tire a mão da imagem"),
)  # fmt: skip
NEEDS = {
    "flick": "gestures.flick", "ring": "stage.ring",
    "three": "stage.three", "horns": "stage.horns", "pinky": "stage.pinky",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class LessonView:
    index: int = 0
    total: int = 0
    gesture: str = ""
    text: str = ""
    note: str = ""  # correção na hora
    done: int = 0  # passos já feitos desta lição
    steps: int = 1
    cheer: bool = False
    finished: bool = False
    cursor: tuple[float, float] | None = None
    pinch: float = 0.0
    dots: tuple[tuple[float, float], ...] = ()
    ring: bool = False


@dataclass(slots=True)
class _Progress:
    done: int = 0
    up: float = 0.0
    down: float = 0.0
    from_: tuple[float, float] | None = None
    moved: float = 0.0
    note: str = ""


class Tutorial:
    """``feed`` vem da thread do pipeline; o resto, da interface."""

    def __init__(self, config: Config, aspect: float = 16 / 9) -> None:
        self.aspect = aspect
        self.lessons = tuple(
            lesson for lesson in LESSONS if self._wanted(config, NEEDS.get(lesson.gesture, ""))
        )
        self._lock = threading.Lock()
        self._index = 0
        self._now = _Progress()
        self._since: float | None = None
        self._cheer: float | None = None
        self._state = EngineState()
        self._ring = False
        self._quiet = False
        self.passed: set[str] = set()

    @staticmethod
    def _wanted(config: Config, path: str) -> bool:
        if not path:
            return True
        section, name = path.split(".")
        return bool(getattr(getattr(config, section), name))

    @property
    def view(self) -> LessonView:
        with self._lock:
            total = len(self.lessons)
            if self._index >= total:
                return LessonView(total, total, finished=True)
            lesson = self.lessons[self._index]
            text = lesson.again if self._quiet else lesson.text
            return LessonView(
                index=self._index,
                total=total,
                gesture=lesson.gesture,
                text=text,
                note=self._now.note,
                done=self._now.done,
                steps=lesson.steps,
                cheer=self._cheer is not None,
                cursor=self._state.cursor,
                pinch=self._state.pinch,
                dots=DOTS[self._now.done : self._now.done + 1] if lesson.dots else (),
                ring=self._ring,
            )

    def skip(self) -> None:
        with self._lock:
            self._next()

    def back(self) -> None:
        with self._lock:
            self._index = max(self._index - 1, 0) - 1
            self._next()

    def _next(self) -> None:
        self._index += 1
        self._now, self._since, self._cheer, self._quiet = _Progress(), None, None, False
        self._ring = False

    def pose(self, name: str) -> None:
        """Uma das poses livres foi reconhecida."""
        with self._lock:
            if self._index >= len(self.lessons) or self._cheer is not None:
                return
            wanted = self.lessons[self._index].gesture
            if name == wanted:
                self._now.done += 1
            elif wanted in ("three", "horns", "pinky"):
                self._now.note = "Quase: essa é outra pose"

    def feed(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        with self._lock:
            self._state = state
            if self._index >= len(self.lessons):
                return
            if self._cheer is not None:
                if t - self._cheer >= CHEER:
                    self._next()
                return
            if self._since is None:
                self._since = t
            self._quiet = t - self._since > STUCK
            lesson, before = self.lessons[self._index], self._now.done
            getattr(self, f"_do_{lesson.gesture}", lambda *_: None)(commands, state)
            for command in commands:
                self._ring = isinstance(command, RingStart) or (
                    self._ring and state.mode is Mode.CHOOSING
                )
            if self._now.done != before:
                self._now.note = ""
                self._since = t
            if self._now.done >= lesson.steps:
                self._cheer = t
                self._ring = False
                self.passed.add(lesson.gesture)

    # --- o que cada lição espera ---

    def _near(self, x: float, y: float) -> bool:
        dot = DOTS[min(self._now.done, len(DOTS) - 1)]
        return math.hypot((x - dot[0]) * self.aspect, y - dot[1]) <= REACH

    def _do_arm(self, commands, state) -> None:
        self._now.done = int(state.mode not in (Mode.IDLE, Mode.ARMING))

    def _do_move(self, commands, state) -> None:
        if state.cursor and state.mode is Mode.POINTING and self._near(*state.cursor):
            self._now.done += 1

    def _do_click(self, commands, state) -> None:
        for command in commands:
            match command:
                case ButtonDown(x, y, "left"):
                    if self._near(x, y):
                        self._now.done += 1
                    else:
                        self._now.note = "O clique saiu fora do ponto: chegue mais perto"
                    return
                case ButtonDown():
                    self._now.note = "Esse foi o botão direito: use o indicador"

    def _do_right(self, commands, state) -> None:
        for command in commands:
            match command:
                case ButtonDown(button="right"):
                    self._now.done += 1
                case ButtonDown():
                    self._now.note = "Esse foi o clique comum: use o dedo médio"
                case RingStart():
                    self._now.note = "Solte mais rápido: segurando, abre o anel"

    def _do_scroll(self, commands, state) -> None:
        now = self._now
        for command in commands:
            if isinstance(command, Scroll):
                now.up += max(command.dy, 0.0)
                now.down += max(-command.dy, 0.0)
        now.done = int(now.up >= SCROLLED) + int(now.down >= SCROLLED)
        if now.done == 1:
            now.note = "Agora para o outro lado"

    def _do_flick(self, commands, state) -> None:
        self._now.done += any(isinstance(command, Flick) for command in commands)

    def _ring_end(self, command: RingEnd) -> None:
        if command.dy < -0.012 and abs(command.dy) > abs(command.dx):
            self._now.done += 1
        else:
            self._now.note = "O anel abriu. Agora solte só depois de subir a mão"

    def _do_ring(self, commands, state) -> None:
        for command in commands:
            match command:
                case RingEnd():
                    self._ring_end(command)
                case ButtonDown(button="right"):
                    self._now.note = "Segure um pouco mais até o anel aparecer"

    def _do_grab(self, commands, state) -> None:
        now = self._now
        for command in commands:
            match command:
                case GrabStart(x, y):
                    now.from_, now.moved = (x, y), 0.0
                case GrabMove(x, y) if now.from_:
                    away = math.hypot((x - now.from_[0]) * self.aspect, y - now.from_[1])
                    now.moved = max(now.moved, away)
                case GrabEnd() if now.from_:
                    now.from_ = None
                    if now.moved >= DRAGGED:
                        now.done += 1
                    else:
                        now.note = "Agarrou! Agora mova antes de abrir a mão"

    def _do_rest(self, commands, state) -> None:
        self._now.done = int(state.mode is Mode.IDLE)
