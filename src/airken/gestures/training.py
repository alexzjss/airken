"""Treino: aprende a pinça de cada pessoa em ~20 s, na pose em que ela usa o controle."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Literal

import numpy as np

from airken.config import GestureConfig
from airken.gestures import features as ft
from airken.gestures.features import HandFeatures
from airken.types import HandFrame

Step = Literal["relax", "pinch", "middle", "scroll", "done", "failed"]

RELAX_SECONDS, SCROLL_SECONDS = 2.5, 1.0
PINCHES, MIDDLES = 4, 3
ENOUGH = 2  # pinças que bastam se o tempo acabar
STEP_SECONDS = {"pinch": 14.0, "middle": 10.0, "scroll": 8.0}
HINT_SECONDS = 5.0  # sem progresso
SWING = 0.13  # palmas; queda e subida mínimas para contar uma pinça
GRACE = 0.4  # s sem mão antes de avisar
FOLLOW = 0.20  # m por quadro; além disso é outra mão
CLOSED_RANGE, OPEN_RANGE, SPAN_MIN = (0.02, 0.60), (0.25, 1.40), 0.15

_ASK = {
    "relax": "Aponte para a tela com a mão relaxada, do seu jeito.",
    "pinch": "Toque o polegar no indicador e abra, 4 vezes, sem pressa.",
    "middle": "Agora toque o polegar no dedo médio e abra, 3 vezes.",
    "scroll": "Junte o indicador e o médio esticados e segure.",
    "done": "Pronto! O clique agora segue a sua mão.",
    "failed": "Não consegui medir sua pinça. Aproxime o celular, melhore a luz e tente de novo.",
}
_HINT = {
    "relax": "Deixe a mão inteira aparecer na imagem.",
    "pinch": "Abra bem os dedos entre um toque e outro.",
    "middle": "Estique o indicador e toque só o médio no polegar.",
    "scroll": "Encoste o indicador no médio e deixe os outros dedos dobrados.",
}
_NO_HAND = "Mostre a mão para a câmera."


@dataclass(frozen=True, slots=True)
class TrainingStatus:
    step: Step
    progress: float  # 0..1 do passo atual
    message: str
    profile: dict[str, float | bool] | None = None  # só em "done"; campos de GestureConfig


class _Swings:
    """Conta fechamentos por vales entre dois picos e guarda as distâncias."""

    def __init__(self) -> None:
        self.closed: list[float] = []
        self.opened: list[float] = []
        self._high = -math.inf
        self._low = math.inf
        self._falling = False
        self._valid = True

    def add(self, gap: float, valid: bool) -> None:
        if not self._falling:
            self._high = max(self._high, gap)
            if gap < self._high - max(SWING, 0.25 * self._high):
                self._falling, self._low, self._valid = True, gap, valid
            return
        if gap < self._low:
            self._low, self._valid = gap, valid
        if gap > self._low + max(SWING, 0.4 * (self._high - self._low)):
            if self._valid:
                self.closed.append(self._low)
                self.opened.append(self._high)
            self._falling, self._high = False, gap


class TrainingSession:
    def __init__(self, config: GestureConfig):
        self._config = config
        self._step: Step = "relax"
        self._t = -math.inf
        self._begin(None)
        self._rest: list[float] = []
        self._pinch: tuple[float, float] | None = None
        self._middle: tuple[float, float] | None = None
        self._profile: dict[str, float | bool] | None = None

    def update(self, frame: HandFrame) -> TrainingStatus:
        if self._step in ("done", "failed") or not math.isfinite(frame.t) or frame.t <= self._t:
            return self._status()
        self._t = t = frame.t
        if not (math.isfinite(frame.aspect) and frame.aspect > 0):
            return self._status()
        if abs(frame.aspect - self._aspect) > 0.02 * frame.aspect:
            # Celular girado: a posição muda de unidade, as distâncias da mão não.
            self._aspect, self._last = frame.aspect, None
            self._gaps.clear()
        f = self._pick(frame)
        if f is None:
            if t - self._seen_t > GRACE:
                self._gaps.clear()
                # O relógio do passo para enquanto não há mão para medir.
                self._shift(t - self._clock_t)
            self._clock_t = t
            return self._status(_NO_HAND if t - self._seen_t > GRACE else "")
        self._seen_t = self._clock_t = t
        self._begin_t = t if self._begin_t is None else self._begin_t
        self._good_t = t if self._good_t is None else self._good_t
        dt, self._frame_t = min(t - self._frame_t, 0.1), t
        # Mediana de três quadros: um ponto ruim não vira uma pinça.
        self._gaps.append((f.pinch_index, f.pinch_middle))
        index, middle = np.median(self._gaps, axis=0)
        getattr(self, f"_do_{self._step}")(f, float(index), float(middle), dt)
        return self._status()

    # --- Passos ---

    def _do_relax(self, f: HandFeatures, index: float, middle: float, dt: float) -> None:
        if f.openness < ft.FIST_OFF:
            return
        self._rest.append(index)
        self._held += dt
        self._good_t = self._t
        self._progress = min(self._held / RELAX_SECONDS, 1.0)
        if self._progress >= 1.0:
            self._begin("pinch")

    def _do_pinch(self, f: HandFeatures, index: float, middle: float, dt: float) -> None:
        self._count(index, f.openness > ft.FIST_ON, PINCHES)
        if self._finished(PINCHES):
            self._pinch = self._measure(self._rest)
            self._begin("middle")

    def _do_middle(self, f: HandFeatures, index: float, middle: float, dt: float) -> None:
        self._count(middle, middle < index and f.openness > ft.FIST_ON, MIDDLES)
        if self._finished(MIDDLES):
            self._middle = self._measure([])
            self._begin("scroll")

    def _do_scroll(self, f: HandFeatures, index: float, middle: float, dt: float) -> None:
        if ft.is_scroll(f, held=self._held > 0):
            self._held += dt
            self._good_t = self._t
        else:
            self._held = max(0.0, self._held - 2 * dt)
        self._progress = min(self._held / SCROLL_SECONDS, 1.0)
        # Este passo só ensina o gesto: não acertar não invalida o que já foi medido.
        if self._progress >= 1.0 or self._late():
            self._finish()

    def _count(self, gap: float, valid: bool, wanted: int) -> None:
        before = len(self._swings.closed)
        self._swings.add(gap, valid)
        if len(self._swings.closed) > before:
            self._good_t = self._t
        self._progress = min(len(self._swings.closed) / wanted, 1.0)

    def _finished(self, wanted: int) -> bool:
        return len(self._swings.closed) >= wanted or self._late()

    def _late(self) -> bool:
        return self._t - self._begin_t > STEP_SECONDS[self._step]

    def _measure(self, rest: list[float]) -> tuple[float, float] | None:
        """(aberta, fechada), ou None quando não dá para confiar."""
        if len(self._swings.closed) < ENOUGH:
            return None
        closed = float(np.median(self._swings.closed))
        # A abertura útil é a do uso normal, não a do gesto exagerado do treino.
        opened = float(np.percentile(self._swings.opened, 40))
        if rest and (usual := float(np.median(rest))) > closed + SPAN_MIN:
            opened = min(opened, usual)
        if not (CLOSED_RANGE[0] <= closed <= CLOSED_RANGE[1] and opened >= OPEN_RANGE[0]):
            return None
        opened = min(opened, OPEN_RANGE[1])
        return (opened, closed) if opened - closed >= SPAN_MIN else None

    def _finish(self) -> None:
        if self._pinch is None:
            self._begin("failed")
            return
        base = GestureConfig()
        middle = self._middle or (base.middle_open, base.middle_closed)
        self._profile = {
            "trained": True,
            "pinch_open": round(self._pinch[0], 3),
            "pinch_closed": round(self._pinch[1], 3),
            "middle_open": round(middle[0], 3),
            "middle_closed": round(middle[1], 3),
        }
        self._begin("done")

    # --- Apoio ---

    def _begin(self, step: Step | None) -> None:
        if step is None:  # primeira vez
            self._aspect = 0.0
            self._last: tuple[float, float] | None = None
            self._seen_t = self._clock_t = self._frame_t = -math.inf
            self._gaps: deque[tuple[float, float]] = deque(maxlen=3)
        else:
            self._step = step
        self._swings = _Swings()
        self._held = 0.0
        self._progress = 1.0 if step == "done" else 0.0
        self._begin_t: float | None = None if step is None else self._t
        self._good_t = self._begin_t

    def _shift(self, seconds: float) -> None:
        if self._begin_t is not None and math.isfinite(seconds):
            self._begin_t += seconds
            self._good_t += seconds

    def _pick(self, frame: HandFrame) -> HandFeatures | None:
        hands = [
            (h.score, f) for h in frame.hands if (f := ft.extract(h, frame.aspect)) is not None
        ]
        if self._last is not None and frame.t - self._seen_t < GRACE:
            hands = [(-self._away(f), f) for _, f in hands if self._away(f) < FOLLOW]
        if not hands:
            return None
        f = max(hands, key=lambda h: h[0])[1]
        self._last = (f.anchor[0] * frame.aspect, f.anchor[1])
        return f

    def _away(self, f: HandFeatures) -> float:
        x, y = f.anchor[0] * self._aspect, f.anchor[1]
        return math.dist((x, y), self._last) / f.scale

    def _status(self, message: str = "") -> TrainingStatus:
        if not message:
            message = _ASK[self._step]
            stuck = self._good_t is not None and self._t - self._good_t > HINT_SECONDS
            if stuck and self._step in _HINT:
                message = _HINT[self._step]
            elif self._step in ("pinch", "middle") and 0 < self._progress < 1:
                done = len(self._swings.closed)
                total = PINCHES if self._step == "pinch" else MIDDLES
                message = f"Isso! {done} de {total}."
        return TrainingStatus(self._step, self._progress, message, self._profile)
