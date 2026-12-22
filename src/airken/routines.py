"""Percebe ações que a pessoa repete na mesma ordem e propõe juntá-las numa macro.

Só entram ações escolhidas nos menus, por gesto ou por voz, nunca texto nem teclas digitadas. As
contagens ficam em ``routines.json``, neste PC.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

NEXT = 25.0  # s entre um passo e o seguinte
TIMES = 3
LONGEST = 3
MOST = 200
KINDS = ("app", "layout", "act")
SKIP = {"act:volume_up", "act:volume_down"}


class Routines:
    def __init__(self, path: Path | None, found: Callable[[tuple[str, ...]], None]) -> None:
        self._path, self._found = path, found
        self.enabled = True
        self._counts: dict[tuple[str, ...], int] = {}
        self._done: set[tuple[str, ...]] = set()
        self._recent: list[str] = []
        self._t = -math.inf
        self._load()

    def note(self, action: str, t: float) -> None:
        if not self.enabled or action.partition(":")[0] not in KINDS or action in SKIP:
            return
        if t - self._t > NEXT:
            self._recent = []
        self._t = t
        if self._recent[-1:] == [action]:
            return
        self._recent = [*self._recent, action][-LONGEST:]
        ready = []
        for size in range(2, len(self._recent) + 1):
            steps = tuple(self._recent[-size:])
            if len(set(steps)) < size:
                continue  # ir e voltar entre dois programas não é uma rotina
            self._counts[steps] = self._counts.get(steps, 0) + 1
            if self._counts[steps] >= TIMES and steps not in self._done:
                ready.append(steps)
        if len(self._counts) > MOST:
            keep = sorted(self._counts, key=self._counts.get, reverse=True)[: MOST // 2]
            self._counts = {steps: self._counts[steps] for steps in keep}
        self._save()
        if ready:
            steps = max(ready, key=len)
            self._done |= {steps, *ready}
            self._save()
            self._found(steps)

    def forget(self) -> None:
        self._counts, self._done, self._recent = {}, set(), []
        self._save()

    def _save(self) -> None:
        if self._path is None:
            return
        data = {
            "counts": [[list(steps), count] for steps, count in self._counts.items()],
            "done": [list(steps) for steps in self._done],
        }
        try:
            self._path.write_text(json.dumps(data), "utf-8")
        except OSError:
            log.warning("Não foi possível guardar as sequências", exc_info=True)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            self._counts = {tuple(map(str, steps)): int(n) for steps, n in data["counts"]}
            self._done = {tuple(map(str, steps)) for steps in data["done"]}
        except (OSError, ValueError, TypeError, KeyError):
            log.warning("Sequências salvas ilegíveis; começando do zero")
