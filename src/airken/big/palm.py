"""Palma aberta: varrer troca de janela, segurar toca ou pausa.

A varredura só vale partindo de uma palma parada e terminando em uma palma parada. É isso que
separa o gesto de levantar a mão, baixá-la, voltar ao centro ou lançar uma janela.
"""

from __future__ import annotations

import math
from collections import deque

from airken.big.hands import Seen
from airken.types import Action, Mode

FREE = (Mode.IDLE, Mode.ARMING, Mode.POINTING)
BUSY_TAIL = 0.5  # após soltar janela, clique ou rolagem
LOST = 0.15
JUMP = 0.30  # m; além disto é outra mão

STEADY_SPEED = 0.25  # m/s
STEADY, STEADY_IDLE = 0.12, 0.25  # s
PRIMED = 0.25  # s entre a palma parada e a arrancada
START_SPEED, PEAK_SPEED = 0.50, 0.90
FLAT_MEAN = 0.79  # extensão média do dedo mais dobrado; a mão relaxada que aponta fica em ~0,75
STOP_RATIO = 0.40
MIN_DISTANCE, MAX_DISTANCE, MAX_DOWN = 0.14, 0.60, 0.35  # m
MAX_STROKE = 0.70
STRAIGHT = 0.85
AXIS_X, AXIS_Y = 1.7, 2.2
CONFIRM = 0.12  # s parada no fim: baixar a mão e acenar não param
REFRACTORY = 0.60
RETURN_BLOCK = 1.5
SETTLED = 0.3  # s parada: a mão ficou por ali

HOLD = 1.0
HOLD_SETTLE = 0.6
HOLD_DRIFT = 0.025  # m
POINTING_BEFORE = 1.0
RELEASE = 0.25


