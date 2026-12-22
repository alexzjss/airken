"""Teste rápido de conforto: ~15 s que escolhem os ajustes para a mão de cada um.

Mede quanto a mão treme parada, até onde ela vai sem esforço e o quanto ela fecha num toque
leve. Fala a mesma língua do treino (``TrainingStatus``), então usa a mesma tela.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.config import GestureConfig
from airken.gestures import features as ft
from airken.gestures.features import HandFeatures
from airken.gestures.training import GRACE, TrainingStatus, _Swings
from airken.types import HandFrame

STILL_SECONDS, WIDE_SECONDS = 4.0, 5.0
SKIP = 0.8  # s do começo de cada passo: a mão ainda está chegando
TOUCHES, ENOUGH, TOUCH_SECONDS = 4, 2, 12.0
DRIFT = 0.5  # s; mais lento que isto é a mão descansando, não tremendo
CALM, SHAKY = 0.0011, 0.0045  # m (desvio padrão): a mão comum no ar e um tremor forte
FULL_SPAN = 0.18  # m de lado a lado de quem se move à vontade
SHORTEST = 0.35
PATIENCE = 20.0  # s sem mão até desistir

ASK = {
    "still": "Aponte para a tela e segure a mão parada.",
    "wide": "Leve a mão de um lado ao outro, só até onde for confortável.",
    "light": "Toque o polegar no indicador de leve, 4 vezes, sem apertar.",
    "done": "Pronto! O controle agora combina com a sua mão.",
    "failed": "Não consegui ver a mão direito. Melhore a luz ou chegue o celular mais perto.",
}
NO_HAND = "Mostre a mão que você quer usar."


class ComfortTest:
    def __init__(self, config: GestureConfig) -> None:
        self._config = config
        self._step = "still"
        self._t = -math.inf
        self._seen_t: float | None = None
        self._waited = 0.0
        self._elapsed = 0.0
        self._path: list[tuple[float, float, float]] = []  # segundos do passo e metros
        self._sides: list[str] = []
        self._scales: deque[float] = deque(maxlen=15)
        self._touches = _Swings()
        self._gaps: deque[float] = deque(maxlen=3)
        self._shake = self._span = 0.0
        self._profile: dict[str, object] | None = None

    def update(self, frame: HandFrame) -> TrainingStatus:
        if self._step in ("done", "failed") or not math.isfinite(frame.t) or frame.t <= self._t:
            return self._status()
        dt, self._t = min(frame.t - self._t, 0.1), frame.t
        found = [(h, f) for h in frame.hands if (f := ft.extract(h, frame.aspect)) is not None]
        if not found:
            self._waited += dt
            if self._waited > PATIENCE:
                self._step = "failed"
            lost = self._seen_t is None or frame.t - self._seen_t > GRACE
            return self._status(NO_HAND if lost else "")
        hand, f = max(found, key=lambda pair: pair[0].score)
        self._seen_t, self._waited = frame.t, 0.0
        self._sides.append(hand.side)
        self._elapsed += dt
        self._scales.append(f.scale)
        scale = float(np.median(self._scales))  # a de um quadro só tremeria junto
        place = (f.anchor[0] * frame.aspect / scale, f.anchor[1] / scale)
        self._path.append((self._elapsed, *place))
        getattr(self, f"_do_{self._step}")(f)
        return self._status()

    def _next(self, step: str) -> None:
        self._step, self._elapsed = step, 0.0
        self._path.clear()

    def _do_still(self, f: HandFeatures) -> None:
        if self._elapsed >= STILL_SECONDS:
            self._shake = shake(self._path)
            self._next("wide")

    def _do_wide(self, f: HandFeatures) -> None:
        if self._elapsed >= WIDE_SECONDS:
            across = [x for t, x, _ in self._path if t > SKIP]
            self._span = float(np.percentile(across, 95) - np.percentile(across, 5))
            self._next("light")

    def _do_light(self, f: HandFeatures) -> None:
        self._gaps.append(f.pinch_index)
        self._touches.add(float(np.median(self._gaps)), f.openness > ft.FIST_ON)
        if len(self._touches.closed) >= TOUCHES or self._elapsed > TOUCH_SECONDS:
            self._finish()

    def _finish(self) -> None:
        config = self._config
        steady = min(max((self._shake - CALM) / (SHAKY - CALM), 0.0), 1.0)
        reach = min(max(self._span / FULL_SPAN, SHORTEST), 1.0)
        ease = 0.0
        if len(self._touches.closed) >= ENOUGH:
            size = max(config.pinch_open - config.pinch_closed, 0.15)
            low = (float(np.median(self._touches.closed)) - config.pinch_closed) / size
            ease = min(max((low - 0.15) / 0.35, 0.0), 1.0)
        else:  # nem isso saiu: a mão precisa de toda a ajuda
            ease = 1.0
        right = sum(side == "right" for side in self._sides) * 2 >= len(self._sides)
        self._profile = {
            "steady": round(steady, 2) if steady > 0.1 else 0.0,
            "reach": round(reach, 2) if reach < 0.9 else 1.0,
            "ease": round(ease, 2) if ease > 0.1 else 0.0,
            "control_side": "right" if right else "left",
        }
        self._step = "done"

    def _status(self, message: str = "") -> TrainingStatus:
        length = {"still": STILL_SECONDS, "wide": WIDE_SECONDS}.get(self._step)
        progress = 1.0 if self._step == "done" else 0.0
        if length:
            progress = min(self._elapsed / length, 1.0)
        elif self._step == "light":
            progress = len(self._touches.closed) / TOUCHES
        return TrainingStatus(self._step, progress, message or ASK[self._step], self._profile)


def shake(path: list[tuple[float, float, float]]) -> float:
    """Desvio padrão (m) em torno da posição média de meio segundo."""
    points = np.array([p for p in path if p[0] > SKIP])
    if len(points) < 10:
        return 0.0
    t, xy = points[:, 0], points[:, 1:]
    rest = [xy[np.abs(t - now) <= DRIFT / 2].mean(axis=0) for now in t]
    return float(np.sqrt(((xy - rest) ** 2).sum(axis=1).mean()))


def describe(profile: dict[str, object]) -> list[str]:
    """O que o teste escolheu, em frases."""
    side = "esquerda" if profile["control_side"] == "left" else "direita"
    lines = [f"Só a mão {side} controla."]
    if profile["reach"] < 1.0:
        lines.append(f"Basta mover {profile['reach']:.0%} do normal.")
    if profile["steady"]:
        lines.append(f"Firmeza contra tremor em {profile['steady']:.0%}.")
    if profile["ease"]:
        lines.append(f"Toque leve em {profile['ease']:.0%}: não precisa fechar a pinça toda.")
    if len(lines) == 1:
        lines.append("Seus movimentos estão ótimos com os ajustes normais.")
    return lines
