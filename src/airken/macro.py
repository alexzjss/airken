"""Macros: rodar uma sequência de ações e montar uma a partir do que a pessoa faz.

Cada passo é o id de uma ação dos menus, ``text:`` com o que digitar ou ``wait:`` em segundos. O
texto fica escrito no arquivo da pessoa, sem cifra: por isso nada digitado em campo de senha entra.
"""

from __future__ import annotations

import logging
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

from airken.mine import MOST_STEPS, Macro

log = logging.getLogger(__name__)

GAP = 0.12  # s entre passos: o programa precisa receber um antes do outro
OPENING = 6.0  # s esperando o programa aberto vir à frente
SETTLED = 0.5  # s para ele aceitar teclas depois disso
LONGEST = 60.0  # s de uma espera
PAUSE, LONG_PAUSE = 1.0, 10.0  # s; ao gravar, só pausas maiores que a primeira viram espera


class Runner:
    """Uma macro por vez, em thread própria. Pedir de novo enquanto roda interrompe."""

    def __init__(
        self,
        act: Callable[[str], None],
        front: Callable[[], str],
        say: Callable[[str], None] = lambda text: None,
    ) -> None:
        self._act, self._front, self._say = act, front, say
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def run(self, macro: Macro) -> bool:
        """Falso se isto interrompeu a que rodava, em vez de começar."""
        with self._lock:
            if self.running:
                self._stop.set()
                self._say("Macro interrompida")
                return False
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._go, args=(macro, self._stop), name="airken-macro", daemon=True
            )
            self._thread.start()
            return True

    def stop(self) -> None:
        self._stop.set()

    def _go(self, macro: Macro, stop: threading.Event) -> None:
        self._say(macro.name)
        try:
            for step in macro.steps[:MOST_STEPS]:
                if stop.is_set():
                    return
                kind, _, value = step.partition(":")
                if kind == "wait":
                    stop.wait(seconds(value))
                    continue
                if kind == "macro":
                    continue  # uma macro que chama outra poderia não terminar nunca
                before = self._front() if kind == "app" else ""
                self._act(step)
                if kind == "app":
                    self._wait_for(before, stop)
                stop.wait(GAP)
        except Exception:
            log.exception("Falha numa macro")
            self._say("A macro parou no meio")

    def _wait_for(self, before: str, stop: threading.Event) -> None:
        waited = 0.0
        while self._front() == before and waited < OPENING:
            if stop.wait(0.1):
                return
            waited += 0.1
        stop.wait(SETTLED)


def seconds(value: str) -> float:
    try:
        return min(max(float(value), 0.0), LONGEST)
    except ValueError:
        return 0.0


@dataclass(frozen=True, slots=True)
class Press:
    """Uma tecla apertada: o nome dela em ``shell.KEYS`` e o que ela escreveria."""

    name: str
    held: frozenset[str] = frozenset()  # ctrl, alt, shift, win
    text: str = ""
    dead: bool = False  # um acento à espera da letra
    t: float = 0.0


class Recording:
    """Transforma teclas e trocas de programa em passos."""

    def __init__(self) -> None:
        self.steps: list[str] = []
        self._text = ""
        self._accent = ""
        self._last: float | None = None

    def press(self, press: Press) -> None:
        typing = press.held & {"ctrl", "alt"} in (frozenset(), {"ctrl", "alt"})  # AltGr = os dois
        typing = typing and "win" not in press.held and press.text.isprintable()
        self._pause(press.t)
        if press.dead:
            self._accent += press.text
        elif press.text and typing:
            self._text += _accented(self._accent, press.text)
            self._accent = ""
        elif press.name == "back" and self._text and not press.held:
            self._text = self._text[:-1]
        elif press.name:
            self._flush()
            held = [key for key in ("ctrl", "alt", "shift", "win") if key in press.held]
            self._add("key:" + "+".join([*held, press.name]))

    def opened(self, path: str) -> None:
        self._flush()
        if self.steps[-1:] == ["key:alt+tab"] or self.steps[-1:] == ["key:win"]:
            self.steps.pop()  # foi assim que a pessoa chegou ao programa; abrir já basta
        self._add(f"app:{path}")
        self._last = None  # rodar a macro já espera o programa abrir

    def finish(self) -> tuple[str, ...]:
        self._flush()
        return tuple(self.steps)

    def _pause(self, t: float) -> None:
        if self._last is not None and t - self._last > PAUSE:
            self._flush()
            wait = min(round((t - self._last) * 2) / 2, LONG_PAUSE)
            self._add(f"wait:{wait:g}")
        self._last = t

    def _flush(self) -> None:
        self._accent = ""
        if self._text:
            self._add(f"text:{self._text}")
            self._text = ""

    def _add(self, step: str) -> None:
        if len(self.steps) < MOST_STEPS:
            self.steps.append(step)


ACCENTS = {"´": "\u0301", "`": "\u0300", "~": "\u0303", "^": "\u0302", "¨": "\u0308",
           "'": "\u0301", '"': "\u0308"}  # fmt: skip


def _accented(accent: str, letter: str) -> str:
    if not accent:
        return letter
    joined = unicodedata.normalize("NFC", letter + ACCENTS.get(accent, ""))
    if letter == " ":
        return accent
    return joined if len(joined) == 1 and joined != letter else accent + letter
