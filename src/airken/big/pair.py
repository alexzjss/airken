"""O que as duas mãos dizem juntas, sem cursor.

- palmas que se afastam abrem todas as janelas no ar; que se juntam, guardam;
- indicador e polegar das duas mãos formam uma moldura: parada, captura aquela parte da tela;
- com uma janela no punho, fechar a outra mão pega a janela de trás e divide a tela;
- a ponta do indicador chegando perto da palma aberta da outra mão mostra um menu nos dedos dela.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

from airken.big.burst import Burst
from airken.big.hands import Seen, gap, raised
from airken.types import Command, Hand, Mode, Split, Target

LOST = 0.2  # s
SAME_PERSON = 1.8

# Palmas: m entre as mãos no começo e quanto elas precisam andar
NEAR, FAR, WITHIN = 0.24, 0.15, 1.0
JOINED = 0.24
PALMS_AGAIN = 1.5
AGAIN = 0.45  # fechar e abrir de novo já é outro pedido

# Moldura
FRAMED = 0.25  # s de pose até a prévia aparecer
STEADY, KEEP = 0.014, 0.8  # m que os cantos podem andar; s parada até capturar
WIDE = 0.50  # m de mão que valem a largura da tela
TAU = 0.12
SMALL = 0.04  # telas; menos que isso não é um pedaço da tela
FRAME_AGAIN = 1.5

# Dividir
HELD, SPLIT_APART = 0.8, 0.18  # s de janela no punho; antes disso são dois punhos juntos
SPLIT_TRAVEL = 0.35  # m das duas mãos para mudar a divisão toda
SPLIT_LIMITS, SPLIT_STEP = (0.25, 0.75), 0.01

# Menu nos dedos
TOUCH_IN, TOUCH_OUT = 0.055, 0.085  # m da ponta do indicador à ponta mais próxima
TOUCH_AFTER, TOUCH_LEAVE = 0.30, 0.35  # s
POINTS, CURLED = 0.80, 0.60  # indicador esticado e os outros três recolhidos
SWITCH = 0.006  # m a menos para trocar de dedo
TAP_ON, TAP_OFF = 0.36, 0.55  # palmas entre polegar e indicador
TIPS = (4, 8, 12, 16, 20)


@dataclass(frozen=True, slots=True)
class PairOutput:
    commands: tuple[Command, ...] = ()
    capture: bool = False
    event: str = ""  # spread, gather, shot ou tap
    thrown: bool = False  # de mãos fechadas para abertas, ou o contrário
    frame: Target | None = None  # a moldura, em telas
    progress: float = 0.0
    finger: int = -1  # dedo da palma sob o indicador; -1 = sem menu
    flip: bool = False  # na imagem, o polegar dessa palma está à direita


class Pair:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._burst = Burst()
        self._palms: deque[tuple[float, float]] = deque()
        self._quiet = -math.inf
        self._framed: float | None = None
        self._frame_t = -math.inf
        self._corners: np.ndarray | None = None
        self._still: tuple[float, np.ndarray] | None = None
        self._grabbing: float | None = None
        self._was_open = -math.inf
        self._split: tuple[float, bool, float] | None = None  # meio em m, lado da frente, enviado
        self._split_t = -math.inf
        self._near: float | None = None
        self._near_t = -math.inf
        self._finger = -1
        self._open_pinch = self._flip = False

    def update(
        self,
        t: float,
        seen: list[Seen],
        mode: Mode,
        helper: Hand | None,
        aspect: float,
        screen: float,
        menu: bool = True,
    ) -> PairOutput:
        """``aspect`` da imagem e ``screen`` da tela; ``helper`` é a mão de apoio."""
        self._grabbing = (self._grabbing or t) if mode is Mode.GRABBING else None
        two = seen if len(seen) == 2 and _together(*seen) else None
        # Com uma janela no punho, fechar e abrir as mãos é outra conversa
        event = self._burst.update(t, seen) if mode is not Mode.GRABBING else ""
        if event and t >= self._quiet:
            self._palms.clear()
            self._quiet = t + AGAIN
            return PairOutput(capture=True, event=event, thrown=True)
        return (
            self._dividing(t, two, helper)
            or self._framing(t, two, aspect, screen)
            or (self._touching(t, two, helper, mode) if menu else None)
            or self._spreading(t, two)
            or PairOutput()
        )

    # --- palmas ---

    def _spreading(self, t: float, two: list[Seen] | None) -> PairOutput | None:
        trail = self._palms
        if two is None or not all(s.flat(True) and raised(s) for s in two):
            if trail and t - trail[-1][0] > LOST:
                trail.clear()
            return None
        now = gap(*two)
        trail.append((t, now))
        while trail[0][0] < t - WITHIN:
            trail.popleft()
        if t < self._quiet or len(trail) < 5:
            return None
        gaps = [g for _, g in trail]
        event = ""
        if min(gaps) < NEAR and now > min(gaps) + FAR and gaps.index(min(gaps)) < len(gaps) - 3:
            event = "spread"
        elif now < JOINED and max(gaps) > now + FAR:
            event = "gather"
        if not event:
            return None
        trail.clear()
        self._quiet = t + PALMS_AGAIN
        return PairOutput(capture=True, event=event)

    # --- moldura ---

    def _framing(
        self, t: float, two: list[Seen] | None, aspect: float, screen: float
    ) -> PairOutput | None:
        if two is None or t < self._quiet or not all(_corner(s) for s in two):
            if t - self._frame_t > LOST:
                self._framed = self._corners = self._still = None
                return None
            return PairOutput(capture=self._corners is not None)
        dt, self._frame_t = min(max(t - self._frame_t, 0.0), 0.1), t
        self._framed = self._framed if self._framed is not None else t
        if t - self._framed < FRAMED:
            return PairOutput()
        points = np.concatenate([np.asarray(s.hand.points, float)[[4, 8], :2] for s in two])
        scale = math.sqrt(two[0].f.scale * two[1].f.scale)
        wide = min(WIDE, 0.85 * aspect / scale)
        places = (points - 0.5) * (aspect, 1.0) / scale / wide * (1.0, screen) + 0.5
        raw = np.clip(np.concatenate([places.min(axis=0), places.max(axis=0)]), 0.0, 1.0)
        if self._corners is None:
            self._corners = raw
        self._corners = self._corners + (1 - math.exp(-dt / TAU)) * (raw - self._corners)
        corners = self._corners
        size = min(corners[2] - corners[0], corners[3] - corners[1])
        since, start = self._still or (t, corners)
        if size < SMALL or np.abs(corners - start).max() * wide > STEADY:
            since, start = t, corners
        self._still = since, start
        frame = Target(*(float(v) for v in corners), kind="shot")
        if t - since < KEEP:
            return PairOutput(capture=True, frame=frame, progress=(t - since) / KEEP)
        self._framed = self._corners = self._still = None
        self._quiet = t + FRAME_AGAIN
        return PairOutput(capture=True, event="shot", frame=frame)

    # --- dividir ---

    def _dividing(self, t: float, two: list[Seen] | None, helper: Hand | None) -> PairOutput | None:
        fists = two is not None and all(s.f.openness < 0.45 for s in two)
        if self._split is None:
            other = next((s for s in two or () if s.hand is helper), None)
            held = self._grabbing is not None and t - self._grabbing >= HELD
            if held and other is not None and other.f.openness > 0.6:
                self._was_open = t  # fecha depois da primeira: senão são dois punhos juntos
            if not (held and fists and other) or t - self._was_open > 1.5:
                return None
            if gap(*two) < SPLIT_APART:
                return None
            mine = two[0] if two[1] is other else two[1]
            left = mine.x < other.x
            self._split, self._split_t = (_middle(two), left, 0.5), t
            return PairOutput((Split(0.5, left),), capture=True)
        middle, left, sent = self._split
        if not fists:
            if t - self._split_t <= LOST:
                return PairOutput(capture=True)
            self._split = None
            return PairOutput((Split(sent, left, done=True),), capture=True)
        self._split_t = t
        share = 0.5 + (_middle(two) - middle) / SPLIT_TRAVEL
        share = min(max(share, SPLIT_LIMITS[0]), SPLIT_LIMITS[1])
        if abs(share - sent) < SPLIT_STEP:
            return PairOutput(capture=True)
        self._split = (middle, left, share)
        return PairOutput((Split(share, left),), capture=True)

    # --- menu nos dedos ---

    def _touching(
        self, t: float, two: list[Seen] | None, helper: Hand | None, mode: Mode
    ) -> PairOutput | None:
        palm = next((s for s in two or () if s.hand is helper), None)
        shown = self._finger >= 0
        if palm is None or not palm.flat(True) or palm.f.upright < 0.3:
            return self._leave(t)
        if not shown and mode is not Mode.POINTING:
            return self._leave(t)
        hand = two[0] if two[1] is palm else two[1]
        scale = math.sqrt(hand.f.scale * palm.f.scale)
        if not shown and not _points(hand):
            return self._leave(t)  # duas mãos abertas perto uma da outra não pedem menu
        ratio = hand.x / max(hand.f.anchor[0], 1e-6)  # a proporção da imagem
        tips = np.asarray(palm.hand.points, float)[list(TIPS), :2] * (ratio, 1.0)
        tip = np.asarray(hand.hand.points, float)[8, :2] * (ratio, 1.0)
        away = np.linalg.norm(tips - tip, axis=1) / scale
        found = int(away.argmin())
        if away[found] > (TOUCH_OUT if shown else TOUCH_IN):
            return self._leave(t)
        self._near_t = t
        self._near = self._near if self._near is not None else t
        if not shown:
            if t - self._near < TOUCH_AFTER:
                return None
            self._finger, self._open_pinch = found, False
        self._flip = bool(tips[0][0] > tips[4][0])
        pinch = hand.f.pinch_index
        if pinch > TAP_OFF:
            self._open_pinch = True
            if away[found] < away[self._finger] - SWITCH:
                self._finger = found
        elif pinch < TAP_ON and self._open_pinch:
            finger, self._finger, self._near = self._finger, -1, None
            return PairOutput(capture=True, event="tap", finger=finger)
        return PairOutput(capture=True, finger=self._finger, flip=self._flip)

    def _leave(self, t: float) -> PairOutput | None:
        if self._finger >= 0 and t - self._near_t <= TOUCH_LEAVE:
            return PairOutput(capture=True, finger=self._finger, flip=self._flip)
        self._finger, self._near = -1, None
        return None


def _together(a: Seen, b: Seen) -> bool:
    return 1 / SAME_PERSON < a.f.scale / b.f.scale < SAME_PERSON


def _middle(two: list[Seen]) -> float:
    return (two[0].x + two[1].x) / 2 / math.sqrt(two[0].f.scale * two[1].f.scale)


def _corner(s: Seen) -> bool:
    """Um L: indicador esticado, polegar longe dele e os outros três dobrados."""
    index, *others = s.f.fingers
    return index > 0.70 and max(others) < 0.45 and s.f.pinch_index > 0.70


def _points(hand: Seen) -> bool:
    index, *others = hand.f.fingers
    return index > POINTS and sum(others) / len(others) < CURLED
