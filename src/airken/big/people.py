"""Mais de uma pessoa na imagem: o controle é de quem o ligou.

Não reconhece rostos. Liga cada mão ao corpo mais próximo dela e acompanha o corpo de quem
manda pela posição, quadro a quadro. Quando essa pessoa sai, a vez fica livre.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace

import numpy as np

from airken.gestures import features as ft
from airken.types import BodyFrame, Hand, HandFrame

SHOULDERS, WRISTS = (11, 12), (15, 16)
SURE = 0.5  # visibilidade
FRESH = 0.6  # s; corpo mais velho que isto não diz de quem é a mão
FOLLOW, FOLLOW_SPEED = 0.8, 2.0  # larguras de ombro entre leituras, e por segundo
REACH = 3.2  # larguras de ombro do peito até a mão: braço esticado, com folga
GONE = 4.0  # s sem ver quem manda até a vez ficar livre
PASS_SECONDS = 1.0  # as duas palmas abertas
PASS_GRACE = 0.2


class People:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.owner: np.ndarray | None = None  # o corpo de quem manda, na última leitura
        self.passing = 0.0  # 0..1, com as duas palmas à mostra
        self.passed = False  # o controle acabou de mudar de dono, neste quadro
        self._bodies: Sequence[np.ndarray] = ()
        self._t = self._body_t = -math.inf
        self._aspect = 1.0
        self._owner_t = -math.inf
        self._since: float | None = None
        self._palms_t = -math.inf
        self._spent = False  # uma troca por vez: só vale outra depois de baixar uma das palmas

    @property
    def head(self) -> tuple[float, float] | None:
        """Onde está a cabeça de quem manda, para o rosto lido ser o dessa pessoa."""
        if self.owner is None or self.owner[0, 2] < SURE:
            return None
        return float(self.owner[0, 0]), float(self.owner[0, 1])

    def update(
        self,
        hands: HandFrame,
        body: BodyFrame | None,
        acting: tuple[float, float, float] | None,
    ) -> tuple[HandFrame, BodyFrame | None]:
        """Só as mãos e o corpo de quem manda. ``acting``: a mão que controla agora, em alturas
        de imagem; na primeira vez é ela que diz quem é o dono."""
        t, self.passed = hands.t, False
        self._t, self._aspect = t, hands.aspect
        if body is not None and body.t > self._body_t:
            self._read(body)
        if t - self._body_t > FRESH:
            self._bodies = ()
        if self.owner is not None and t - self._owner_t > GONE:
            self.owner = None
        if self.owner is None:
            if acting is None or not self._bodies:
                self._since, self.passing = None, 0.0
                return hands, body
            found = self._whose((acting[0], acting[1]))
            if found is None:
                return hands, body
            self.owner, self._owner_t = found, t
        mine, others = [], []
        for hand in hands.hands:
            x, y = hand.points[0]
            whose = self._whose((float(x) * self._aspect, float(y))) if self._bodies else None
            # Sem corpo algum à vista não há o que separar: segue como se houvesse uma pessoa
            mine_too = not self._bodies or whose is self.owner
            (mine if mine_too else others).append((hand, whose))
        self._pass(t, mine, others)
        if self.passed:
            mine = [pair for pair in others if pair[1] is self.owner]
        if body is not None:
            shown = self.owner if t - self._owner_t < FRESH else None
            body = replace(body, pose=shown, people=())
        return replace(hands, hands=tuple(hand for hand, _ in mine)), body

    def _read(self, body: BodyFrame) -> None:
        dt, self._body_t = body.t - self._body_t, body.t
        self._bodies = [p for p in body.people if min(p[11, 2], p[12, 2]) > SURE]
        if self.owner is None:
            return
        x, y, size = self._chest(self.owner)
        reach = (FOLLOW + FOLLOW_SPEED * min(dt, 1.0)) * size
        best = None
        for pose in self._bodies:
            px, py, wide = self._chest(pose)
            away = math.hypot(px - x, py - y)
            # Quem passa na frente é bem maior ou menor na imagem que a pessoa seguida
            if away < reach and 0.55 < wide / size < 1.8:
                best, reach = pose, away
        if best is not None:
            self.owner, self._owner_t = best, body.t

    def _chest(self, pose: np.ndarray) -> tuple[float, float, float]:
        """Meio dos ombros e a largura deles, em alturas de imagem. De lado os ombros se
        juntam; a cabeça até o peito dá o tamanho mínimo."""
        a, b = (pose[i, :2] * (self._aspect, 1.0) for i in SHOULDERS)
        middle = (a + b) / 2
        nose = pose[0, :2] * (self._aspect, 1.0)
        size = max(float(np.linalg.norm(a - b)), 0.7 * float(np.linalg.norm(nose - middle)), 0.03)
        return float(middle[0]), float(middle[1]), size

    def _whose(self, spot: tuple[float, float]) -> np.ndarray | None:
        best, nearest = None, 1.0
        bodies = list(self._bodies)
        if self.owner is not None and not any(pose is self.owner for pose in bodies):
            bodies.append(self.owner)  # a própria mão esconde o corpo por instantes
        for pose in bodies:
            x, y, size = self._chest(pose)
            chest = math.hypot(spot[0] - x, spot[1] - y) / size
            if chest > REACH:
                continue
            away = 0.6 * chest / REACH + 0.4  # sem ver os pulsos, só a distância do peito diz
            for wrist in WRISTS:
                if pose[wrist, 2] > SURE:
                    px, py = pose[wrist, :2] * (self._aspect, 1.0)
                    away = min(away, math.hypot(spot[0] - px, spot[1] - py) / size)
            if away < nearest:
                best, nearest = pose, away
        return best

    def _pass(self, t: float, mine: Sequence[tuple], others: Sequence[tuple]) -> None:
        """As duas pessoas de palma aberta ao mesmo tempo: a vez passa para a outra."""
        given = any(self._palm(hand) for hand, _ in mine)
        taker = next((who for hand, who in others if who is not None and self._palm(hand)), None)
        if given and taker is not None:
            self._palms_t = t
            if self._spent:  # ainda são as palmas da última troca
                return
            self._since = self._since if self._since is not None else t
            self.passing = min((t - self._since) / PASS_SECONDS, 1.0)
            if self.passing >= 1.0:
                self.owner, self._owner_t, self.passed = taker, t, True
                self._since, self.passing, self._spent = None, 0.0, True
        elif t - self._palms_t > PASS_GRACE:
            self._since, self.passing, self._spent = None, 0.0, False

    def _palm(self, hand: Hand) -> bool:
        f = ft.extract(hand, self._aspect)
        return f is not None and ft.is_palm(f, held=True)