class PalmGestures:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._free_at = -math.inf
        self.travel = 0.0  # m da última varredura
        self._pointing: float | None = None
        self._return: tuple[float, float, float, float, float] | None = None
        self._drop()

    def _drop(self) -> None:
        self._trail: deque[tuple[float, float, float]] = deque(maxlen=16)
        self._scale = 0.0
        self._vote = 0.0  # rótulo esquerda/direita acumulado, porque o MediaPipe oscila
        self._steady: float | None = None
        self._home: tuple[float, float, float] | None = None  # t, x, y da última palma parada
        self._stroke: tuple[float, float, bool] | None = None  # início, pico, partiu de IDLE
        self._path = 0.0
        self._flat: list[float] = []
        self._bad: float | None = None
        self._pending: tuple[Action, float, float, float] | None = None
        self._open = False
        self._open_t = self._still_t = 0.0
        self._still = (0.0, 0.0)
        self._not_open: float | None = None
        self._hold = False
        self._fired: float | None = None  # última varredura, até a mão voltar

    def update(
        self, t: float, seen: list[Seen], mode: Mode, blocked: bool
    ) -> tuple[Action | None, bool, str]:
        """Ação, se o quadro pertence à varredura, e o texto de acompanhamento."""
        if mode is not Mode.POINTING:
            self._pointing = None
        elif self._pointing is None:
            self._pointing = t
        if mode not in FREE or blocked:
            self._free_at = max(self._free_at, t + BUSY_TAIL)
            self._home = self._stroke = self._pending = None
            self._hold = False
        if len(seen) > 1 and all(s.flat() for s in seen[:2]):  # conversa com as duas mãos
            self._drop()
            return None, False, ""

        hand = self._follow(t, seen)
        if hand is None:
            if self._trail and t - self._trail[-1][0] <= LOST:
                return None, self._stroke is not None, ""
            action = self._left_frame(t)
            self._drop()
            return action, False, ""

        aligned = hand.facing * (1 if self._vote >= 0 else -1)
        strict = hand.flat() and aligned > 0.60
        if self._stroke is None:
            action = self._wait(t, hand, strict, mode)
        else:
            action = self._sweep(t, hand, aligned)
        label = ""
        if action is None:
            action, label = self._press(t, hand, strict, aligned, mode)
        busy = self._stroke is not None or self._pending is not None
        return action, busy or self._coming_back(t, hand), label

    def busy(self) -> None:
        """A palma está servindo a outra coisa: ficar parada não é pedido de tocar."""
        self._hold = False

    @property
    def since(self) -> float | None:
        """Quando a palma arrancou, durante uma varredura."""
        # A velocidade é medida numa janela: a mão saiu um pouco antes de ela acusar
        return self._stroke[0] - 0.1 if self._stroke else None

    @property
    def ahead(self) -> Action | None:
        """O que a varredura em curso faria se parasse aqui. Voltar a mão desiste."""
        if self._pending is not None:
            return self._pending[0]
        if self._stroke is None or self._home is None or not self._trail:
            return None
        _, x0, y0 = self._home
        _, x1, y1 = self._trail[-1]
        dx, dy = (x1 - x0) / self._scale, (y1 - y0) / self._scale
        if math.hypot(dx, dy) < 0.6 * MIN_DISTANCE:
            return None
        if abs(dx) > AXIS_X * abs(dy):
            return Action.NEXT_WINDOW if dx > 0 else Action.PREV_WINDOW
        if abs(dy) > AXIS_Y * abs(dx):
            return Action.TASK_VIEW if dy < 0 else Action.SHOW_DESKTOP
        return None

    def _coming_back(self, t: float, hand: Seen) -> bool:
        """Depois de varrer, a mão volta aberta; essa volta também não é do cursor."""
        if self._fired is None or not hand.flat(True) or t - self._fired > RETURN_BLOCK:
            self._fired = None
        elif self._steady is not None:
            # Parada perto de onde saiu, a volta acabou; no outro extremo, pode ainda vir
            if t - self._steady >= (0.1 if self._return is None else SETTLED):
                self._fired = None
        return self._fired is not None

    def _follow(self, t: float, seen: list[Seen]) -> Seen | None:
        if not seen:
            return None
        if self._trail:
            last, x, y = self._trail[-1]
            hand = min(seen, key=lambda s: math.hypot(s.x - x, s.y - y))
            if math.hypot(hand.x - x, hand.y - y) / self._scale > JUMP or t - last > LOST:
                self._drop()
        else:
            hand = max(seen, key=lambda s: s.hand.score)
        scale = hand.f.scale
        self._scale = scale if not self._scale else self._scale + 0.15 * (scale - self._scale)
        sign = 1.0 if hand.hand.side == "right" else -1.0
        self._vote += 0.1 * (sign - self._vote) if self._trail else sign
        self._trail.append((t, hand.x, hand.y))
        return hand

    def _speed(self) -> float:
        t, x, y = self._trail[-1]
        old = next((p for p in self._trail if t - p[0] <= 0.09), self._trail[-1])
        if t - old[0] < 1e-3:
            return math.inf  # acabou de aparecer: ainda não se sabe se está parada
        return math.hypot(x - old[1], y - old[2]) / self._scale / (t - old[0])

    def _wait(self, t: float, hand: Seen, strict: bool, mode: Mode) -> Action | None:
        if self._pending is not None:
            action, since, x, y = self._pending
            if not hand.flat(True) or math.hypot(hand.x - x, hand.y - y) / self._scale > 0.05:
                self._pending = None
            elif t - since >= CONFIRM:
                return self._fire(t, action)
            return None

        if self._return is not None:
            since, x0, y0, x1, y1 = self._return
            full = math.hypot(x1 - x0, y1 - y0)
            if t - since > RETURN_BLOCK or math.hypot(hand.x - x0, hand.y - y0) < 0.35 * full:
                self._return = None

        speed = self._speed()
        if strict and speed < STEADY_SPEED:
            self._steady = self._steady if self._steady is not None else t
            if t - self._steady >= (STEADY_IDLE if mode is Mode.IDLE else STEADY):
                self._home = (t, hand.x, hand.y)
            return None
        self._steady = None
        home = self._home
        if home is None or t < self._free_at:
            return None
        if t - home[0] > PRIMED:
            self._home = None
        elif START_SPEED < speed < math.inf:
            self._stroke = (home[0], speed, mode is Mode.IDLE)
            self._path = math.hypot(hand.x - home[1], hand.y - home[2])
            self._bad = None
            self._flat = [min(hand.f.fingers)]
            self._hold = False  # a palma parada no fim da varredura não é "segurar"
        return None

    def _sweep(self, t: float, hand: Seen, aligned: float) -> Action | None:
        assert self._stroke is not None
        start, peak, idle = self._stroke
        _, x, y = self._trail[-2]
        self._path += math.hypot(hand.x - x, hand.y - y)
        self._flat.append(min(hand.f.fingers))
        speed = self._speed()
        self._stroke = (start, max(peak, speed), idle)
        # O borrão do movimento dobra dedos por um ou dois quadros; punho de verdade persiste.
        if min(hand.f.fingers) > 0.40 and aligned > 0.20:
            self._bad = None
        elif self._bad is None:
            self._bad = t
        if t - start > MAX_STROKE or (self._bad is not None and t - self._bad > 0.08):
            self._stroke = self._home = None
            return None
        if speed > STOP_RATIO * peak:
            return None
        action = self._judge(t)
        self._stroke = self._home = self._steady = None
        if action is None or not hand.flat(True):
            return None
        if idle or action is Action.SHOW_DESKTOP:
            self._pending = (action, t, hand.x, hand.y)
            return None
        return self._fire(t, action)

    def _left_frame(self, t: float) -> Action | None:
        """Em retrato a imagem é estreita: a varredura lateral pode terminar fora dela."""
        if self._stroke is None or self._stroke[2] or self._home is None:
            return None
        action = self._judge(t)
        # Perto da base da imagem, é a mão sendo recolhida
        if action not in (Action.NEXT_WINDOW, Action.PREV_WINDOW) or self._trail[-1][2] > 0.80:
            return None
        return self._fire(t, action)

    def _judge(self, t: float) -> Action | None:
        assert self._stroke is not None and self._home is not None
        _, x0, y0 = self._home
        _, x1, y1 = self._trail[-1]
        dx, dy = (x1 - x0) / self._scale, (y1 - y0) / self._scale
        self.travel = distance = math.hypot(dx, dy)
        if self._return is not None:
            since, ax, ay, bx, by = self._return
            self._return = None
            if t - since <= RETURN_BLOCK and dx * (bx - ax) + dy * (by - ay) < 0:
                return None
        if (
            self._stroke[1] < PEAK_SPEED
            or sum(self._flat) / len(self._flat) < FLAT_MEAN
            or not MIN_DISTANCE <= distance <= MAX_DISTANCE
            or distance < STRAIGHT * self._path / self._scale
        ):
            return None
        if abs(dx) > AXIS_X * abs(dy):
            return Action.NEXT_WINDOW if dx > 0 else Action.PREV_WINDOW
        if abs(dy) > AXIS_Y * abs(dx):
            if dy < 0:
                return Action.TASK_VIEW
            if distance <= MAX_DOWN and y1 < 0.85:
                return Action.SHOW_DESKTOP
        return None

    def _fire(self, t: float, action: Action) -> Action:
        self._free_at = t + REFRACTORY
        self._fired = t
        self._pending = None
        _, x1, y1 = self._trail[-1]
        reach = 0.2 * self._scale
        sx, sy = {
            Action.NEXT_WINDOW: (1, 0),
            Action.PREV_WINDOW: (-1, 0),
            Action.TASK_VIEW: (0, -1),
        }.get(action, (0, 1))
        self._return = (t, x1 - sx * reach, y1 - sy * reach, x1, y1)
        return action

    def _press(
        self, t: float, hand: Seen, strict: bool, aligned: float, mode: Mode
    ) -> tuple[Action | None, str]:
        if not self._open:
            if strict:
                self._open, self._not_open = True, None
                self._open_t = self._still_t = t
                self._still = (hand.x, hand.y)
                since = self._pointing
                self._hold = since is not None and t - since >= POINTING_BEFORE
            return None, ""
        if hand.flat(True) and aligned > 0.40:
            self._not_open = None
        else:
            self._not_open = self._not_open if self._not_open is not None else t
            if t - self._not_open >= RELEASE:
                self._open = False
            return None, ""
        if not self._hold or mode is not Mode.POINTING or t < self._free_at:
            return None, ""
        moved = math.hypot(hand.x - self._still[0], hand.y - self._still[1]) / self._scale
        if moved > HOLD_DRIFT:
            self._still, self._still_t = (hand.x, hand.y), t
            self._hold = t - self._open_t < HOLD_SETTLE  # apontar com a mão aberta não conta
        held = t - self._still_t
        if self._hold and held >= HOLD:
            self._hold = False
            return Action.PLAY_PAUSE, ""
        return None, "Segure para tocar ou pausar" if self._hold and held > 0.5 else ""
