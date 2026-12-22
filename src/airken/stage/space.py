"""Janelas no espaço: cada uma vira um cartão que se pega, empilha, gira e joga.

Só decide; o que acontece com as janelas de verdade sai em ``asked``, como ``place:janela:onde``.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from airken.types import ButtonDown, ButtonUp, Command, MoveTo, Option, StageView, Target, Zoom
from airken.zones import LABELS, ZONES, zone_at

TAP = 0.02  # alturas de tela; uma pinça que andou menos que isto é um toque
THROW, WINDOW = 1.4, 0.12  # alturas de tela por segundo; s de movimento que contam
LEAVE = 0.28  # s até o cartão que saiu sumir
ZOOM_CLICKS = 5.0  # os do gesto de duas mãos: dobrar a distância dobra o cartão
SCALES = (0.45, 2.2)
BIG, SMALL, SETTLE = 1.7, 0.6, 0.35  # tamanho que vira tela cheia ou minimiza; s sem mexer
CARD = (0.20, 0.22)  # frações da tela
STEP = (0.014, -0.02)  # quanto cada cartão da pilha aparece por trás do outro


@dataclass(slots=True, eq=False)
class Card:
    option: Option
    x: float
    y: float
    scale: float = 1.0
    turn: float = 0.0
    pile: int = 0
    leaves: float = math.inf


class Space:
    kind = "space"
    idle = 90.0  # s sem ninguém mexer até fechar

    def __init__(
        self,
        windows: Sequence[Option],
        places: Sequence[Target],
        aspect: float,
        neighbours: frozenset[str] = frozenset(),
        sound: Callable[[str], None] = lambda name: None,
    ) -> None:
        self.asked: list[str] = []
        self.over = False
        self._sound = sound
        self._aspect, self._neighbours = aspect, neighbours
        self._cards = [  # o último é o da frente
            Card(option, (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, pile=n)
            for n, (option, box) in enumerate(zip(windows, places, strict=True))
        ][::-1]
        self._any = bool(self._cards)
        self._held: list[Card] = []
        self._far = 0.0  # o mais longe que esta pinça foi de onde começou
        self._cursor = self._from = (0.5, 0.5)
        self._path: deque[tuple[float, float, float]] = deque()
        self._both: Card | None = None  # o que as duas mãos estão mexendo
        self._both_t = -math.inf
        self._zone = ""

    @property
    def view(self) -> StageView:
        cards = self._cards
        title = LABELS.get(self._zone, "") if self._held else ""
        if not cards:
            title = "Nenhuma janela"
        chosen = self._held[-1] if self._held else self._both or self._under(*self._cursor)
        return StageView(
            self.kind,
            title,
            options=tuple(card.option for card in cards),
            selected=cards.index(chosen) if chosen in cards else -1,
            sticky=True,
            boxes=(Target(*ZONES[self._zone], kind=self._zone),) if title and self._zone else (),
            poses=tuple(
                (round(c.x, 4), round(c.y, 4), round(c.scale, 3), round(c.turn, 1)) for c in cards
            ),
        )

    def take(self, command: Command, t: float) -> None:
        match command:
            case MoveTo(x, y):
                self._move(x, y, t)
            case ButtonDown(x, y, "left"):
                self._cursor = self._from = (x, y)
                self._far = 0.0
                self._path.clear()
                if card := self._under(x, y):
                    self._held = [c for c in self._cards if c.pile == card.pile]
                    self._cards.sort(key=lambda c: c.pile == card.pile)
                    self._sound("tick")
            case ButtonUp(button="left") if self._held:
                self._drop(t)
            case Zoom(amount, turn):
                self._stretch(amount, turn, t)

    def let_go(self) -> None:
        """A mão sumiu, ou a outra chegou para ajudar: o cartão fica onde está."""
        self._held, self._zone = [], ""

    def step(self, t: float) -> None:
        self._cards = [card for card in self._cards if card.leaves > t]
        card = self._both
        if card is not None and t - self._both_t > SETTLE:
            self._both = None
            if card.scale >= BIG:
                self._send([card], "full", t, 0.5, 0.5)
            elif card.scale <= SMALL:
                self._send([card], "minimize", t, card.x, 1.3)
        self.over = self.over or (self._any and not self._cards)

    # --- mover e soltar ---

    def _move(self, x: float, y: float, t: float) -> None:
        dx, dy = x - self._cursor[0], y - self._cursor[1]
        self._cursor = (x, y)
        if not self._held:
            return
        for card in self._held:
            card.x, card.y = card.x + dx, card.y + dy
        away = math.hypot((x - self._from[0]) * self._aspect, y - self._from[1])
        self._far = max(self._far, away)
        self._path.append((t, x, y))
        while t - self._path[0][0] > WINDOW:
            self._path.popleft()
        zone = zone_at(x, y)
        if zone != self._zone:
            self._zone = zone
            if zone:
                self._sound("tick")

    def _drop(self, t: float) -> None:
        held, zone = self._held, self._zone
        self.let_go()
        if self._far < TAP:
            self.asked.append(held[-1].option.id)
            self.over = True
            return
        vx, vy = self._speed(t)
        if math.hypot(vx, vy) >= THROW:
            self._throw(held, vx, vy, t)
        elif zone:
            box = ZONES[zone]
            self._send(held, zone, t, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
        else:
            self._stack(held)

    def _speed(self, t: float) -> tuple[float, float]:
        if len(self._path) < 2 or t - self._path[-1][0] > WINDOW:
            return 0.0, 0.0
        (t0, x0, y0), (t1, x1, y1) = self._path[0], self._path[-1]
        span = max(t1 - t0, 0.02)
        return (x1 - x0) * self._aspect / span, (y1 - y0) / span

    def _throw(self, held: list[Card], vx: float, vy: float, t: float) -> None:
        if abs(vx) > abs(vy):
            side = "right" if vx > 0 else "left"
            where = f"screen-{side}" if side in self._neighbours else side
            self._send(held, where, t, 1.3 if vx > 0 else -0.3, held[-1].y)
        elif vy < 0:
            self._send(held, "full", t, held[-1].x, -0.3)
        else:
            self._send(held, "minimize", t, held[-1].x, 1.3)

    def _send(self, cards: list[Card], where: str, t: float, x: float, y: float) -> None:
        self._sound("snap")
        for card in cards:
            self.asked.append(f"place:{card.option.window}:{where}")
            card.x, card.y, card.leaves = x, y, t + LEAVE

    def _stack(self, held: list[Card]) -> None:
        """Largado em cima de outro, forma uma pilha com ele."""
        top = held[-1]
        others = [c for c in self._cards if c.pile != top.pile and c.leaves == math.inf]
        near = min(others, key=lambda c: self._apart(c, top), default=None)
        if near is None or self._apart(near, top) > 0.5 * CARD[1]:
            return
        pile = [c for c in self._cards if c.pile == near.pile]
        base = pile[0]
        for n, card in enumerate(pile + held):
            card.pile, card.scale, card.turn = near.pile, 1.0, 0.0
            card.x, card.y = base.x + n * STEP[0], base.y + n * STEP[1]
        self._sound("hop")

    def _apart(self, a: Card, b: Card) -> float:
        return math.hypot((a.x - b.x) * self._aspect, a.y - b.y)

    def _under(self, x: float, y: float) -> Card | None:
        for card in reversed(self._cards):
            if card.leaves < math.inf:
                continue
            dx, dy = (x - card.x) * self._aspect, y - card.y
            angle = math.radians(-card.turn)
            across = dx * math.cos(angle) - dy * math.sin(angle)
            down = dx * math.sin(angle) + dy * math.cos(angle)
            width, height = CARD[0] * self._aspect * card.scale / 2, CARD[1] * card.scale / 2
            if abs(across) <= width and abs(down) <= height:
                return card
        return None

    # --- duas mãos ---

    def _stretch(self, amount: float, turn: float, t: float) -> None:
        if self._both is None:
            self._both = self._under(*self._cursor)
            if self._both is None:
                return
            pile = [c for c in self._cards if c.pile == self._both.pile]
            if len(pile) > 1:
                self._spread(pile)
                self._both = None
                return
        card = self._both
        self._both_t = t
        card.scale = min(max(card.scale * 2 ** (amount / ZOOM_CLICKS), SCALES[0]), SCALES[1])
        card.turn += turn

    def _spread(self, pile: list[Card]) -> None:
        """Afastar as mãos sobre uma pilha a desfaz, em leque."""
        middle = sum(c.x for c in pile) / len(pile)
        gap = min(CARD[0] + 0.02, 0.92 / len(pile))
        start = min(max(middle - gap * (len(pile) - 1) / 2, 0.12), 0.88 - gap * (len(pile) - 1))
        fresh = max(c.pile for c in self._cards) + 1
        for n, card in enumerate(pile):
            card.pile, card.x = fresh + n, max(start, 0.04 + CARD[0] / 2) + gap * n
        self._sound("open")
