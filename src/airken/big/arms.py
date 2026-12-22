"""Gestos do braço inteiro: varrer com um, levar com os dois, lançar para cima e puxar para baixo.

A mão rápida borra e some da imagem; o pulso, visto pelo modelo do corpo, continua lá. Medidas em
larguras de ombro, a partir do ombro: valem perto ou longe do celular.
"""

from __future__ import annotations

import math
from collections import deque
from typing import Literal

import numpy as np

from airken.big.hands import Seen
from airken.types import BodyFrame

Way = Literal["", "left", "right", "both-left", "both-right"]

SHOULDERS = (11, 12)
ARMS = ((11, 13, 15), (12, 14, 16))  # ombro, cotovelo e pulso
VISIBLE = 0.7

STROKE, STROKE_SECONDS = 0.38, 0.30  # quanto o pulso anda, e em quanto tempo
TOGETHER = 0.30  # com os dois braços cada um pode andar menos
LEVEL = (-0.75, 0.40)  # altura do pulso: abaixo disso a mão está na mesa ou no colo
FLAT = 1.3  # quantas vezes mais para o lado do que para cima
BACK = 0.9  # s em que o movimento contrário é só a volta
AGAIN = 0.35
SURE, RISEN = 0.18, 0.33  # s até confirmar, e quanto o pulso pode subir ou descer até lá


class Sweep:
    """Repetir para o mesmo lado repete a ação; a volta no meio não conta."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._trails: tuple[deque, deque] = (deque(), deque())
        self._t = self._fired = -math.inf
        self._way = 0
        self._going: tuple[Way, float, int, float] | None = None  # lado, quando, braço e altura

    def update(self, body: BodyFrame | None) -> Way:
        """``body`` pode repetir a última leitura."""
        if body is None or body.t <= self._t:
            return ""
        self._t = t = body.t
        p = body.pose
        if p is None or min(p[i, 2] for i in SHOULDERS) < VISIBLE:
            self._clear()
            return ""
        size = np.array((body.aspect, 1.0))
        wide = max(float(np.linalg.norm((p[11, :2] - p[12, :2]) * size)), 1e-3)
        went, high, levels = [], [], []
        for trail, (shoulder, _, wrist) in zip(self._trails, ARMS, strict=True):
            x, y = (p[wrist, :2] - p[shoulder, :2]) * size / wide
            high.append(p[wrist, 2] >= VISIBLE and y < LEVEL[1])
            levels.append(float(y))
            if p[wrist, 2] < VISIBLE or not LEVEL[0] < y < LEVEL[1]:
                trail.clear()
                went.append(0.0)
                continue
            trail.append((t, float(x), float(y)))
            while trail[0][0] < t - STROKE_SECONDS:
                trail.popleft()
            _, x0, y0 = max(trail, key=lambda q: abs(x - q[1]))
            straight = abs(x - x0) > FLAT * abs(y - y0)
            went.append(float(x) - x0 if straight else 0.0)
        both = went[0] * went[1] > 0 and min(map(abs, went)) >= TOGETHER
        carrying = self._going is not None and self._going[0].startswith("both")
        if all(high) and not both and not carrying:
            self._going = None  # as duas mãos no ar sem ir para o mesmo lado: é outro gesto
            return ""
        if self._going is not None:
            way, since, arm, height = self._going
            if t - since < SURE:
                return ""
            self._going = None
            # Acabou bem mais alto ou mais baixo: a mão ia para lá, não para o lado
            return way if abs(levels[arm] - height) < RISEN else ""
        arm = 0 if abs(went[0]) > abs(went[1]) else 1
        if not both and abs(went[arm]) < STROKE:
            return ""
        way = 1 if went[arm] > 0 else -1
        since, height = t - self._fired, self._trails[arm][0][2]
        self._clear()
        if way == -self._way and since < BACK:
            self._fired = t - AGAIN  # voltou: já pode ir de novo
            return ""
        if since < AGAIN:
            return ""
        self._fired, self._way = t, way
        side = "right" if way > 0 else "left"
        self._going = (f"both-{side}" if both else side, t, arm, height)  # type: ignore[assignment]
        return ""

    def _clear(self) -> None:
        for trail in self._trails:
            trail.clear()


# --- uma mão: lançar e puxar ---

CLOSED, OPENED = 0.60, 0.80  # abertura da mão
RISE, DROP = 0.08, 0.12  # m
WITHIN = 0.80  # s entre uma ponta e a outra
KEPT = 0.12  # s na primeira pose
HOLD = 0.06
ALONE = 1.0  # s sem a outra mão


class Throw:
    """Mão fechada que sobe e se abre; mão aberta que desce e se fecha."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        # Por pose: começo, fim e altura
        self._poses: dict[str, tuple[float, float, float]] = {}
        self._pair = self._quiet = -math.inf
        self._since: tuple[str, float] | None = None
        self.busy = False  # a mão ainda está fechada depois de puxar: não é para agarrar nada

    def update(self, t: float, seen: list[Seen]) -> Literal["", "up", "down"]:
        if len(seen) != 1:
            if len(seen) > 1:
                self._pair = t
                self._poses.clear()
                self.busy = False
            return ""
        hand = seen[0]
        pose = ""
        if hand.f.openness < CLOSED:
            pose = "closed"
        elif hand.flat(True) and hand.f.openness > OPENED:
            pose = "open"
        if pose != "closed":
            self.busy = False
        if not pose:
            return ""
        other = self._poses.get("open" if pose == "closed" else "closed")
        way = ""
        if other is not None and t - other[1] <= WITHIN and other[1] - other[0] >= KEPT:
            moved = (other[2] - hand.y) / hand.f.scale
            if pose == "open" and moved > RISE:
                way = "up"
            elif pose == "closed" and moved < -DROP:
                way = "down"
        if not way:
            self._since = None
            first, last, _ = self._poses.get(pose, (t, -math.inf, 0.0))
            self._poses[pose] = (first if t - last < 0.2 else t, t, hand.y)
            return ""
        if self._since is None or self._since[0] != way:
            self._since = way, t
        if t - self._since[1] < HOLD - 1e-6 or t < self._quiet or t - self._pair < ALONE:
            return ""
        self._poses.clear()
        self._since, self._quiet, self.busy = None, t + 0.5, way == "down"
        return way  # type: ignore[return-value]
