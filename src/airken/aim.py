"""Acertar só com o olhar, que erra alguns centímetros: destacar, ampliar, separar e clicar.

O elemento mais provável acende. Se dois ou mais cabem no erro do olhar, o pedido de clique não
arrisca: a região cresce, ou os candidatos viram cartões bem separados, e a pessoa olha de novo.
Distâncias em alturas de tela; ``cursor``, ``Target`` e o que sai daqui, em frações da tela.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass, replace

import numpy as np

from airken.config import EyesConfig
from airken.stage import hop
from airken.types import StageView, Target

Point = tuple[float, float]
Box = tuple[float, float, float, float]

REACH = (0.05, 0.16)  # folga dada ao erro medido na calibração
COVER = 1.8  # quantas vezes esse erro ainda pode ser o alvo
WIDE = 1.4  # e quanto mais longe que o melhor
REGION = (0.25, 0.50)  # parte da tela que cresce: de quatro a duas vezes
FEW, MANY = 4, 30  # cartões; números na ampliação
CARD, CARD_GAP, CARD_ROW = 0.21, 0.025, (0.34, 0.66)
ROW_REACH = 0.18  # o olhar pode passar dos cartões por isto
OUT_FOR = 0.9  # s olhando para fora dos cartões até eles sumirem
FRESH = 0.35  # s em que o que acabou de abrir ainda não aceita escolha
OPEN_FOR = 6.0
SETTLE = 0.25  # s no mesmo alvo antes de o anel começar a encher
DOUBLE = 0.7  # s em que outro clique cai no mesmo lugar
MOVED = 1.5  # erros de distância até uma permanência nova valer
# Onde ficar olhando pode clicar. Links e textos não: quem lê também fica olhando
PRESSED = frozenset({"button", "tab", "menuitem", "checkbox", "radio", "splitbutton", "combobox"})
# Cabeça: graus de folga, alturas por grau, limite e s até ela terminar de acompanhar o olho
SLACK, NUDGE, NUDGE_MOST, FOLLOWS = 1.5, 0.030, 0.20, 0.40
LOOSE = 1.2  # erros que o olhar pode andar sem sair do lugar


@dataclass(frozen=True, slots=True)
class Click:
    place: Point
    button: str = "left"
    count: int = 1


@dataclass(frozen=True, slots=True)
class _Past:
    t: float
    cursor: Point
    item: Target | None
    selected: int


class Aim:
    def __init__(self, config: EyesConfig | None = None) -> None:
        self.config = config or EyesConfig()
        self.reset()

    def reset(self) -> None:
        self.cursor: Point | None = None
        self.item: Target | None = None
        self.view: StageView | None = None  # a ampliação ou os cartões
        self.dwell = 0.0  # 0..1 do anel de permanência
        self.gaze: Point | None = None  # em alturas, já com o ajuste da cabeça
        self._t = -math.inf
        self._reach, self._aspect = REACH[1], 16 / 9
        self._items: Sequence[Target] = ()
        self._since = self._opened = -math.inf
        self._left: float | None = None
        self._shown: tuple[Target, ...] = ()  # os alvos de verdade por trás da vista
        self._past: deque[_Past] = deque(maxlen=40)
        self._clicked: tuple[float, Click] | None = None
        self._spent: Point | None = None  # onde a permanência já clicou
        self._anchor: Point | None = None
        self._home: Point | None = None
        self._landed = -math.inf
        self._nudged = False

    # --- a cada leitura ---

    def update(
        self,
        t: float,
        gaze: Point | None,
        error: float,
        items: Sequence[Target],
        aspect: float,
        head: Point | None = None,
        menu: bool = False,
    ) -> Click | None:
        """``gaze`` em alturas de tela; ``head``: yaw e pitch. ``menu``: ``items`` são opções
        do próprio airken, já grandes. Devolve um clique quando a permanência se completa."""
        self._t, self._aspect = t, aspect
        self._reach = min(max(error, REACH[0]), REACH[1])
        self._items = items
        if self.view is not None and (menu or t - self._opened > OPEN_FOR):
            self.close()
        if gaze is None:
            self.dwell = 0.0
            self._since = t
            return None
        x, y = self.gaze = self._settled(t, gaze, head)
        spot = min(max(x / aspect, 0.0), 1.0), min(max(y, 0.0), 1.0)
        if self.view is None:
            self._rest(t, spot)
        elif self.view.reading == "cards":
            self._over_cards(t, spot)
        else:
            self._over_zoom(t, spot)
        selected = self.view.selected if self.view is not None else -1
        self._past.append(_Past(t, self.cursor or spot, self.item, selected))
        return self._stay(t, menu)

    def _settled(self, t: float, gaze: Point, head: Point | None) -> Point:
        """O olho leva; depois de parado, um giro pequeno da cabeça empurra o ponto."""
        if self._anchor is None or math.dist(gaze, self._anchor) > LOOSE * self._reach:
            self._anchor, self._home, self._landed = gaze, head, t
            self._nudged = False
            return gaze
        dx = dy = 0.0
        if head is None or not self.config.head or self._home is None:
            self._home = head
        elif t - self._landed < FOLLOWS:
            self._home = head
        else:
            turn = head[0] - self._home[0], self._home[1] - head[1]
            size = math.hypot(*turn)
            if size > SLACK:
                push = min((size - SLACK) * NUDGE, NUDGE_MOST) / size
                dx, dy = turn[0] * push, turn[1] * push
                self._nudged = True
            elif not self._nudged:  # a postura assenta sem mover nada
                self._home = tuple(
                    h + 0.02 * (n - h) for h, n in zip(self._home, head, strict=True)
                )
        if not self._nudged:
            self._anchor = tuple(
                a + 0.15 * (g - a) for a, g in zip(self._anchor, gaze, strict=True)
            )
        return self._anchor[0] + dx, self._anchor[1] + dy

    def _rest(self, t: float, spot: Point) -> None:
        cursor = self.cursor or (-1.0, -1.0)
        place = hop.held(self._items, spot, cursor, self._aspect, self._reach)
        if place is not None:
            self.cursor = place
        item = _under(self._items, self.cursor or spot, self._aspect)
        if item != self.item:
            self.item, self._since = item, t

    def _select(self, t: float, selected: int) -> None:
        if selected != self.view.selected:
            self.view, self._since = replace(self.view, selected=selected), t

    def _over_cards(self, t: float, spot: Point) -> None:
        top, bottom = CARD_ROW
        found = -1
        if top - ROW_REACH < spot[1] < bottom + ROW_REACH:
            found = hop.nearest(self.view.boxes, *spot, self._aspect)
        self._left = None if found >= 0 else self._left if self._left is not None else t
        if self._left is not None and t - self._left > OUT_FOR:
            self.close()
            return
        self._select(t, found)

    def _over_zoom(self, t: float, spot: Point) -> None:
        view = self.view
        self.view = view = replace(view, center=spot)
        found = hop.nearest(view.boxes, *spot, self._aspect)
        if found < 0 or _away(view.boxes[found], spot, self._aspect) > self._reach:
            found = -1
        elif view.selected >= 0:  # o de antes só perde a vez para um bem mais perto
            stay = _away(view.boxes[view.selected], spot, self._aspect)
            if stay < _away(view.boxes[found], spot, self._aspect) + 0.4 * self._reach:
                found = view.selected
        self._select(t, found)

    def _stay(self, t: float, menu: bool) -> Click | None:
        """Olhar parado enche o anel; cheio, vale como clique."""
        self.dwell = 0.0
        if self._spent is not None and self.gaze is not None:
            if math.dist(self.gaze, self._spent) < MOVED * self._reach:
                return None
            self._spent = None
        if not self.config.dwell:
            return None
        if self.view is not None:
            if self.view.selected < 0:
                return None
        elif self.item is None or not (menu or self.item.kind in PRESSED):
            return None
        start = max(self._since, self._opened) + SETTLE
        self.dwell = round(min(max((t - start) / self.config.dwell_seconds, 0.0), 1.0), 2)
        if self.dwell < 1.0:
            return None
        self._since = t
        click = self.confirm(t, menu=menu)
        self.dwell = 0.0
        if click is not None:
            self._spent = self.gaze
        return click

    # --- pedidos ---

    def confirm(
        self, t: float, back: float = 0.0, button: str = "left", count: int = 1, menu: bool = False
    ) -> Click | None:
        """Clica, ou abre a segunda olhada se ainda houver dúvida. ``back``: há quantos segundos
        a pessoa decidiu; o olho costuma sair antes de os dedos se tocarem."""
        if self._clicked is not None and t - self._clicked[0] < DOUBLE:
            again = replace(self._clicked[1], button=button)
            self._clicked = (t, again)
            return again
        if self.cursor is None or (self.view is not None and t - self._opened < FRESH):
            return None
        past = next((p for p in reversed(self._past) if p.t <= t - back), None)
        if self.view is not None:
            chosen = past.selected if past is not None and past.t > self._opened else -1
            return self._choose(t, chosen if chosen >= 0 else self.view.selected, button, count)
        place, item = (past.cursor, past.item) if past else (self.cursor, self.item)
        if not menu:
            # A dúvida é em volta de onde se olhava, não do centro do elemento aceso
            seen = self.gaze if past is None or past.item == self.item else None
            spot = (seen[0] / self._aspect, seen[1]) if seen else place
            rivals = self._rivals(self._items, spot, item)
            if len(rivals) > 1 or (item is None and self.config.closer):
                if self._open(t, spot, rivals):
                    return None
        return self._click(t, Click(place, button, count))

    def number(self, t: float, n: int) -> Click | None:
        """O número dito, ou mostrado com os dedos."""
        if self.view is None or not 0 < n <= len(self.view.boxes):
            return None
        return self._click(t, Click(hop.centre(self._shown[n - 1])))

    def close(self) -> None:
        self.view, self._shown, self._left = None, (), None
        self._since = self._t
        self._past.clear()

    def _click(self, t: float, click: Click) -> Click:
        self.cursor = click.place
        self.close()
        self._clicked, self._spent = (t, click), self.gaze
        return click

    def _choose(self, t: float, selected: int, button: str, count: int) -> Click | None:
        view = self.view
        if view.reading == "cards":
            if selected < 0:
                return None
            return self._click(t, Click(hop.centre(self._shown[selected]), button, count))
        if selected < 0:  # nada conhecido ali: vale o ponto olhado, desfeito o aumento
            x0, y0, x1, y1 = view.poses[0]
            x, y = view.center
            return self._click(t, Click((x0 + x * (x1 - x0), y0 + y * (y1 - y0)), button, count))
        rivals = self._rivals(view.boxes, view.center, view.boxes[selected])
        if len(rivals) > 1 and self.config.cards:
            known = [self._shown[view.boxes.index(box)] for box in rivals[:FEW]]
            self._cards(t, known)
            return None
        return self._click(t, Click(hop.centre(self._shown[selected]), button, count))

    # --- segunda olhada ---

    def _rivals(self, items: Sequence[Target], spot: Point, best: Target | None) -> list[Target]:
        """O escolhido e os que o erro do olhar não separa dele, do mais perto ao mais longe."""
        if best is None:
            least = 0.0
        else:
            margin = min(
                (spot[0] - best.x0) * self._aspect, (best.x1 - spot[0]) * self._aspect,
                spot[1] - best.y0, best.y1 - spot[1],
            )  # fmt: skip
            if margin >= self._reach:
                return [best]  # tão grande que o erro não sai dele
            least = _away(best, spot, self._aspect)
        most = min(least + WIDE * self._reach, COVER * self._reach)
        near = [(_away(item, spot, self._aspect), item) for item in items]
        found = [item for away, item in sorted(near, key=lambda n: n[0]) if away <= most]
        if best is not None:
            found = [best, *(item for item in found if item != best)]
        return found

    def _open(self, t: float, spot: Point, rivals: list[Target]) -> bool:
        few = len(rivals) <= FEW
        if self.config.cards and rivals and (few or not self.config.closer):
            self._cards(t, rivals[:FEW])
        elif self.config.closer:
            self._zoom(t, spot)
        else:
            return False
        return True

    def _show(self, t: float, view: StageView, shown: Sequence[Target]) -> None:
        self.view, self._shown, self._left = view, tuple(shown), None
        self._opened = self._since = t
        self.dwell = 0.0
        self._clicked = None

    def _cards(self, t: float, items: Sequence[Target]) -> None:
        """Lado a lado, na ordem em que estão na tela: para os lados o olhar erra menos."""
        items = sorted(items, key=lambda i: (i.x0 + i.x1, i.y0))
        left = 0.5 - (len(items) * (CARD + CARD_GAP) - CARD_GAP) / 2
        top, bottom = CARD_ROW
        boxes, sources = [], []
        for index, item in enumerate(items):
            x = left + index * (CARD + CARD_GAP)
            boxes.append(Target(x, top, x + CARD, bottom, "card"))
            sources.append((item.x0, item.y0, item.x1, item.y1))
        view = StageView("closer", "Qual destes?", boxes=tuple(boxes), poses=tuple(sources),
                         reading="cards", sticky=self.config.numbers)  # fmt: skip
        self._show(t, view, items)

    def _zoom(self, t: float, spot: Point) -> None:
        size = min(max(2 * COVER * self._reach, REGION[0]), REGION[1])
        x0, y0 = (min(max(v - size / 2, 0.0), 1.0 - size) for v in spot)

        def grown(item: Target) -> Target:
            return Target((item.x0 - x0) / size, (item.y0 - y0) / size,
                          (item.x1 - x0) / size, (item.y1 - y0) / size, item.kind)  # fmt: skip

        inside = []
        for item in self._items:
            x, y = hop.centre(item)
            if x0 < x < x0 + size and y0 < y < y0 + size:
                inside.append((_away(item, spot, self._aspect), item))
        items = [item for _, item in sorted(inside, key=lambda n: n[0])][:MANY]
        view = StageView("closer", "Olhe para o alvo", center=(0.5, 0.5),
                         boxes=tuple(map(grown, items)), poses=((x0, y0, x0 + size, y0 + size),),
                         reading="zoom", sticky=self.config.numbers)  # fmt: skip
        self._show(t, view, items)


def _away(item: Target, spot: Point, aspect: float) -> float:
    return math.hypot(*hop.gap(item, *spot, aspect))


def _under(items: Sequence[Target], spot: Point, aspect: float) -> Target | None:
    found = hop.nearest(items, *spot, aspect)
    return items[found] if found >= 0 and _away(items[found], spot, aspect) < 0.002 else None


class Wink:
    """Os dois olhos fechados por meio segundo. A piscada comum dura menos de 0,3 s."""

    SHUT, OPEN = 0.55, 0.35
    LEAST, MOST = 0.40, 1.20  # s; mais que isso é descanso

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._since: float | None = None

    def update(self, t: float, blink: float | None) -> float:
        """Quando abre depois do tempo certo, há quantos segundos fechou; senão, 0."""
        if blink is None:
            self._since = None
            return 0.0
        if blink >= self.SHUT:
            self._since = self._since if self._since is not None else t
        elif blink <= self.OPEN and self._since is not None:
            shut, self._since = t - self._since, None
            if self.LEAST <= shut <= self.MOST:
                return shut
        return 0.0


def aside(gaze: Point, aspect: float) -> str:
    """Para onde vai a janela solta com o olhar ali: um terço da tela de cada lado."""
    x = np.clip(gaze[0] / aspect, 0.0, 1.0)
    return "left" if x < 1 / 3 else "right" if x > 2 / 3 else "full"
