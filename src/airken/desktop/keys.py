"""Ouve o teclado enquanto a pessoa grava uma macro, e só enquanto isso.

O gancho do Windows é instalado ao começar e removido ao parar. As teclas vão para a memória de
``airken.macro.Recording``; nada é escrito em registro nem sai do PC.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable

from airken.desktop.shell import KEYS
from airken.macro import Press

log = logging.getLogger(__name__)

NAMES = {code: name for name, code in KEYS.items()}
# Esquerda e direita chegam separadas
MODIFIERS = {
    0x10: "shift", 0xA0: "shift", 0xA1: "shift", 0x11: "ctrl", 0xA2: "ctrl", 0xA3: "ctrl",
    0x12: "alt", 0xA4: "alt", 0xA5: "alt", 0x5B: "win", 0x5C: "win",
}  # fmt: skip
OWN = {"f8", "f9"}  # as teclas do próprio airken


class Listener:
    """Traduz os eventos crus em ``Press``. Sem Windows, para poder ser testado."""

    def __init__(self, on_press: Callable[[Press], None]) -> None:
        self._on_press = on_press
        self._down: set[int] = set()
        self._alone = False  # a tecla Windows apertada sozinha abre o menu Iniciar

    @property
    def held(self) -> frozenset[str]:
        return frozenset(MODIFIERS[key] for key in self._down)

    def feed(self, key: int, down: bool, text: str, dead: bool, t: float) -> None:
        if key in MODIFIERS:
            if down:
                self._alone = MODIFIERS[key] == "win" and not self._down
                self._down.add(key)
                return
            alone, self._alone = self._alone, False
            self._down.discard(key)
            if alone:
                self._on_press(Press("win", t=t))
            return
        if not down:
            return
        self._alone = False
        name = NAMES.get(key, "")
        if name in OWN or not (name or text):
            return
        self._on_press(Press(name, self.held, text, dead, t))


class KeyWatcher:
    """``on_press`` é chamado na thread do gancho e precisa voltar logo."""

    def __init__(self, on_press: Callable[[Press], None], injected: bool = False) -> None:
        self._listener = Listener(on_press)
        self._injected = injected  # também as teclas que programas simulam
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self.active = False

    def start(self) -> bool:
        if sys.platform != "win32" or self._thread is not None:
            return self.active
        ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(ready,), name="airken-keys", daemon=True
        )
        self._thread.start()
        ready.wait(2)
        return self.active

    def stop(self) -> None:
        thread, self._thread = self._thread, None
        if thread is None:
            return
        from airken.desktop import win32

        win32.quit_thread(self._thread_id)
        thread.join(timeout=2)

    def _run(self, ready: threading.Event) -> None:
        from airken.desktop import win32

        def key(code: int, scan: int, down: bool, injected: bool) -> None:
            if injected and not self._injected:
                return
            text, dead = "", False
            if down and code not in MODIFIERS:
                text, dead = win32.key_text(code, scan, self._listener.held)
            self._listener.feed(code, down, text, dead, time.perf_counter())

        try:
            self._thread_id = win32.current_thread_id()
            with win32.keyboard_hook(key) as installed:
                self.active = installed
                ready.set()
                if installed:
                    win32.pump()
        except Exception:
            log.exception("Falha ao ouvir o teclado")
        finally:
            self.active = False
            ready.set()
