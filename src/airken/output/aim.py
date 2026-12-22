"""Alvos magnéticos: adivinha para onde o cursor vai e ajuda o clique a acertar.

Distâncias em alturas de tela. Nada aqui move o cursor: a mira só escolhe o alvo e corrige o
ponto do clique. Frear o cursor sobre o alvo foi testado e deixado de fora: no usuário simulado,
ele parava antes do que a mão pedia, com menos acertos e mais cliques no vizinho.
"""

from __future__ import annotations

import math
from collections.abc import Callable

from airken.types import Target, TargetSet

FRESH_SECONDS = 0.6
MAX_WIDTH, MAX_HEIGHT = 0.6, 0.14  # maior que isso é área, não alvo
TEXT_KINDS = frozenset({"edit", "text", "document", "combobox"})
CONTAINER_KINDS = frozenset(
    {"document", "pane", "window", "group", "list", "tree", "table", "datagrid", "toolbar"}
)
REACH = 0.030  # alcance do clique com o ímã no máximo
# Sem destaque prévio, só corrige para um alvo sem vizinhos: entre dois próximos, o mais perto
# do clique pode ser o errado. O já destacado é a melhor pista: a pinça empurra a mão dali.
ALONE = 0.035
USUAL_PULL = 1.2  # peso do costume; a direção do movimento continua mandando
SLOW, STILL = 0.5, 0.08  # alturas/s

Point = tuple[float, float]


