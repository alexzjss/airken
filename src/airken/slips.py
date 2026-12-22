"""Diário de falhas: nota os momentos em que a pessoa precisou repetir ou desfazer um gesto.

Guarda só quantidades por dia, junto das contagens de uso; nenhuma imagem, lugar ou programa.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from airken.types import (
    Action,
    ButtonDown,
    Command,
    Flick,
    GrabEnd,
    GrabStart,
    RingEnd,
    ScrollStart,
    Shortcut,
)

AGAIN = 1.6  # s até repetir
APART = (0.012, 0.10)  # alturas de tela entre o clique errado e o certo
BRIEF, MOVED = 0.6, 0.01  # s, telas: janela agarrada e solta no lugar
RING_EMPTY = 0.012  # m
OFTEN = 5  # vezes na semana para valer a pena contar


@dataclass(frozen=True, slots=True)
class Slip:
    title: str  # "{n}" vira a quantidade
    fix: str  # o que o botão faz


SLIPS = {
    "slip-click": Slip("{n} cliques precisaram ser refeitos ao lado", "Cursor mais firme"),
    "slip-flick": Slip("{n} saltos do foco foram desfeitos em seguida", "Saltos mais exigentes"),
    "slip-ring": Slip("O anel abriu à toa {n} vezes", "Anel demora mais a abrir"),
    "slip-grab": Slip("{n} janelas agarradas e soltas no lugar", ""),
    "slip-undo": Slip("{n} ações desfeitas balançando a mão", ""),
}
UNDOES = {Action.UNDO_WINDOW, Action.REOPEN_TAB}


class Slips:
    def __init__(self) -> None:
        self._click = (-math.inf, 0.0, 0.0)
        self._flick = (-math.inf, 0.0, 0.0)
        self._grab = (-math.inf, 0.0, 0.0)

    def watch(self, commands: Sequence[Command], t: float, aspect: float) -> list[str]:
        """Nomes de ``SLIPS`` que acabaram de acontecer."""
        found = []
        for command in commands:
            match command:
                case ButtonDown(x, y, "left"):
                    since, *where = self._click
                    here = (x * aspect, y)
                    if t - since < AGAIN and APART[0] < math.dist(where, here) < APART[1]:
                        found.append("slip-click")
                        self._click = (-math.inf, 0.0, 0.0)
                    else:
                        self._click = (t, *here)
                case Flick(dx=dx, dy=dy):
                    since, bx, by = self._flick
                    size = math.hypot(dx, dy) * math.hypot(bx, by)
                    if t - since < AGAIN / 2 and size and (dx * bx + dy * by) / size < -0.8:
                        found.append("slip-flick")
                        self._flick = (-math.inf, 0.0, 0.0)
                    else:
                        self._flick = (t, dx, dy)
                case RingEnd(dx, dy) if math.hypot(dx, dy) < RING_EMPTY:
                    found.append("slip-ring")
                case GrabStart(x, y):
                    self._grab = (t, x, y)
                case GrabEnd(x, y, throw=None):
                    since, *where = self._grab
                    if t - since < BRIEF and math.dist(where, (x, y)) < MOVED:
                        found.append("slip-grab")
                case Shortcut(action) if action in UNDOES:
                    found.append("slip-undo")
                case ScrollStart():
                    self._click = (-math.inf, 0.0, 0.0)
        return found
