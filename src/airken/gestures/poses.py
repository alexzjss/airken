"""Poses sem função própria, para cada pessoa dar a elas a que quiser: três prontas e as que
ela mesma ensinou.

As prontas são as que não se confundem com apontar, clicar, rolar, agarrar nem com a palma:
dedos do meio dobrados e vizinhos esticados não acontecem sem querer.
"""

from __future__ import annotations

from collections.abc import Sequence

from airken.gestures import own
from airken.gestures.features import extract
from airken.types import HandFrame

OPEN, SHUT = 0.80, 0.35  # extensão de um dedo esticado e de um dobrado
KEEP_OPEN, KEEP_SHUT = 0.65, 0.50
SURE = 0.10  # s para o quadro deixar de ir ao motor fino
HOLD = 0.45  # s segurando para valer
LOST = 0.15
UPRIGHT = 0.3
# Indicador, médio, anelar e mínimo
POSES = {
    "horns": (True, False, False, True),
    "three": (True, True, True, False),
    "pinky": (False, False, False, True),
}


class Poses:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._name = ""
        self._since = self._seen = 0.0
        self._fired = False

    @property
    def since(self) -> float:
        return self._since

    def update(
        self,
        frame: HandFrame,
        wanted: frozenset[str],
        taught: Sequence[tuple[str, Sequence[float]]] = (),
    ) -> tuple[str, bool]:
        """``(pose que acabou de valer, o quadro pertence a uma pose)``."""
        t = frame.t
        name = self._read(frame, wanted, taught)
        if name and name == self._name:
            self._seen = t
        elif name:
            self._name, self._since, self._seen, self._fired = name, t, t, False
        elif self._name and t - self._seen > LOST:
            self.reset()
        if not self._name:
            return "", False
        held = self._seen - self._since
        if held >= HOLD and not self._fired:
            self._fired = True
            return self._name, True
        return "", held >= SURE

    def _read(self, frame: HandFrame, wanted: frozenset[str], taught) -> str:
        if not (wanted or taught) or len(frame.hands) != 1:
            return ""
        if taught and (shape := own.describe(frame.hands[0], frame.aspect)):
            if name := own.recognise(shape, taught, self._name):
                return name
        f = extract(frame.hands[0], frame.aspect)
        if f is None or f.upright < UPRIGHT:
            return ""
        for name in wanted:
            keep = name == self._name
            wide, shut = (KEEP_OPEN, KEEP_SHUT) if keep else (OPEN, SHUT)
            pairs = zip(POSES[name], f.fingers, strict=True)
            if all(value > wide if out else value < shut for out, value in pairs):
                return name
        return ""
