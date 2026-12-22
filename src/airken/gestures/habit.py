"""Aprende com o uso: ajusta pinça, velocidade e estabilidade aos poucos, dentro de limites curtos.

Três sinais, todos tirados do que a pessoa já faz:
- como os dedos fecham nos cliques que deram certo (o perfil da mão muda com postura e cansaço);
- pinças que quase valeram e foram repetidas logo em seguida;
- quanto o cursor passa do ponto, ou para antes dele, nos trajetos que terminam em clique.

O que é aprendido multiplica os ajustes escolhidos no painel, nunca os substitui, e fica em
``habit.json``: poucos números, nenhum lugar da tela.
"""

from __future__ import annotations

import json
import logging
import math
from collections import deque
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from airken.config import GestureConfig
from airken.gestures.pinch import LEVEL
from airken.types import ButtonDown, ButtonUp, Command, EngineState, Mode, MoveTo, ReleaseAll

log = logging.getLogger(__name__)

PROFILE_RATE, PROFILE_SPAN = 0.06, 0.25  # por clique; quanto o perfil pode se afastar do treino
ALMOST, AGAIN = 0.75, 1.6  # pinça desenhada que quase valeu; s até a repetição
NEAR = 0.05  # alturas de tela entre a tentativa e a repetição
EASE_STEP, EASE_BACK, EASE_LEAST = 0.02, 0.002, 0.82
SPEED_STEP, SPEED_LOW, SPEED_HIGH = 0.015, 0.75, 1.30
SPEED_BACK = 0.03
LONG = 0.18  # alturas; só trajetos assim dizem algo da velocidade
PAST, SHORT = 0.10, 3  # fração do trajeto além do alvo; arrancadas até chegar
PAUSED, PAUSE = 0.012, 0.20  # alturas e s: cursor parado
LONGEST = 2.5  # s
QUIET, SHAKY = 0.0012, 0.0035  # alturas por quadro, no quarto de segundo antes do clique
CALM_STEP, CALM_MOST = 0.02, 0.25


@dataclass(slots=True)
class Learnt:
    opened: float = 0.0  # palmas a somar ao perfil do treino
    closed: float = 0.0
    ease: float = 1.0  # menor = a pinça vale antes
    speed: float = 1.0
    calm: float = 0.0  # soma à estabilidade
    clicks: int = 0


