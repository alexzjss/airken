"""Atalho global de emergência."""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)

F8 = 0x77  # VK_F8


class EmergencyHotkey:
    """Chama ``callback`` quando a tecla é apertada, com qualquer programa em foco.

    O callback roda na thread do atalho. ``error`` explica, em português, por que o registro
    falhou.
    """

    def __init__(self, callback: Callable[[], None], key: int = F8) -> None:
        self._callback = callback
        self._key = key
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self.registered = False
        self.error = ""

    def start(self) -> bool:
        """Espera o registro terminar e devolve se deu certo."""
        if sys.platform != "win32":
            self.error = "O atalho global só existe no Windows."
            return False
        if self._thread is not None:
            return self.registered
        ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(ready,), name="airken-hotkey", daemon=True
        )
        self._thread.start()
        ready.wait()
        if not self.registered:
            self._thread.join()
            self._thread = None
        return self.registered

    def stop(self) -> None:
        thread, self._thread = self._thread, None
        if thread is None:
            return
        from airken.desktop import win32

        win32.quit_thread(self._thread_id)
        if thread is not threading.current_thread():  # stop() chamado de dentro do callback
            thread.join(timeout=2)

    def _run(self, ready: threading.Event) -> None:
        # RegisterHotKey entrega WM_HOTKEY à thread que registrou; por isso tudo acontece nela
        try:
            from airken.desktop import win32

            self._thread_id = win32.current_thread_id()
            code = win32.register_hotkey(self._key)
            if code:
                self.error = (
                    "A tecla de emergência já está em uso por outro programa."
                    if code == win32.ERROR_HOTKEY_ALREADY_REGISTERED
                    else f"Não foi possível registrar a tecla de emergência (erro {code})."
                )
                log.error("%s", self.error)
                return
            self.error = ""
            self.registered = True
        except Exception as error:
            self.error = f"Não foi possível registrar a tecla de emergência ({error})."
            log.exception("Falha ao registrar a tecla de emergência")
            return
        finally:
            ready.set()

        try:
            while win32.wait_hotkey():
                try:
                    self._callback()
                except Exception:
                    log.exception("Falha no callback da tecla de emergência")
        finally:
            self.registered = False
            win32.unregister_hotkey()
