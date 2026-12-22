"""Respostas faladas com a voz do próprio Windows. Nada sai do PC e nenhuma voz é baixada."""

from __future__ import annotations

import logging
import queue
import sys
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)

PORTUGUESE = ("Language=416", "Language=816")  # Brasil, Portugal
ASYNC, PURGE = 1, 2
LONGEST = 200


def _windows_voice():
    """Função que fala um texto (vazio = cala), ou ``None`` se não há voz em português."""
    import comtypes
    import comtypes.client

    comtypes.CoInitialize()
    voice = comtypes.client.CreateObject("SAPI.SpVoice", dynamic=True)
    for language in PORTUGUESE:
        found = voice.GetVoices(language)
        if found.Count:
            voice.Voice = found.Item(0)
            break
    else:
        return None
    return lambda text: voice.Speak(text, ASYNC | PURGE)


class Speaker:
    def __init__(self, make: Callable[[], Callable[[str], object] | None] | None = None) -> None:
        self.enabled = False
        self.available: bool | None = None  # ``None`` até a primeira fala
        self._make = make or (_windows_voice if sys.platform == "win32" else lambda: None)
        self._queue: queue.Queue[str | None] = queue.Queue()
        self._thread: threading.Thread | None = None

    def say(self, text: str) -> None:
        if self.enabled and text:
            self._put(text[:LONGEST])

    def hush(self) -> None:
        """Cala na hora: a pessoa vai falar, ou apertou F8."""
        if self._thread is not None:
            self._put("")

    def close(self) -> None:
        if self._thread is not None:
            self._queue.put(None)
            self._thread.join(timeout=2)

    def _put(self, text: str) -> None:
        if self._thread is None:  # a voz só é carregada por quem a usa
            self._thread = threading.Thread(target=self._run, name="airken-speaker", daemon=True)
            self._thread.start()
        self._queue.put(text)

    def _run(self) -> None:
        try:
            speak = self._make()
        except Exception:
            log.warning("Voz do Windows indisponível", exc_info=True)
            speak = None
        self.available = speak is not None
        while (text := self._queue.get()) is not None:
            if speak is not None:
                try:
                    speak(text)
                except Exception:
                    log.warning("Falha ao falar", exc_info=True)