class Habit:
    """Alimente com ``watch`` a cada quadro; ``apply`` devolve os ajustes em vigor."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self.learnt = Learnt()
        self._saved = Learnt()
        self._almost: tuple[float, tuple[float, float]] | None = None
        self._peak = 0.0
        self._opened = False
        self._trip: deque[tuple[float, float, float]] = deque(maxlen=600)  # t e cursor (alturas)
        self._down: tuple[float, float] | None = None
        self._load()

    def apply(self, config: GestureConfig) -> GestureConfig:
        if not config.learn:
            return config
        known = self.learnt
        span = max(config.pinch_open - config.pinch_closed, 0.15)
        opened = config.pinch_open + known.opened
        # "Valer antes" é tratar como fechada uma distância um pouco maior
        closed = config.pinch_closed + known.closed + (1 - known.ease) * span
        # Seguir a mão pode facilitar o clique, nunca dificultar: nas gravações reais, estreitar
        # o perfil junto com pinças mais fechadas perdia 3 de 23 cliques
        level = config.pinch_closed + LEVEL * (config.pinch_open - config.pinch_closed)
        closed = max(closed, (level - LEVEL * opened) / (1 - LEVEL))
        return replace(
            config,
            pinch_open=max(opened, closed + 0.2),
            pinch_closed=closed,
            pointer_speed=config.pointer_speed * known.speed,
            smoothing=min(max(config.smoothing + known.calm, 0.0), 1.0),
        )

    def watch(
        self,
        t: float,
        commands: Sequence[Command],
        state: EngineState,
        press: tuple[float, float] | None,
        config: GestureConfig,
        aspect: float,
    ) -> bool:
        """``press``: distância dos dedos antes e no fundo do último clique. Verdadeiro se algo
        mudou o bastante para valer reaplicar."""
        if not config.learn:
            return False
        before = self.learnt.clicks
        for command in commands:
            match command:
                case ButtonDown(x, y, "left"):
                    self._retry(t, (x * aspect, y))
                    self._reach((x * aspect, y))
                    self._down = (x, y)
                    self._trip.clear()
                case ButtonUp(x, y, "left") if self._down is not None:
                    if self._down == (x, y) and press is not None:
                        self._clicked(press, config)
                    self._down = None
                case MoveTo(x, y, exact) if state.mode is Mode.POINTING:
                    if exact:
                        self._trip.clear()  # um salto não diz nada da velocidade
                    self._trip.append((t, x * aspect, y))
                case ReleaseAll():
                    self._trip.clear()
                    self._down = None
        self._try(t, state, aspect)
        return self.learnt.clicks != before

    def save(self) -> None:
        if self._path is None or self.learnt == self._saved:
            return
        try:
            self._path.write_text(json.dumps(asdict(self.learnt)), "utf-8")
            self._saved = replace(self.learnt)
        except OSError:
            log.warning("Não foi possível guardar o que foi aprendido", exc_info=True)

    def forget(self) -> None:
        self.learnt = Learnt()
        self.save()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            values = {f.name: float(data[f.name]) for f in fields(Learnt) if f.name in data}
            if all(math.isfinite(v) for v in values.values()):
                values["clicks"] = int(values.get("clicks", 0))
                self.learnt = Learnt(**values)
                self._limit(GestureConfig())
        except (OSError, ValueError, TypeError, AttributeError):
            log.warning("Aprendizado ilegível; começando do zero")
        self._saved = replace(self.learnt)

    # --- pinça ---

    def _try(self, t: float, state: EngineState, aspect: float) -> None:
        """Guarda a última pinça que quase valeu."""
        if state.mode is not Mode.POINTING or state.cursor is None:
            self._peak, self._opened = 0.0, False
            return
        # Logo depois de um clique os dedos ainda estão abrindo: isso não é uma tentativa
        self._opened = self._opened or state.pinch < 0.3
        self._peak = max(self._peak, state.pinch) if self._opened else 0.0
        if self._peak >= ALMOST and state.pinch < 0.3:
            self._almost = (t, (state.cursor[0] * aspect, state.cursor[1]))
        if state.pinch < 0.3:
            self._peak = 0.0

    def _retry(self, t: float, spot: tuple[float, float]) -> None:
        almost, self._almost = self._almost, None
        if almost and t - almost[0] < AGAIN and math.dist(almost[1], spot) < NEAR:
            self.learnt.ease = max(self.learnt.ease - EASE_STEP, EASE_LEAST)
        else:
            self.learnt.ease = min(self.learnt.ease + EASE_BACK, 1.0)

    def _clicked(self, press: tuple[float, float], config: GestureConfig) -> None:
        peak, low = press
        self.learnt.clicks += 1
        self.learnt.opened += PROFILE_RATE * (peak - config.pinch_open - self.learnt.opened)
        self.learnt.closed += PROFILE_RATE * (low - config.pinch_closed - self.learnt.closed)
        self._limit(config)

    def _limit(self, config: GestureConfig) -> None:
        known = self.learnt
        room = PROFILE_SPAN * max(config.pinch_open - config.pinch_closed, 0.15)
        known.opened = min(max(known.opened, -room), room)
        known.closed = min(max(known.closed, -room / 2), room / 2)
        known.ease = min(max(known.ease, EASE_LEAST), 1.0)
        known.speed = min(max(known.speed, SPEED_LOW), SPEED_HIGH)
        known.calm = min(max(known.calm, -CALM_MOST), CALM_MOST)

    # --- velocidade e tremor ---

    def _reach(self, end: tuple[float, float]) -> None:
        """Lê o trajeto que terminou neste clique."""
        trip = [p for p in self._trip if p[0] > self._trip[-1][0] - 4.0] if self._trip else []
        if len(trip) < 8:
            return
        self._tremble(trip)
        trip = _last_reach(trip)
        if len(trip) < 6:
            return
        start = trip[0][1:]
        way = (end[0] - start[0], end[1] - start[1])
        length = math.hypot(*way)
        if length < LONG:
            return
        unit = (way[0] / length, way[1] / length)
        along = [(x - start[0]) * unit[0] + (y - start[1]) * unit[1] for _, x, y in trip]
        past = max(along) / length - 1
        runs, rising = 0, False
        speeds = [
            (b - a) / max(q[0] - p[0], 1e-3)
            for a, b, p, q in zip(along, along[1:], trip, trip[1:], strict=False)
        ]
        top = max(speeds)
        for speed in speeds:
            if not rising and speed > 0.35 * top:
                runs, rising = runs + 1, True
            elif rising and speed < 0.20 * top:
                rising = False
        if past > PAST:
            self.learnt.speed = max(self.learnt.speed - SPEED_STEP, SPEED_LOW)
        elif past < PAST / 3 and runs >= SHORT:
            self.learnt.speed = min(self.learnt.speed + SPEED_STEP, SPEED_HIGH)
        else:  # trajeto limpo: o que foi mudado por acaso volta devagar
            self.learnt.speed += SPEED_BACK * (1 - self.learnt.speed)

    def _tremble(self, trip: list[tuple[float, float, float]]) -> None:
        last = [p for p in trip if p[0] > trip[-1][0] - 0.25]
        if len(last) < 5 or max(math.dist(p[1:], last[-1][1:]) for p in last) > 0.04:
            return  # ainda chegando: seria aceleração, não tremor
        # Diferença segunda: ignora o movimento, sobra o tremor
        shake = [
            math.hypot(a[1] - 2 * b[1] + c[1], a[2] - 2 * b[2] + c[2])
            for a, b, c in zip(last, last[1:], last[2:], strict=False)
        ]
        level = sorted(shake)[len(shake) // 2]
        if level > SHAKY:
            self.learnt.calm = min(self.learnt.calm + CALM_STEP, CALM_MOST)
        elif level < QUIET and self.learnt.calm > 0:
            self.learnt.calm = max(self.learnt.calm - CALM_STEP / 2, 0.0)


def _last_reach(trip: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """Só o último movimento: o que veio antes de uma parada era passeio, não mira."""
    paused, away = trip[-1], False
    for index in range(len(trip) - 1, -1, -1):
        point = trip[index]
        if math.dist(point[1:], paused[1:]) > PAUSED:
            if away and paused[0] - trip[index + 1][0] >= PAUSE:
                return trip[index + 1 :]
            paused, away = point, away or math.dist(point[1:], trip[-1][1:]) > LONG / 2
    rested = away and paused[0] - trip[0][0] >= PAUSE
    if not rested and trip[-1][0] - trip[0][0] > LONGEST:
        return []  # nunca parou: não dá para saber de onde mirou
    return trip
