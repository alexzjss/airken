"""Timers e lembretes. O texto fica só no PC, em ``reminders.json``, até a hora chegar."""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MOST = 50
STALE = 3600.0  # s; um timer que venceu há mais que isto, com o airken fechado, já não importa


@dataclass(frozen=True, slots=True)
class Item:
    at: float  # ``time.time()``
    text: str = ""  # vazio = timer

    @property
    def label(self) -> str:
        return self.text or "Timer"


class Reminders:
    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self._path, self._clock = path, clock
        self._lock = threading.Lock()
        self._items: list[Item] = []
        self._added: list[Item] = []  # em ordem de criação, para cancelar o último
        self._load()

    @property
    def pending(self) -> list[Item]:
        with self._lock:
            return sorted(self._items, key=lambda item: item.at)

    def add(self, at: float, text: str = "") -> Item:
        item = Item(at, text.strip()[:200])
        with self._lock:
            self._items = [*self._items, item][-MOST:]
            self._added.append(item)
        self._save()
        return item

    def due(self) -> list[Item]:
        now = self._clock()
        with self._lock:
            ready = [item for item in self._items if item.at <= now]
            if not ready:
                return []
            self._items = [item for item in self._items if item.at > now]
        self._save()
        return sorted(ready, key=lambda item: item.at)

    def cancel(self) -> Item | None:
        """O criado por último, ou o próximo a vencer."""
        with self._lock:
            last = next((i for i in reversed(self._added) if i in self._items), None)
            last = last or min(self._items, key=lambda item: item.at, default=None)
            if last is not None:
                self._items.remove(last)
        self._save()
        return last

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            items = [
                Item(float(d["at"]), str(d["text"]))
                for d in json.loads(self._path.read_text("utf-8"))
            ]
        except (OSError, ValueError, TypeError, KeyError):
            log.warning("Lembretes salvos ilegíveis; começando do zero")
            return
        now = self._clock()
        self._items = [item for item in items if item.text or item.at > now - STALE]

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            temporary = self._path.with_suffix(".tmp")
            data = [asdict(item) for item in self.pending]
            temporary.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            temporary.replace(self._path)
        except OSError:
            log.warning("Não foi possível guardar os lembretes", exc_info=True)
