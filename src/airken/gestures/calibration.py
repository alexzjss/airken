"""Calibração da zona: o usuário segura uma pinça parada em dois cantos opostos."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np

from airken.config import GestureConfig
from airken.gestures import features as ft
from airken.gestures.features import HandFeatures
from airken.types import HandFrame

HOLD_SECONDS = 0.6
STILL_RADIUS = 0.025  # m
GRACE = 0.15  # pinça ou mão podem falhar por este tempo
FOLLOW_RADIUS = 0.15  # m; além disso é outra mão
MIN_IMAGE = 0.08  # fração da imagem
MIN_WIDTH, MIN_HEIGHT = 0.08, 0.05  # m; menor que isso o tremor da mão domina o cursor

Step = Literal["top_left", "bottom_right", "done"]

_ASK = {
    "top_left": "Faça uma pinça no canto superior esquerdo da área confortável e segure.",
    "bottom_right": "Agora faça uma pinça no canto inferior direito e segure.",
    "done": "Zona calibrada!",
}
_RELEASE = "Canto registrado! Abra os dedos."
_OPEN_FIRST = "Abra os dedos para começar."
_HOLD = "Segure parado…"
_NO_HAND = "Mostre a mão para a câmera."
_TOO_SMALL = "Área pequena demais. Abra os dedos e recomece pelo canto superior esquerdo."
_WRONG_ORDER = (
    "O segundo canto precisa ficar abaixo e à direita do primeiro. "
    "Abra os dedos e recomece pelo canto superior esquerdo."
)


@dataclass(frozen=True, slots=True)
class CalibrationStatus:
    step: Step
    progress: float  # 0..1 do canto atual
    message: str
    zone: tuple[float, float, float, float] | None = None  # só em "done"


class CalibrationSession:
    def __init__(self, config: GestureConfig):
        self._side = config.control_side
        self._step: Step = "top_left"
        self._first: tuple[float, float] | None = None
        self._zone: tuple[float, float, float, float] | None = None
        self._t = -math.inf
        # Exige ver os dedos abertos antes de cada canto, inclusive o primeiro.
        self._need_release = True
        self._notice = ""
        self._samples: list[tuple[float, float, float]] = []  # t e âncora
        self._scale = 1.0
        self._ok_t = 0.0

    def update(self, frame: HandFrame) -> CalibrationStatus:
        if self._step == "done" or not math.isfinite(frame.t) or frame.t <= self._t:
            return self._status()
        self._t = t = frame.t
        f = self._pick(frame)
        if f is None:
            if self._samples and t - self._ok_t > GRACE:
                self._samples.clear()
            return self._status("" if self._samples or self._notice else _NO_HAND)

        if self._need_release:
            if f.pinch_index > ft.PINCH_OFF:
                self._need_release = False
                self._notice = ""
            return self._status(self._notice or _OPEN_FIRST)

        pinched = f.pinch_index < ft.PINCH_OFF if self._samples else ft.is_left_pinch(f)
        if not pinched:
            if t - self._ok_t > GRACE:
                self._samples.clear()
            return self._status()
        if self._samples and self._away(f, frame.aspect) > STILL_RADIUS:
            self._samples.clear()
        self._samples.append((t, *f.anchor))
        self._scale = f.scale
        self._ok_t = t
        if t - self._samples[0][0] >= HOLD_SECONDS and len(self._samples) > 3:
            self._corner(frame.aspect)
        return self._status()

    def _pick(self, frame: HandFrame) -> HandFeatures | None:
        if not (math.isfinite(frame.aspect) and frame.aspect > 0):
            return None
        hands = [
            f
            for h in frame.hands
            if self._side in ("any", h.side) and (f := ft.extract(h, frame.aspect)) is not None
        ]
        if self._samples:
            hands = [f for f in hands if self._away(f, frame.aspect) < FOLLOW_RADIUS]
        return min(hands, key=lambda f: f.pinch_index, default=None)

    def _away(self, f: HandFeatures, aspect: float) -> float:
        x, y = np.median([s[1:] for s in self._samples], axis=0)
        return math.hypot((f.anchor[0] - x) * aspect, f.anchor[1] - y) / self._scale

    def _corner(self, aspect: float) -> None:
        x, y = (float(v) for v in np.median([s[1:] for s in self._samples], axis=0))
        self._samples.clear()
        self._need_release = True
        if self._first is None:
            self._first = (x, y)
            self._step = "bottom_right"
            self._notice = _RELEASE
            return
        x0, y0 = self._first
        width, height = x - x0, y - y0
        if width <= 0 or height <= 0:
            self._notice = _WRONG_ORDER
        elif (
            min(width, height) < MIN_IMAGE
            or width * aspect / self._scale < MIN_WIDTH
            or height / self._scale < MIN_HEIGHT
        ):
            self._notice = _TOO_SMALL
        else:
            self._zone = (x0, y0, x, y)
            self._step = "done"
            self._notice = ""
            return
        self._first = None
        self._step = "top_left"

    def _status(self, message: str = "") -> CalibrationStatus:
        progress = 1.0 if self._step == "done" else 0.0
        if self._samples:
            progress = min((self._t - self._samples[0][0]) / HOLD_SECONDS, 1.0)
            message = message or _HOLD
        return CalibrationStatus(
            self._step, progress, message or self._notice or _ASK[self._step], self._zone
        )
