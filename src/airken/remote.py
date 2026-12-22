"""O celular como controle: o que chega da página vira mouse e teclado.

Cada mensagem é conferida aqui, e só existe o que está nesta lista: mover, clicar, rolar,
digitar e as teclas de ``ALLOWED``. Nada do que se digita é guardado nem vai para o log.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Callable, Sequence

from airken.desktop import api as w
from airken.desktop.api import KeyEvent, MouseEvent
from airken.desktop.shell import chord, typed

MOST_TEXT = 500  # letras por mensagem; colar um texto maior é papel do botão "Texto"
MOST_STEP = 2000  # px por mensagem
ALLOWED = frozenset(
    "enter back delete esc tab space up down left right home end pageup pagedown win "
    "play_pause media_next media_prev volume_up volume_down mute "
    "alt+tab win+tab win+d alt+left alt+right ctrl+c ctrl+v ctrl+x ctrl+z ctrl+a f5 "
    "f11".split()
)
BUTTONS = {
    "left": (w.MOUSE_LEFTDOWN, w.MOUSE_LEFTUP),
    "right": (w.MOUSE_RIGHTDOWN, w.MOUSE_RIGHTUP),
}


class Remote:
    """``send`` entrega os eventos ao Windows. Chamado da thread da captura."""

    def __init__(self, send: Callable[[Sequence[MouseEvent | KeyEvent]], object]) -> None:
        self._send = send
        self._lock = threading.Lock()
        self._held = False  # botão esquerdo preso por um arraste
        self._rest = [0.0, 0.0, 0.0, 0.0]  # frações que ainda não somam um passo inteiro
        self.enabled = False

    def handle(self, message: object) -> bool:
        """Falso se a mensagem não é uma das conhecidas ou o controle está desligado."""
        if not isinstance(message, dict) or len(message) != 1:
            return False
        kind, value = next(iter(message.items()))
        with self._lock:
            events = self._events(kind, value) if self.enabled else None
            if events is None:
                return False
            if events:
                self._send(events)
            return True

    def release(self) -> None:
        """Conexão caiu ou F8: nada pode ficar apertado."""
        with self._lock:
            self._rest = [0.0, 0.0, 0.0, 0.0]
            if self._held:
                self._held = False
                self._send([MouseEvent(w.MOUSE_LEFTUP)])

    def _events(self, kind: object, value: object) -> list | None:
        if kind in ("move", "scroll"):
            if (pair := _pair(value)) is None:
                return None
            if kind == "move":
                x, y = self._whole(0, pair)
                return [MouseEvent(w.MOUSE_MOVE, x, y)] if x or y else []
            x, y = self._whole(2, pair)
            events = [MouseEvent(w.MOUSE_WHEEL, data=y)] if y else []
            return events + ([MouseEvent(w.MOUSE_HWHEEL, data=x)] if x else [])
        if kind == "click" and value in BUTTONS:
            self._held = self._held and value != "left"
            return [MouseEvent(flag) for flag in BUTTONS[value]]
        if kind == "hold" and isinstance(value, bool):
            if value == self._held:
                return []
            self._held = value
            return [MouseEvent(BUTTONS["left"][not value])]
        if kind == "text" and isinstance(value, str) and len(value) <= MOST_TEXT:
            return typed("".join(c for c in value if c == "\n" or c.isprintable()))
        if kind == "key" and isinstance(value, str) and value in ALLOWED:
            return chord(value)
        return None

    def _whole(self, at: int, pair: tuple[float, float]) -> list[int]:
        found = []
        for i, value in enumerate(pair):
            total = self._rest[at + i] + value
            whole = math.trunc(total)
            self._rest[at + i] = total - whole
            found.append(whole)
        return found


def _pair(value: object) -> tuple[float, float] | None:
    if not isinstance(value, list) or len(value) != 2:
        return None
    if not all(type(v) in (int, float) and math.isfinite(v) for v in value):
        return None
    x, y = (min(max(float(v), -MOST_STEP), MOST_STEP) for v in value)
    return x, y


def create_remote() -> Remote:
    import sys

    if sys.platform != "win32":
        return Remote(lambda events: None)
    from airken.desktop.win32 import CtypesApi

    return Remote(CtypesApi().send_input)
