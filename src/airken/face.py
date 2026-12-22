"""O rosto como mouse: o cursor vai para onde ele aponta, e boca ou mão são o botão.

Medido em vídeo real, com o celular a um metro: o ângulo do rosto treme 0,1 a 0,2 grau, e a íris
tem uns 5 pixels. Por isso é o rosto que aponta. Distâncias em alturas de tela, ângulos em graus.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np

from airken.big.hands import Seen, raised
from airken.gestures.filters import OneEuroFilter
from airken.types import Face

Point = tuple[float, float]

GAIN = 0.068  # alturas por grau: ~26 graus de lado a lado, ~15 de cima a baixo
SLOW, HURRY = 0.40, 12.0  # parte do ganho ao mover devagar; graus/s no meio da curva
CATCH = (0.04, 0.16)  # por grau girado, quanto da diferença para o lugar apontado se desfaz
WAIT, STILL_FOR, STILL = 0.5, 0.5, 1.0  # s, s, graus: aprender onde é o meio da tela
PATIENT = 3.0  # s até aceitar um meio menos parado
AWAY = 0.50  # tão além da borda, a pessoa olha para outra coisa
STRAIN, STRAIN_FOR = 0.06, 0.6  # parado além da borda: o meio aprendido estava torto
GAP = 0.6  # s sem rosto
TRAIL = 0.6


class FacePointer:
    """``xy`` em frações da tela; ``None`` até saber onde é o meio."""

    def __init__(self) -> None:
        self.aspect, self.speed = 16 / 9, 1.0
        self.reset()

    def reset(self) -> None:
        self.xy: Point | None = None
        self.away = False
        self.turned = 0.0  # graus desde ``hold``
        self.t = -math.inf
        self._began: float | None = None
        self._first: deque[tuple[float, np.ndarray]] = deque(maxlen=60)
        self._middle: np.ndarray | None = None
        self._filter = OneEuroFilter(min_cutoff=0.9, beta=0.08, d_cutoff=3.0)
        self._now: np.ndarray | None = None
        self._rate = 0.0
        self._held: np.ndarray | None = None
        self._strained: float | None = None
        self._trail: deque[tuple[float, Point]] = deque()

    @property
    def ready(self) -> bool:
        return self._middle is not None

    def update(self, t: float, face: Face | None) -> Point | None:
        if face is None or t <= self.t:
            return self.xy
        raw = np.array([face.yaw, -face.pitch])  # para a direita e para baixo
        if t - self.t > GAP:
            self._filter.reset()
            self._now = None
        dt, self.t = min(t - self.t, GAP), t
        if self._middle is None:
            self._learn(t, raw)
            return self.xy
        before, self._now = self._now, self._filter(raw, t)
        if before is None:
            return self.xy
        step = self._now - before
        turn = float(np.linalg.norm(step))
        self._rate += (1 - math.exp(-dt / 0.07)) * (turn / max(dt, 1e-3) - self._rate)
        aim = np.array([self.aspect / 2, 0.5]) + (self._now - self._middle) * GAIN * self.speed
        self._edges(t, aim)
        if self._held is not None:
            self.turned = float(np.linalg.norm(self._now - self._held))
            return self.xy
        if self.away:
            return self.xy
        # Devagar o passo é curto, para acertar; depressa o cursor alcança o lugar apontado
        haste = self._rate**2 / (self._rate**2 + HURRY**2)
        spot = np.array(self.xy) * (self.aspect, 1.0)
        spot += step * GAIN * self.speed * (SLOW + (1 - SLOW) * haste)
        behind = aim - spot
        catch = CATCH[0] + (CATCH[1] - CATCH[0]) * max(
            haste, min(float(np.linalg.norm(behind)) / 0.6, 1.0)
        )
        spot += behind * (1 - math.exp(-turn * catch))
        x, y = spot / (self.aspect, 1.0)
        self.xy = min(max(float(x), 0.0), 1.0), min(max(float(y), 0.0), 1.0)
        self._trail.append((t, self.xy))
        while self._trail[0][0] < t - TRAIL:
            self._trail.popleft()
        return self.xy

    def _learn(self, t: float, raw: np.ndarray) -> None:
        """O meio da tela é para onde o rosto aponta parado, logo depois de ligar."""
        self._began = t if self._began is None else self._began
        if t - self._began < WAIT:
            return
        self._first.append((t, raw))
        late = np.array([r for when, r in self._first if when >= t - STILL_FOR])
        full = t - self._first[0][0] >= STILL_FOR * 0.9 and len(late) >= 5
        if full and (late.std(axis=0).max() < STILL or t - self._began > PATIENT):
            self._middle, self.xy = np.median(late, axis=0), (0.5, 0.5)

    def recenter(self) -> None:
        """Para onde o rosto aponta agora é o meio da tela."""
        if self._now is not None and self._middle is not None:
            self._middle, self.xy, self.away = self._now.copy(), (0.5, 0.5), False
            self._strained = None
            self.free()

    def _edges(self, t: float, aim: np.ndarray) -> None:
        inside = np.clip(aim, 0.0, (self.aspect, 1.0))
        over = float(np.linalg.norm(aim - inside))
        self.away = over > (AWAY * 0.7 if self.away else AWAY)
        if self.away or over < STRAIN or self._rate > 6.0:
            self._strained = None
        elif self._strained is None:
            self._strained = t
        elif t - self._strained > STRAIN_FOR:
            self._middle = self._middle + (aim - inside) / (GAIN * self.speed)
            self._strained = None

    # --- enquanto o botão está apertado ---

    def hold(self, back: float = 0.0) -> None:
        """Prende o cursor onde ele estava há ``back`` s: abrir a boca mexe um pouco o rosto."""
        if self._held is not None or self.xy is None or self._now is None:
            return
        past = [spot for when, spot in self._trail if when <= self.t - back]
        self.xy = past[-1] if past else self.xy
        self._held, self.turned = self._now, 0.0

    def free(self) -> None:
        self._held, self.turned = None, 0.0
        self._trail.clear()

    @property
    def held(self) -> bool:
        return self._held is not None


# --- o botão ---

SURE, CLEAR = 0.05, 0.02  # s; uma pinça funda e rápida pode durar só dois quadros
MOUTH_OFF = 0.6  # parte do limiar em que a boca volta a contar como fechada
READY, SHUT, WIDEST = 0.42, 0.30, 0.36  # polegar ao indicador, em palmas
OPENED, CURLED = 0.50, 0.32  # quanto a mão está aberta
LOST = 0.40  # s; fechada, a mão some da leitura com mais facilidade


class Mouth:
    """Boca aberta. ``level`` 0..1, para a tela mostrar quanto falta."""

    def __init__(self) -> None:
        self.need = 0.35
        self.reset()

    def reset(self) -> None:
        self.level, self.down = 0.0, False
        self.peak = 0.0
        self.lost = False  # sumiu no meio de um aperto: isso não é soltar
        self._armed, self._since = False, None

    def update(self, t: float, value: float | None) -> bool:
        if value is None:
            lost = self.down
            self.reset()
            self.lost = lost
            return False
        self.lost = False
        self.level = min(value / self.need, 1.0)
        if value < self.need * MOUTH_OFF:
            self.down, self._armed, self._since = False, True, None
        elif self.down:
            self.peak = max(self.peak, value)
        elif value >= self.need and self._armed:
            self._since = t if self._since is None else self._since
            if t - self._since >= SURE:
                self.down, self._armed, self.peak = True, False, value
        return self.down


class Hand:
    """A mão que se fecha, de qualquer jeito: juntar polegar e indicador ou fechar o punho.

    Só vale se ela estava aberta antes. O quanto basta juntar acompanha a abertura de cada mão.
    """

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.level, self.down, self.fist = 0.0, False, False
        self.lost = False
        self._t = -math.inf
        self._place: Point | None = None
        self._armed = False
        self._since: float | None = None
        self._gaps: deque[tuple[float, float]] = deque()

    def seen(self, t: float) -> bool:
        return t - self._t <= LOST

    def void(self) -> None:
        """Isto era outro gesto; só conta de novo depois de abrir."""
        self.down = self.fist = self._armed = False
        self._since = None

    def update(self, t: float, seen: Sequence[Seen]) -> bool:
        if not seen:
            if t - self._t > LOST:
                lost = self.down
                self.reset()
                self.lost = lost
            return self.down
        if t - self._t > LOST:
            self.reset()
        self.lost = False
        place = self._place
        one = (
            min(seen, key=lambda s: s.y)
            if place is None
            else min(seen, key=lambda s: math.dist((s.x, s.y), place))
        )
        self._t, self._place = t, (one.x, one.y)
        gap, openness = one.f.pinch_index, one.f.openness
        opened = gap > READY and openness > OPENED
        if opened:
            self._gaps.append((t, gap))
        while self._gaps and self._gaps[0][0] < t - 1.5:
            self._gaps.popleft()
        usual = max((g for _, g in self._gaps), default=READY)
        enough = min(max(0.42 * usual, SHUT), WIDEST)
        closed = gap < enough or openness < CURLED
        self.level = min(max((usual - gap) / max(usual - enough, 0.05), 0.0), 1.0)
        if self.down:
            if opened:
                self._since = t if self._since is None else self._since
                if t - self._since >= SURE:
                    self.void()
            else:
                self._since = None
                self.fist = self.fist or openness < CURLED
        elif opened:
            self._armed, self._since = self._armed or raised(one), None
        elif not closed:
            self._since = None
        elif self._armed:
            self._since = t if self._since is None else self._since
            deep = gap < max(0.6 * enough, 0.25 * usual)
            if t - self._since >= (CLEAR if deep else SURE):
                self.down, self.fist = True, openness < CURLED
                self._since = None
        return self.down


LONG = 0.80  # s parado: botão direito
DRAG = 3.0  # graus de rosto que transformam o aperto em arrasto
BACK = 0.12  # s


@dataclass(frozen=True, slots=True)
class Pressed:
    kind: Literal["", "down", "click", "right", "drag", "drop"] = ""
    window: bool = False  # em ``drag``: com o punho, leva a janela em vez do que há nela


class Button:
    """Um botão só: rápido clica, parado é o direito, virando o rosto arrasta."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.since: float | None = None
        self.dragging = False
        self.progress = 0.0  # 0..1 até o botão direito
        self._spent = False

    def void(self) -> None:
        self.since, self.dragging, self.progress = None, False, 0.0
        self._spent = True

    def update(self, t: float, down: bool, turned: float, fist: bool) -> Pressed:
        if not down:
            since, dragging, spent = self.since, self.dragging, self._spent
            self.reset()
            if dragging:
                return Pressed("drop")
            return Pressed("click" if since is not None and not spent else "")
        if self._spent or self.dragging:
            return Pressed()
        if self.since is None:
            self.since = t
            return Pressed("down")
        if turned > DRAG:
            self.dragging, self.progress = True, 0.0
            return Pressed("drag", fist)
        self.progress = min(max((t - self.since - 0.25) / (LONG - 0.25), 0.0), 1.0)
        if self.progress >= 1.0:
            self.void()
            return Pressed("right")
        return Pressed()