class AimAssist:
    def __init__(self) -> None:
        self.aspect = 16 / 9
        self.speed = 0.0
        self.target: Target | None = None
        self._set: TargetSet | None = None
        self._small: list[Target] = []
        self._solid: list[Target] = []
        self.usual: Callable[[Target], float] = lambda item: 0.0  # 0..1: lugar de costume
        self._prior: dict[Target, float] = {}
        self.restart()

    def restart(self) -> None:
        """Esquece o movimento em curso: o cursor saltou ou parou de ser conduzido."""
        self._last: tuple[float, float, float] | None = None
        self._velocity: Point = (0.0, 0.0)
        self._start: Point | None = None
        self._peak = 0.0
        self.speed = 0.0

    # --- movimento ---

    def observe(self, t: float, x: float, y: float) -> None:
        """Posição mostrada agora, já contínua; chame a cada passo."""
        here = (x * self.aspect, y)
        if self._last is None or t - self._last[0] > 0.15:
            self.restart()
            self._last = (t, *here)
            return
        dt = t - self._last[0]
        if dt < 0.001:
            return
        k = 1 - math.exp(-dt / 0.02)
        self._velocity = tuple(  # type: ignore[assignment]
            v + k * ((new - old) / dt - v)
            for v, new, old in zip(self._velocity, here, self._last[1:], strict=True)
        )
        self._last = (t, *here)
        self.speed = math.hypot(*self._velocity)
        if self.speed < STILL:
            self._start, self._peak = None, 0.0
        elif self._start is None:
            self._start, self._peak = here, self.speed
        else:
            self._peak = max(self._peak, self.speed)

    def endpoint(self) -> Point:
        """Onde o movimento deve terminar, em coordenadas de tela.

        Um alcance humano tem velocidade em sino: a razão entre a velocidade atual e o pico diz
        que fração do caminho já passou. Antes do pico não há o que dizer, então fica o presente.
        """
        assert self._last is not None
        _, x, y = self._last
        if self._start is not None and self.speed < 0.95 * self._peak:
            phase = (1 + math.sqrt(1 - math.sqrt(self.speed / self._peak))) / 2
            done = phase**3 * (10 - 15 * phase + 6 * phase * phase)
            travelled = math.hypot(x - self._start[0], y - self._start[1])
            left = min(travelled * (1 - done) / done, 0.35)
            x += self._velocity[0] / self.speed * left
            y += self._velocity[1] / self.speed * left
        return min(max(x / self.aspect, 0.0), 1.0), min(max(y, 0.0), 1.0)

    def region(self) -> tuple[float, float, float]:
        """Centro e raio que cobrem o cursor e o destino provável."""
        assert self._last is not None
        x, y = self._last[1] / self.aspect, self._last[2]
        ex, ey = self.endpoint()
        half = math.hypot((ex - x) * self.aspect, ey - y) / 2
        return (x + ex) / 2, (y + ey) / 2, half + 0.12

    # --- alvos ---

    def forget(self) -> None:
        self.target = None

    def _load(self, targets: TargetSet) -> None:
        if targets is self._set:
            return
        self._set = targets
        self._small, self._solid = [], []
        for item in targets.targets:
            kind = item.kind.lower()
            width, height = (item.x1 - item.x0) * self.aspect, item.y1 - item.y0
            if width <= 0 or height <= 0:
                continue
            if kind not in CONTAINER_KINDS:
                self._solid.append(item)
                if kind not in TEXT_KINDS and width <= MAX_WIDTH and height <= MAX_HEIGHT:
                    self._small.append(item)
        self._prior = {item: value for item in self._small if (value := self.usual(item)) > 0}
        if self.target is not None:
            # A leitura nova traz outro objeto para o mesmo botão
            old = self.target
            self.target = next((item for item in self._small if _same(item, old)), None)

    def _distance(self, item: Target, x: float, y: float) -> float:
        dx = max(item.x0 - x, 0.0, x - item.x1) * self.aspect
        dy = max(item.y0 - y, 0.0, y - item.y1)
        return math.hypot(dx, dy)

    def _under(self, x: float, y: float) -> Target | None:
        """O menor elemento que contém o ponto: um botão dentro de um cartão vence o cartão."""
        inside = [i for i in self._solid if i.x0 <= x <= i.x1 and i.y0 <= y <= i.y1]
        return min(inside, key=lambda i: (i.x1 - i.x0) * (i.y1 - i.y0), default=None)

    def hit(self, x: float, y: float) -> Target | None:
        """Alvo pequeno sob o ponto, na última leitura usada."""
        under = self._under(x, y)
        return under if under in self._small else None

    def update(self, targets: TargetSet, magnet: float) -> Target | None:
        """Escolhe o alvo a destacar. Devagar, é exatamente o que um clique acertaria."""
        self._load(targets)
        if self._last is None or magnet <= 0:
            self.target = None
            return None
        x, y = self._last[1] / self.aspect, self._last[2]
        if self.speed < SLOW:
            self.target = self._reachable(x, y, magnet)
            return self.target
        if self.speed > 0.8 * self._peak:
            self.target = None  # ainda acelerando: qualquer palpite piscaria pelo caminho
            return None
        self.target = self._likely(magnet)
        return self.target

    def _likely(self, magnet: float) -> Target | None:
        ex, ey = self.endpoint()
        assert self._last is not None
        _, hx, hy = self._last
        left = math.hypot(ex * self.aspect - hx, ey - hy)
        spread = 0.012 + 0.2 * left  # a previsão erra em proporção ao que falta
        best, score = None, -2.0  # pior que dois desvios-padrão: sem palpite
        for item in self._small:
            off = self._distance(item, ex, ey) / spread
            if off > 3:
                continue
            cx, cy = (item.x0 + item.x1) / 2, (item.y0 + item.y1) / 2
            middle = math.hypot((cx - ex) * self.aspect, cy - ey) / spread
            vx, vy = cx * self.aspect - hx, cy - hy
            away = math.hypot(vx, vy) or 1.0
            aligned = (vx * self._velocity[0] + vy * self._velocity[1]) / (away * self.speed)
            if aligned < 0 and self._distance(item, hx / self.aspect, hy) > 0:
                continue  # ficou para trás
            size = min((item.x1 - item.x0) * self.aspect, item.y1 - item.y0)
            value = -(off * off) / 2 - 0.15 * middle + 0.5 * (aligned - 1) + min(size, 0.05)
            value += USUAL_PULL * self._prior.get(item, 0.0)
            if self.target is not None and _same(item, self.target):
                value += 0.6
            if value > score:
                best, score = item, value
        return best

    def _reachable(self, x: float, y: float, magnet: float) -> Target | None:
        under = self._under(x, y)
        if under is not None:
            return under if under in self._small else None
        ranked = sorted(
            ((self._distance(item, x, y), i) for i, item in enumerate(self._small)),
        )[:2]
        if not ranked or ranked[0][0] > REACH * min(magnet, 1.0):
            return None
        if len(ranked) > 1 and ranked[1][0] <= REACH * min(magnet, 1.0):
            # Clique no vão entre dois: vale o de costume, se só um deles é
            likes = [self._prior.get(self._small[i], 0.0) for _, i in ranked]
            close = ranked[1][0] - ranked[0][0] < 0.4 * REACH
            if max(likes) > 0.5 and min(likes) < 0.2 and close:
                return self._small[ranked[likes.index(max(likes))][1]]
        best = self._small[ranked[0][1]]
        rival = ranked[1][0] if len(ranked) > 1 else math.inf
        held = self.target is not None and _same(best, self.target)
        return best if held or rival > ALONE else None

    def snap(self, x: float, y: float, targets: TargetSet, magnet: float) -> Point:
        """Ponto onde o clique deve cair; o próprio ponto se não houver o que corrigir."""
        self._load(targets)
        if magnet <= 0 or self._under(x, y) is not None:
            return x, y
        item = self._reachable(x, y, magnet)
        if item is None:
            return x, y
        self.target = item

        def inside(value: float, low: float, high: float, scale: float) -> float:
            margin = min((high - low) / 2, 0.012 / scale)
            return min(max(value, low + margin), high - margin)

        return inside(x, item.x0, item.x1, self.aspect), inside(y, item.y0, item.y1, 1.0)


def _same(a: Target, b: Target) -> bool:
    return (
        abs(a.x0 - b.x0) + abs(a.y0 - b.y0) + abs(a.x1 - b.x1) + abs(a.y1 - b.y1) < 0.004
        and a.kind == b.kind
    )
