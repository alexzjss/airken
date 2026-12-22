"""O que o assistente pergunta ao PC: o que toca, a bateria, se a tela está bloqueada.

O título da música é lido para aparecer no painel rápido e fica só na memória.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger(__name__)

FRESH = 1.0  # s entre leituras enquanto alguém quer saber
WANTED = 3.0  # s depois do último pedido até parar de ler


@dataclass(frozen=True, slots=True)
class Track:
    title: str = ""
    artist: str = ""
    playing: bool = False


class Player(Protocol):
    """Usado numa thread só."""

    def track(self) -> Track | None: ...

    def pause(self) -> int:
        """Pausa o que estiver tocando e o memoriza; quantos parou."""
        ...

    def resume(self) -> None:
        """Continua só o que ``pause`` parou."""
        ...

    def close(self) -> None: ...


class Room:
    def __init__(self, player: Callable[[], Player] | None) -> None:
        self._make = player
        self._jobs: queue.Queue[Callable[[Player], object] | None] = queue.Queue()
        self._track: Track | None = None
        self._asked = -WANTED
        self.ready = False
        self._thread = threading.Thread(target=self._run, name="airken-room", daemon=True)

    def start(self) -> None:
        if self._make is not None:
            self._thread.start()

    def close(self) -> None:
        if self._thread.is_alive():
            self._jobs.put(None)
            self._thread.join(timeout=3)

    @property
    def track(self) -> Track | None:
        """O que toca. Perguntar já pede a próxima leitura; a primeira resposta pode ser velha."""
        idle = time.monotonic() - self._asked > WANTED
        self._asked = time.monotonic()
        if idle:
            self._track = None
            self._jobs.put(self._read)
        return self._track

    def pause(self) -> None:
        self._jobs.put(lambda player: player.pause())

    def resume(self) -> None:
        self._jobs.put(lambda player: player.resume())

    def _read(self, player: Player) -> None:
        self._track = player.track()

    def _run(self) -> None:
        try:
            player = self._make()
        except Exception:
            log.warning("Sem acesso à mídia", exc_info=True)
            return
        self.ready = True
        try:
            while True:
                try:
                    job = self._jobs.get(timeout=FRESH)
                except queue.Empty:
                    if time.monotonic() - self._asked > WANTED:
                        continue
                    job = self._read
                if job is None:
                    return
                try:
                    job(player)
                except Exception:
                    log.warning("Falha num pedido de mídia", exc_info=True)
        finally:
            player.close()

    # --- diretos, de qualquer thread ---

    @staticmethod
    def battery() -> tuple[int, bool] | None:
        """Porcentagem e se está na tomada; ``None`` num PC sem bateria."""
        if sys.platform != "win32":
            return None
        from airken.desktop import _room

        return _room.battery()

    @staticmethod
    def lock() -> bool:
        if sys.platform != "win32":
            return False
        from airken.desktop import _room

        return _room.lock()

    @staticmethod
    def locked() -> bool:
        if sys.platform != "win32":
            return False
        from airken.desktop import _room

        return _room.locked()


def create_room() -> Room:
    if sys.platform != "win32":
        return Room(None)

    def player() -> Player:
        from airken.desktop._room import WindowsPlayer

        return WindowsPlayer()

    return Room(player)
