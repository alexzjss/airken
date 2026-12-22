"""Dicas de gesto na hora em que servem. Cada uma some de vez depois que a pessoa já a usa.

Sem relógio próprio: o tempo vem de quem chama. O que já foi aprendido fica em ``hints.json``,
só nomes de dicas e contagens.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from pathlib import Path

from airken.types import (
    ButtonDown,
    Command,
    EngineState,
    Flick,
    GrabEnd,
    Mode,
    RingStart,
    ScrollStart,
    StageView,
)

log = logging.getLogger(__name__)

SHOW = 5.0  # s na tela
BETWEEN = 45.0  # s entre duas dicas
KNOWN = 3  # usos que bastam para não falar mais daquilo
TIRED = 4  # vezes mostrada sem efeito: não insiste
SETTLED = 4.0  # s apontando antes de sugerir algo

HINTS = {
    "scroll": "Dois dedos juntos rolam a página",
    "ring": "Segure polegar e médio: apps, janelas e ações",
    "flick": "Mova a mão um pouco para um lado: o foco pula de botão em botão",
    "right": "Toque o polegar no médio para o botão direito",
    "fine": "Polegar na lateral do indicador chama o cursor, para mirar",
    "zone": "Leve a janela até uma borda para encaixar",
    "cancel": "Feche a mão para cancelar",
}
POINTING = ("ring", "scroll", "flick", "fine", "right")  # nesta ordem de utilidade


class Hints:
    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self.enabled = True
        self._used: dict[str, int] = {}
        self._shown: dict[str, int] = {}
        self._dirty = False
        self._now = ""
        self._until = self._next = -math.inf
        self._since: float | None = None  # desde quando só se aponta
        self._mode = Mode.IDLE
        self._fine = False
        self._load()

    @property
    def text(self) -> str:
        return HINTS.get(self._now, "")

    def learnt(self, name: str) -> bool:
        return self._used.get(name, 0) >= KNOWN or self._shown.get(name, 0) >= TIRED

    def update(
        self, commands: Sequence[Command], state: EngineState, view: StageView, t: float
    ) -> str:
        """Texto a mostrar agora; vazio na maior parte do tempo."""
        for command in commands:
            self._watch(command)
        if state.fine and not self._fine:
            self._learn("fine")
        self._fine = state.fine
        if view.kind == "" and self._now == "cancel":
            self._end(t)
        if self._now and (t >= self._until or state.mode is Mode.IDLE or not self.enabled):
            self._end(t)
        pointing = state.mode is Mode.POINTING and not view.kind
        self._since = (self._since if self._since is not None else t) if pointing else None
        if self.enabled and not self._now and t >= self._next:
            wanted = self._wanted(state, view, t)
            if wanted:
                self._now, self._until = wanted, t + SHOW
                self._shown[wanted] = self._shown.get(wanted, 0) + 1
                self._dirty = True
        self._mode = state.mode
        return self.text

    def save(self) -> None:
        if self._path is None or not self._dirty:
            return
        try:
            self._path.write_text(json.dumps({"used": self._used, "shown": self._shown}), "utf-8")
            self._dirty = False
        except OSError:
            log.warning("Não foi possível guardar as dicas", exc_info=True)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            self._used = {k: int(v) for k, v in data["used"].items() if k in HINTS}
            self._shown = {k: int(v) for k, v in data["shown"].items() if k in HINTS}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            log.warning("Dicas salvas ilegíveis; começando do zero")

    def _end(self, t: float) -> None:
        self._now, self._next = "", t + BETWEEN

    def _watch(self, command: Command) -> None:
        name = ""
        match command:
            case RingStart():
                name = "ring"
            case ScrollStart():
                name = "scroll"
            case Flick():
                name = "flick"
            case ButtonDown(button="right"):
                name = "right"
            case GrabEnd(zone=zone) if zone:
                name = "zone"
        if name:
            self._learn(name)

    def _learn(self, name: str) -> None:
        if self._used.get(name, 0) < KNOWN:
            self._used[name] = self._used.get(name, 0) + 1
            self._dirty = True
        if name == self._now:
            self._until = -math.inf  # fez o que a dica dizia

    def _wanted(self, state: EngineState, view: StageView, t: float) -> str:
        if view.kind and view.sticky:
            return "" if self.learnt("cancel") else "cancel"
        if view.kind:
            return ""
        if state.mode is Mode.GRABBING and self._mode is Mode.GRABBING:
            return "" if self.learnt("zone") else "zone"
        if self._since is None or t - self._since < SETTLED:
            return ""
        return next((name for name in POINTING if not self.learnt(name)), "")
