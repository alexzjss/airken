"""A mesa em volta: três lugares ao redor da tela guardam janelas, textos e arquivos.

Virar o rosto mostra o que há naquele lado; empurrar deixa ali o que está em uso, puxar traz.
Em disco ficam só o lado e o programa: nunca títulos, textos ou caminhos de arquivos.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from airken.types import Option

log = logging.getLogger(__name__)

NAMES = {"left": "À esquerda", "right": "À direita", "up": "No alto"}
YAW, YAW_MOST, PITCH = 17.0, 55.0, 15.0  # graus; mais que isso a pessoa saiu da tela
FRONT, TURNED, LASTS = 9.0, 1.2, 4.0  # graus de frente; s para virar; s de cartão
KEEP = 4.0  # graus de folga para o lado não piscar no limite


@dataclass(frozen=True, slots=True)
class Pin:
    label: str
    window: int = 0
    path: str = ""  # o programa, para abri-lo de novo
    item: int = 0  # número na bandeja


def side_of(turn: tuple[float, float] | None, now: str = "") -> str:
    """O lado para onde o rosto aponta."""
    if turn is None:
        return ""
    yaw, pitch = turn
    slack = KEEP if now else 0.0
    if YAW - slack < abs(yaw) < YAW_MOST:
        return "right" if yaw > 0 else "left"
    return "up" if pitch > PITCH - slack and abs(yaw) < YAW else ""


class Glance:
    """Só conta quem estava de frente e virou: muita gente usa o PC com o rosto meio de lado."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._front = self._since = float("-inf")
        self.side = ""

    def update(self, t: float, turn: tuple[float, float] | None) -> str:
        if turn is not None and max(map(abs, turn)) < FRONT:
            self._front = t
        side = side_of(turn, self.side)
        if side and side != self.side:
            if t - self._front > TURNED:
                side = ""
            else:
                self._since = t
        elif side and t - self._since > LASTS:
            side = ""
        self.side = side
        return side


class Around:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._pins: dict[str, Pin] = {}
        self._load()

    def get(self, side: str) -> Pin | None:
        return self._pins.get(side)

    def card(self, side: str) -> Option:
        pin = self._pins.get(side)
        if pin is None:
            return Option("", "Vazio", "plus")
        glyph = "tray" if pin.item else "windows"
        return Option("", pin.label, glyph, path=pin.path, window=pin.window)

    def leave(self, side: str, pin: Pin) -> None:
        with self._lock:
            # A mesma janela não fica em dois lugares
            self._pins = {
                s: p for s, p in self._pins.items() if not (pin.window and p.window == pin.window)
            }
            self._pins[side] = pin
        self._save()

    def clear(self) -> None:
        with self._lock:
            self._pins = {}
        self._save()

    def _save(self) -> None:
        if self._path is None:
            return
        kept = {side: pin.path for side, pin in self._pins.items() if pin.path}
        try:
            self._path.write_text(json.dumps(kept), "utf-8")
        except OSError:
            log.warning("Não foi possível guardar a mesa", exc_info=True)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            self._pins = {
                side: Pin(Path(str(path).replace("\\", "/")).stem.capitalize(), path=str(path))
                for side, path in data.items()
                if side in NAMES
            }
        except (OSError, ValueError, AttributeError):
            log.warning("Mesa ilegível; começando vazia")
