"""O próximo passo, oferecido num cartão discreto: polegar para cima aceita, varrer dispensa.

De onde vêm: um download que terminou, a mídia que ficou pausada e uma sequência que a pessoa
repete. Nada acontece sem resposta, e o que foi dispensado não volta na mesma sessão.
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SECONDS = 15.0  # s de cada oferta na tela
MOST = 3
EVERY = 4.0  # s entre duas olhadas na pasta de downloads
UNFINISHED = {".crdownload", ".part", ".partial", ".tmp", ".download", ".opdownload"}
# Só estes abrem direto; de qualquer outro tipo, programas inclusive, abre-se a pasta
OPENS = set(
    ".pdf .txt .md .csv .docx .doc .xlsx .xls .pptx .ppt .odt .ods .odp .epub "
    ".png .jpg .jpeg .gif .webp .bmp .heic .mp4 .mkv .mov .webm .avi .mp3 .wav .flac .m4a .ogg "
    ".zip .7z .rar".split()
)


@dataclass(frozen=True, slots=True)
class Offer:
    key: str  # o mesmo assunto não é oferecido duas vezes
    title: str
    detail: str
    accept: Callable[[], None]


class Offers:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._queue: deque[Offer] = deque()
        self._seen: set[str] = set()
        self._since = -math.inf
        self.enabled = True

    def add(self, offer: Offer) -> bool:
        with self._lock:
            if not self.enabled or offer.key in self._seen or len(self._queue) >= MOST:
                return False
            self._seen.add(offer.key)
            if not self._queue:
                self._since = self._clock()
            self._queue.append(offer)
            return True

    def current(self) -> tuple[Offer | None, int]:
        """A oferta na tela e quantas há ao todo."""
        with self._lock:
            if self._queue and self._clock() - self._since > SECONDS:
                self._next()
            return (self._queue[0] if self._queue else None), len(self._queue)

    def answer(self, yes: bool) -> bool:
        with self._lock:
            offer = self._queue[0] if self._queue else None
            if offer is None:
                return False
            self._next()
        if yes:
            offer.accept()
        return True

    def clear(self) -> None:
        with self._lock:
            self._queue.clear()

    def _next(self) -> None:
        self._queue.popleft()
        self._since = self._clock()


class Downloads:
    """Avisa quando um arquivo novo termina de chegar. Só olha nomes e tamanhos."""

    def __init__(self, folder: Path, found: Callable[[Path], None]) -> None:
        self._folder, self._found = folder, found
        self._known: set[str] | None = None
        self._sizes: dict[str, int] = {}
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="airken-downloads", daemon=True)
            self._thread.start()

    def close(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.look()
            except OSError:
                log.debug("Pasta de downloads ilegível", exc_info=True)
            self._stop.wait(EVERY)

    def look(self) -> None:
        now: dict[str, int] = {}
        with os.scandir(self._folder) as entries:
            for entry in entries:
                hidden = entry.name.startswith((".", "~$")) or entry.name.lower() == "desktop.ini"
                if hidden or Path(entry.name).suffix.lower() in UNFINISHED or not entry.is_file():
                    continue
                now[entry.name] = entry.stat().st_size
        if self._known is None:
            self._known = set(now)
        for name, size in now.items():
            if name in self._known:
                continue
            if size and self._sizes.get(name) == size:  # parou de crescer
                self._known.add(name)
                self._found(self._folder / name)
        self._known &= set(now)
        self._sizes = now


def target_of(path: Path) -> str:
    """O que abrir para um arquivo que chegou: ele mesmo ou a pasta em que está."""
    return str(path if path.suffix.lower() in OPENS else path.parent)
