"""O celular está bem posicionado? Luz, distância, enquadramento e fluidez, em frases de ação."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from airken.gestures.features import extract
from airken.types import Frame, HandFrame

WINDOW = 1.0  # s: o que vale é o último segundo, não um quadro
ENOUGH = 5  # quadros com mão antes de opinar sobre ela
# Alturas de imagem por metro: a escala da mão diz a distância sem depender da câmera
FAR, CLOSE = 0.75, 3.2
DARK, DIM = 45, 75  # luminância 0..255 da mão
BACKLIT = 70  # quanto o fundo pode passar da mão
EDGE = 0.03
OFF_SIDE, OFF_LOW, OFF_HIGH = 0.24, 0.82, 0.14
SLOW = 27  # quadros/s
STEP = 6  # um pixel a cada seis basta para medir luz


@dataclass(frozen=True, slots=True)
class Check:
    name: str  # light, distance, place ou speed
    title: str
    state: str  # wait, ok ou warn
    text: str


class Fit:
    def __init__(self) -> None:
        self._seen: deque[tuple[float, float, float, tuple[float, float], bool]] = deque()
        self._scene: deque[tuple[float, float]] = deque()

    def update(self, frame: Frame, hands: HandFrame | None) -> None:
        t = frame.t_recv
        small = frame.image[::STEP, ::STEP].astype(np.float32) @ (0.30, 0.59, 0.11)
        self._scene.append((t, float(small.mean())))
        for hand in hands.hands[:1] if hands else ():
            f = extract(hand, hands.aspect)
            if f is None:
                continue
            points = hand.points
            low, high = points.min(axis=0), points.max(axis=0)
            height, width = small.shape
            # Os pontos vêm espelhados e a imagem não
            x0, x1 = sorted((1 - float(high[0]), 1 - float(low[0])))
            rows = slice(max(int(low[1] * height), 0), max(int(high[1] * height), 0) + 1)
            columns = slice(max(int(x0 * width), 0), max(int(x1 * width), 0) + 1)
            patch = small[rows, columns]
            if patch.size:
                cut = bool(low.min() < EDGE or high.max() > 1 - EDGE)
                self._seen.append((t, f.scale, float(np.median(patch)), f.anchor, cut))
        for queue in (self._seen, self._scene):
            while queue and t - queue[0][0] > WINDOW:
                queue.popleft()

    def checks(self, fps: float) -> tuple[Check, ...]:
        return (self._light(), self._distance(), self._place(), self._speed(fps))

    @staticmethod
    def good(checks: tuple[Check, ...]) -> bool:
        return bool(checks) and all(check.state == "ok" for check in checks)

    def _middle(self, index: int) -> float:
        return float(np.median([seen[index] for seen in self._seen]))

    def _light(self) -> Check:
        def say(state: str, text: str) -> Check:
            return Check("light", "Luz", state, text)

        if not self._scene:
            return say("wait", "Esperando a imagem")
        scene = float(np.median([value for _, value in self._scene]))
        if len(self._seen) < ENOUGH:
            if scene < DARK:
                return say("warn", "Está escuro: acenda uma luz")
            return say("wait", "Mostre a mão aberta")
        hand = self._middle(2)
        if hand < DARK:
            return say("warn", "Está escuro: acenda uma luz")
        if scene - hand > BACKLIT:
            return say("warn", "A luz está atrás de você: vire-se ou feche a cortina")
        if hand < DIM:
            return say("warn", "Pouca luz: uma luz na sua frente ajuda")
        return say("ok", "Boa")

    def _distance(self) -> Check:
        def say(state: str, text: str) -> Check:
            return Check("distance", "Distância", state, text)

        if len(self._seen) < ENOUGH:
            return say("wait", "Mostre a mão aberta")
        scale = self._middle(1)
        if scale < FAR:
            return say("warn", "Longe demais: aproxime o celular")
        if scale > CLOSE:
            return say("warn", "Perto demais: afaste o celular")
        return say("ok", "Boa")

    def _place(self) -> Check:
        def say(state: str, text: str) -> Check:
            return Check("place", "Enquadramento", state, text)

        if len(self._seen) < ENOUGH:
            return say("wait", "Deixe a mão onde vai usá-la")
        x, y = (float(np.median([seen[3][i] for seen in self._seen])) for i in (0, 1))
        cut = sum(seen[4] for seen in self._seen) > len(self._seen) / 2
        # O celular olha para você: virá-lo para o lado da mão traz a mão ao centro
        if x < OFF_SIDE:
            return say("warn", "Vire o celular um pouco para a sua esquerda")
        if x > 1 - OFF_SIDE:
            return say("warn", "Vire o celular um pouco para a sua direita")
        if y > OFF_LOW:
            return say("warn", "Incline o celular um pouco para baixo")
        if y < OFF_HIGH:
            return say("warn", "Incline o celular um pouco para cima")
        if cut:
            return say("warn", "A mão está cortada: afaste o celular")
        return say("ok", "Mão no lugar certo")

    @staticmethod
    def _speed(fps: float) -> Check:
        if not fps:
            return Check("speed", "Fluidez", "wait", "Medindo")
        if fps < SLOW:
            text = f"{fps:.0f} quadros/s: mais luz ou Wi-Fi melhor ajudam"
            return Check("speed", "Fluidez", "warn", text)
        return Check("speed", "Fluidez", "ok", f"{fps:.0f} quadros/s")
