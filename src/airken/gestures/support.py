"""Mão de apoio: uma mão segura uma pose e muda o que a outra faz.

- aberta: a pinça da outra move a janela sob o cursor, de qualquer ponto dela;
- fechada (depois de vista aberta): a outra seleciona texto, sem pinçar;
- dois dedos: subir e descer a outra dá zoom.

O motor continua sem saber de nada: aqui só se traduz o que saiu dele.
"""

from __future__ import annotations

import math
from dataclasses import replace

from airken.gestures.features import HandFeatures, extract
from airken.types import (
    ButtonDown,
    ButtonUp,
    Command,
    EngineOutput,
    GrabEnd,
    GrabMove,
    GrabStart,
    Hand,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    Zoom,
)

APART, SAME_PERSON = 0.12, 1.8  # m entre as mãos; razão de tamanho aparente
SURE, LEAVE, LOST = 0.18, 0.12, 0.25  # s
OPENED = 2.0  # s; quem fecha a mão de apoio de propósito acabou de mostrá-la aberta
SELECT_FROM = 0.008  # alturas de tela; antes disso não houve seleção, só a pose
ZOOM_STEP, ZOOM_DEAD = 0.018, 0.012  # m por clique de zoom; m até começar
LABELS = {"open": "Mover janela", "fist": "Selecionar", "two": "Zoom"}


class Support:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.pose = ""
        self.hand: Hand | None = None  # a de apoio, neste quadro
        self.back_to: tuple[float, float] | None = None  # o motor deve seguir deste ponto
        self._raw, self._raw_t = "", 0.0
        self._seen = self._opened = -math.inf
        self._doing = ""
        self._from = self._cursor = (0.5, 0.5)
        self._height = self._zoomed = 0.0
        self._mute = False  # a mão que age ainda segura algo que não foi repassado

    @property
    def label(self) -> str:
        return LABELS.get(self.pose, "")

    @property
    def busy(self) -> bool:
        return self._doing != ""

    # --- qual pose ---

    def update(self, frame: HandFrame, active: tuple[float, float, float] | None) -> None:
        """``active``: centro da mão que controla, em alturas de imagem, e a escala dela."""
        t, self.hand = frame.t, None
        raw = ""
        if active is not None and (found := self._other(frame, active)) is not None:
            self.hand, f = found
            self._seen = t
            raw = self._read(f, t)
        elif t - self._seen <= LOST:
            return  # some por um ou dois quadros o tempo todo
        if raw != self._raw:
            self._raw, self._raw_t = raw, t
        if raw != self.pose and t - self._raw_t >= (SURE if raw else LEAVE):
            self.pose = raw

    @staticmethod
    def _other(frame: HandFrame, active) -> tuple[Hand, HandFeatures] | None:
        x, y, scale = active
        best, far = None, APART
        for hand in frame.hands:
            f = extract(hand, frame.aspect)
            if f is None or not 1 / SAME_PERSON < f.scale / scale < SAME_PERSON:
                continue
            away = math.hypot(f.anchor[0] * frame.aspect - x, f.anchor[1] - y) / scale
            if away > far:
                best, far = (hand, f), away
        return best

    def _read(self, f: HandFeatures, t: float) -> str:
        keep = self.pose
        index, middle, ring, pinky = f.fingers
        if min(f.fingers) > (0.60 if keep == "open" else 0.72) and f.upright > 0.3:
            self._opened = t
            return "open"
        if f.openness < (0.45 if keep == "fist" else 0.30):
            return "fist" if keep == "fist" or t - self._opened < OPENED else ""
        slack = 0.12 if keep == "two" else 0.0
        if min(index, middle) > 0.65 - slack and max(ring, pinky) < 0.45 + slack:
            return "two" if f.upright > 0.3 else ""
        return ""

    # --- o que a outra mão passa a fazer ---

    def map(self, output: EngineOutput, height: float) -> EngineOutput:
        """``height``: altura da mão que controla, em metros, para baixo."""
        state = output.state
        self._cursor = state.cursor or self._cursor
        out: list[Command] = []
        if any(isinstance(c, ReleaseAll) for c in output.commands):
            self._doing, self._mute = "", False
            return output
        pointing = state.mode is Mode.POINTING
        if self._doing in ("select", "selecting") and self.pose != "fist":
            if self._doing == "selecting":
                out.append(ButtonUp(*self._cursor))
            self._stop(pointing)
        elif self._doing == "zoom" and self.pose != "two":
            self.back_to = self._from
            out.append(MoveTo(*self._from, exact=True))
            self._stop(pointing)
            return EngineOutput(replace(state, cursor=self._from), tuple(out))
        elif not self._doing and pointing and self.pose in ("fist", "two"):
            self._doing = "select" if self.pose == "fist" else "zoom"
            self._from, self._height, self._zoomed = self._cursor, height, 0.0

        if self._doing == "zoom":
            return EngineOutput(
                replace(state, mode=Mode.SCROLLING, cursor=self._from), self._zoom(height)
            )
        for command in output.commands:
            self._take(command, out)
        mode = {"move": Mode.GRABBING, "selecting": Mode.PINCHING}.get(self._doing, state.mode)
        return EngineOutput(replace(state, mode=mode), tuple(out))

    def _stop(self, pointing: bool) -> None:
        self._doing, self._mute = "", not pointing

    def _zoom(self, height: float) -> tuple[Command, ...]:
        moved = self._height - height
        moved = math.copysign(max(abs(moved) - ZOOM_DEAD, 0.0), moved) / ZOOM_STEP
        amount, self._zoomed = moved - self._zoomed, moved
        return (Zoom(amount),) if abs(amount) > 1e-3 else ()

    def _take(self, command: Command, out: list[Command]) -> None:
        if self._mute:
            # Solta o que ficou preso: só volta a valer quando a mão aponta de novo
            if isinstance(command, MoveTo):
                self._mute = False
            else:
                return
        if self._doing in ("select", "selecting"):
            if isinstance(command, MoveTo):
                self._select(command, out)
            return
        match command:
            case ButtonDown(x, y, "left") if self.pose == "open":
                self._doing = "move"
                out.append(GrabStart(x, y))
            case MoveTo(x, y) if self._doing == "move":
                out.append(GrabMove(x, y))
            case ButtonUp(x, y, "left") if self._doing == "move":
                self._doing = ""
                out.append(GrabEnd(x, y))
            case _:
                out.append(command)

    def _select(self, move: MoveTo, out: list[Command]) -> None:
        if self._doing == "select":
            if math.dist((move.x, move.y), self._from) < SELECT_FROM:
                return
            self._doing = "selecting"
            out.append(ButtonDown(*self._from, plain=True))
        out.append(move)
