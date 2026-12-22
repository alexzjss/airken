"""Desfazer balançando a mão: três vaivéns rápidos logo depois do que se quer desfazer.

Só vale por alguns segundos e só para o que tem volta certa: trocar de janela ou de aba,
fechar uma aba, mostrar a área de trabalho e mover ou encaixar uma janela.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence

from airken.gestures.features import extract
from airken.types import Action, Command, GrabEnd, HandFrame, ReleaseAll, Shortcut, Split

SECONDS = 8.0  # depois disso, balançar a mão não desfaz mais
TOLD = 2.5  # s com o aviso na tela
SWINGS, WITHIN, SWING = 4, 1.1, 0.035  # trocas de sentido; s; m de cada vaivém
LEVEL = 0.6  # um vaivém é para os lados: o quanto sobe não passa desta parte
LOST = 0.2  # s

BACK = {
    Action.NEXT_WINDOW: Action.PREV_WINDOW,
    Action.PREV_WINDOW: Action.NEXT_WINDOW,
    Action.NEXT_TAB: Action.PREV_TAB,
    Action.PREV_TAB: Action.NEXT_TAB,
    Action.CLOSE_TAB: Action.REOPEN_TAB,
    Action.SHOW_DESKTOP: Action.SHOW_DESKTOP,
}


class Shake:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._turns: deque[float] = deque(maxlen=SWINGS)
        self._way = 0
        self._edge: tuple[float, float] | None = None  # extremo do vaivém em curso, em m
        self._t = -math.inf

    def update(self, frame: HandFrame) -> bool:
        f = extract(frame.hands[0], frame.aspect) if len(frame.hands) == 1 else None
        if f is None or f.anchor[1] > 0.85:  # largada no colo não desfaz nada
            if frame.t - self._t > LOST:
                self.reset()
            return False
        self._t = frame.t
        x, y = f.anchor[0] * frame.aspect / f.scale, f.anchor[1] / f.scale
        if self._edge is None:
            self._edge = (x, y)
            return False
        dx, dy = x - self._edge[0], y - self._edge[1]
        if self._way and dx * self._way >= 0:
            self._edge = (x, y)  # segue no mesmo sentido: o extremo vai junto
            return False
        if abs(dx) < SWING:
            return False
        if abs(dy) > LEVEL * abs(dx):
            self.reset()
            return False
        self._way, self._edge = (1 if dx > 0 else -1), (x, y)
        self._turns.append(frame.t)
        if len(self._turns) < SWINGS or frame.t - self._turns[0] > WITHIN:
            return False
        self._turns.clear()
        return True


class Undo:
    def __init__(self) -> None:
        self._shake = Shake()
        self.shook = False  # balançou agora, haja ou não o que desfazer
        self.forget()

    def forget(self) -> None:
        self._back: Action | None = None
        self._t = -math.inf
        self._ready = False

    def note(self, commands: Sequence[Command], t: float) -> None:
        for command in commands:
            match command:
                case Shortcut(action) if action in BACK:
                    self._back, self._t = BACK[action], t
                case GrabEnd() | Split(done=True):
                    self._back, self._t = Action.UNDO_WINDOW, t
                case ReleaseAll():
                    pass
                case Shortcut():
                    self._back = None

    def see(self, frame: HandFrame) -> None:
        if not self._shake.update(frame):
            return
        self.shook = True
        if self._back is not None:
            self._ready = frame.t - self._t < SECONDS

    def take(self) -> tuple[Command, ...]:
        """O comando que desfaz, uma vez só."""
        if not self._ready or self._back is None:
            self._ready = False
            return ()
        action = self._back
        self.forget()
        return (Shortcut(action),)

    def label(self, t: float) -> str:
        if self._back in (None, Action.NEXT_WINDOW, Action.PREV_WINDOW):
            return ""  # trocar de janela acontece a toda hora: o aviso cansaria
        return "Balance a mão para desfazer" if t - self._t < TOLD else ""