# Onde ficar parado pode clicar. Links e textos não: quem lê também fica parado
PRESSED = frozenset({"button", "tab", "menuitem", "checkbox", "radio", "splitbutton", "combobox"})
REST, REST_FROM = 0.02, 0.25  # alturas que o cursor ainda pode andar; s antes de contar


class Dwell:
    """Cursor parado num botão, para quem não quer usar nem boca nem mão."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.level = 0.0
        self._from: tuple[float, Point] | None = None
        self._done = False

    def update(self, t: float, xy: Point, known, aspect: float, seconds: float) -> bool:
        """``known``: os elementos da tela e se são opções de um menu nosso."""
        still = self._from
        if still is None or math.dist(
            (xy[0] * aspect, xy[1]), (still[1][0] * aspect, still[1][1])
        ) > (REST if not self._done else 2 * REST):
            self._from, self._done, self.level = (t, xy), False, 0.0
            return False
        items, menu = known
        inside = any(
            i.x0 <= xy[0] <= i.x1 and i.y0 <= xy[1] <= i.y1 and (menu or i.kind in PRESSED)
            for i in items
        )
        if self._done or not inside:
            self.level = 0.0
            return False
        self.level = min(max((t - still[0] - REST_FROM) / seconds, 0.0), 1.0)
        if self.level < 1.0:
            return False
        self._done, self.level = True, 0.0
        return True
