"""Quanto e como o airken é usado, por dia. Só contagens, só neste PC: nenhum programa, texto,
lugar da tela ou horário fica guardado."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path

from airken.slips import SLIPS
from airken.types import (
    ButtonDown,
    Command,
    EngineState,
    Flick,
    GrabStart,
    Mode,
    RingStart,
    ScrollStart,
)

log = logging.getLogger(__name__)

KEEP = 90  # dias
GAP = 0.5  # s entre passos; mais que isto é pausa, não uso
SECONDS = "seconds"
# Na ordem das telas; os ids são os de ``catalog``
GESTURES = (
    "click", "right", "scroll", "flick", "ring", "dial", "grab", "palm", "three", "horns",
    "pinky", "own",
)  # fmt: skip


class Usage:
    """``update`` e ``count`` vêm da thread dos gestos; o resto, da interface."""

    def __init__(self, path: Path | None = None, today: Callable[[], date] = date.today) -> None:
        self._path, self._today = path, today
        self.enabled = True
        self._lock = threading.Lock()
        self._days: dict[str, dict[str, float]] = {}
        self._best: dict[str, int] = {}
        self._t: float | None = None
        self._kind = ""
        self._dirty = False
        self._load()

    def update(self, commands: Sequence[Command], state: EngineState, kind: str, t: float) -> None:
        """``kind`` é o que está aberto por cima da tela."""
        last, self._t = self._t, t
        turned, self._kind = kind == "dial" != self._kind, kind
        if not self.enabled:
            return
        if state.mode not in (Mode.IDLE, Mode.ARMING) and last is not None and 0 < t - last < GAP:
            self._add(SECONDS, t - last)
        for command in commands:
            match command:
                case ButtonDown(button="left"):
                    self._add("click")
                case ButtonDown(button="right"):
                    self._add("right")
                case ScrollStart():
                    self._add("scroll")
                case Flick():
                    self._add("flick")
                case RingStart():
                    self._add("ring")
                case GrabStart():
                    self._add("grab")
        if turned:
            self._add("dial")

    def count(self, gesture: str) -> None:
        if self.enabled:
            self._add("own" if gesture.startswith("own:") else gesture)

    def _add(self, name: str, amount: float = 1) -> None:
        with self._lock:
            day = self._days.setdefault(self._today().isoformat(), {})
            day[name] = day.get(name, 0) + amount
            self._dirty = True

    # --- leitura ---

    def days(self, count: int) -> list[tuple[date, dict[str, float]]]:
        """Os últimos ``count`` dias, do mais antigo a hoje, com os vazios."""
        today = self._today()
        with self._lock:
            return [
                (day, dict(self._days.get(day.isoformat(), {})))
                for day in (today - timedelta(days=back) for back in range(count - 1, -1, -1))
            ]

    def total(self, count: int) -> dict[str, float]:
        total: dict[str, float] = {}
        for _, day in self.days(count):
            for name, amount in day.items():
                total[name] = total.get(name, 0) + amount
        return total

    def never(self) -> list[str]:
        """Gestos que nunca saíram, para a tela sugerir."""
        used = self.total(KEEP)
        return [name for name in GESTURES if name != "own" and not used.get(name)]

    def best(self, game: str) -> int:
        return self._best.get(game, 0)

    def set_best(self, game: str, score: int) -> bool:
        """Verdadeiro se é recorde."""
        with self._lock:
            if score <= self._best.get(game, 0):
                return False
            self._best[game] = score
            self._dirty = True
            return True

    def forget(self) -> None:
        with self._lock:
            self._days, self._best, self._dirty = {}, {}, True
        self.save()

    # --- arquivo ---

    def save(self) -> None:
        with self._lock:
            if self._path is None or not self._dirty:
                return
            oldest = (self._today() - timedelta(days=KEEP)).isoformat()
            self._days = {day: counts for day, counts in self._days.items() if day > oldest}
            days = {
                day: {name: round(amount, 1) for name, amount in counts.items()}
                for day, counts in self._days.items()
            }
            text = json.dumps({"days": days, "best": self._best})
            self._dirty = False
        try:
            self._path.write_text(text, "utf-8")
        except OSError:
            log.warning("Não foi possível guardar o uso", exc_info=True)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            known = {SECONDS, *GESTURES, *SLIPS}
            self._days = {
                date.fromisoformat(day).isoformat(): {
                    name: float(amount) for name, amount in counts.items() if name in known
                }
                for day, counts in data["days"].items()
            }
            self._best = {str(game): int(score) for game, score in data["best"].items()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            log.warning("Uso salvo ilegível; começando do zero")
            self._days, self._best = {}, {}
