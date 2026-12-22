"""Aprende com o uso: ajusta pinça, velocidade e estabilidade aos poucos, dentro de limites curtos.

Os sinais são todos tirados do que a pessoa já faz:
- como os dedos fecham nos cliques que deram certo (o perfil da mão muda com postura e cansaço);
- pinças que quase valeram e foram repetidas logo em seguida;
- quanto o cursor passa do ponto, ou para antes dele, nos trajetos que terminam em clique;
- cliques refeitos logo ao lado, petelecos desfeitos e anéis abertos e largados sem escolha.

O que é aprendido multiplica os ajustes escolhidos no painel, nunca os substitui, e fica em
``habit.json``: poucos números, nenhum lugar da tela. A pessoa vê cada mudança em ``changes`` e
pode desfazê-la; o que foi desfeito não volta a ser aprendido até ela pedir.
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
from airken.types import (
    ButtonDown,
    ButtonUp,
    Command,
    EngineState,
    Flick,
    Mode,
    MoveTo,
    ReleaseAll,
    RingEnd,
    RingStart,
)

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
MISSED, MISSED_FAR, MISSED_WAIT = 0.008, 0.03, 1.0  # alturas e s: clicou ao lado e refez
UNDONE = 1.6  # s para voltar atrás num peteleco
FLICK_STEP, FLICK_MOST = 0.04, 1.4
RING_EMPTY = 0.010  # m; o anel fechou sem a mão ter ido a lugar nenhum
RING_STEP, RING_MOST = 0.05, 1.5
NEED_BACK = 0.004  # a cada peteleco ou anel que serviu


@dataclass(slots=True)
class Learnt:
    opened: float = 0.0  # palmas a somar ao perfil do treino
    closed: float = 0.0
    ease: float = 1.0  # menor = a pinça vale antes
    speed: float = 1.0
    calm: float = 0.0  # soma à estabilidade
    clicks: int = 0
    flick: float = 1.0  # mais = o peteleco precisa ser mais decidido
    ring: float = 1.0  # mais = o anel demora mais a abrir
    fixed: tuple[str, ...] = ()  # o que a pessoa desfez e não quer que mude


# O que a pessoa vê como uma coisa só, com os valores neutros
PARTS = {
    "speed": {"speed": 1.0},
    "click": {"ease": 1.0, "opened": 0.0, "closed": 0.0},
    "calm": {"calm": 0.0},
    "flick": {"flick": 1.0},
    "ring": {"ring": 1.0},
}
PART_OF = {name: part for part, values in PARTS.items() for name in values}
NOTICE = 0.03  # mudança menor que isso ninguém sente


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
        self._last_click = self._flicked = (-math.inf, 0.0, 0.0)  # t e lugar (alturas)
        self._stroke = (0.0, 0.0)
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
            flick_need=known.flick,
            ring_need=known.ring,
        )

    def changes(self) -> list[tuple[str, str]]:
        """O que está diferente dos ajustes escolhidos: (parte, frase pronta)."""
        known, found = self.learnt, []
        if abs(known.speed - 1) >= NOTICE:
            slower = known.speed < 1
            why = "você passava do ponto" if slower else "faltava alcance"
            change = f"Cursor {abs(known.speed - 1):.0%} mais {'lento' if slower else 'rápido'}"
            found.append(("speed", f"{change}: {why}"))
        if known.ease <= 1 - NOTICE:
            found.append(("click", "Clique mais fácil: algumas pinças não valiam"))
        elif abs(known.opened) + abs(known.closed) >= NOTICE:
            found.append(("click", "Pinça ajustada ao jeito da sua mão"))
        if known.calm >= NOTICE:
            found.append(("calm", "Cursor mais firme: a mão tremia ao mirar"))
        if known.flick >= 1 + NOTICE:
            found.append(("flick", "Peteleco mais exigente: alguns saíam sem querer"))
        if known.ring >= 1 + NOTICE:
            found.append(("ring", "Anel demora mais a abrir: às vezes abria à toa"))
        return found

    def undo(self, part: str) -> None:
        for name, value in PARTS[part].items():
            setattr(self.learnt, name, value)
        self.learnt.fixed = tuple({*self.learnt.fixed, part})
        self.save()

    def harden(self, name: str) -> None:
        """A pessoa pediu: ``flick`` ou ``ring`` mais difíceis de sair sem querer."""
        step, most = {"flick": (0.15, FLICK_MOST), "ring": (0.2, RING_MOST)}[name]
        setattr(self.learnt, name, min(getattr(self.learnt, name) + step, most))
        self.save()

    def learn_again(self) -> None:
        """O que foi desfeito volta a poder mudar."""
        self.learnt.fixed = ()
        self.save()

    def _learn(self, name: str, value: float) -> None:
        if PART_OF[name] not in self.learnt.fixed:
            setattr(self.learnt, name, value)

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
        before = (self.learnt.clicks, self.learnt.flick, self.learnt.ring)
        for command in commands:
            match command:
                case Flick():
                    self._judge_flick(t, command, aspect)
                case RingStart():
                    self._down = None
                case RingEnd(dx, dy):
                    empty = math.hypot(dx, dy) < RING_EMPTY
                    self._need("ring", empty, RING_STEP, RING_MOST)
                case ButtonDown(x, y, "left"):
                    self._judge_click(t, (x * aspect, y))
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
        return (self.learnt.clicks, self.learnt.flick, self.learnt.ring) != before

    # --- voltar atrás ---

    def _need(self, name: str, wrong: bool, step: float, most: float) -> None:
        value = getattr(self.learnt, name)
        self._learn(name, min(value + step, most) if wrong else max(value - NEED_BACK, 1.0))

    def _judge_flick(self, t: float, flick: Flick, aspect: float) -> None:
        since, *_ = self._flicked
        (ax, ay), (bx, by) = self._stroke, (flick.dx, flick.dy)
        size = math.hypot(ax, ay) * math.hypot(bx, by)
        if t - since < UNDONE and size > 0 and (ax * bx + ay * by) / size < -0.7:
            self._need("flick", True, FLICK_STEP, FLICK_MOST)
            self._flicked = (-math.inf, 0.0, 0.0)  # ida e volta contam uma vez só
            return
        self._flicked, self._stroke = (t, flick.x * aspect, flick.y), (flick.dx, flick.dy)

    def _judge_click(self, t: float, spot: tuple[float, float]) -> None:
        since, *origin = self._flicked
        if t - since < UNDONE:
            # Clicar de onde o peteleco partiu é desfazê-lo; em outro lugar, ele serviu
            self._need("flick", math.dist(origin, spot) < NEAR, FLICK_STEP, FLICK_MOST)
        self._flicked = (-math.inf, 0.0, 0.0)
        last, *where = self._last_click
        if t - last < MISSED_WAIT and MISSED < math.dist(where, spot) < MISSED_FAR:
            self._learn("calm", min(self.learnt.calm + CALM_STEP / 2, CALM_MOST))
        self._last_click = (t, *spot)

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
            fixed = data.get("fixed", ())
            names = [f.name for f in fields(Learnt) if f.name in data and f.name != "fixed"]
            values = {name: float(data[name]) for name in names}
            if all(math.isfinite(v) for v in values.values()):
                values["clicks"] = int(values.get("clicks", 0))
                self.learnt = Learnt(**values, fixed=tuple(p for p in fixed if p in PARTS))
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
            self._learn("ease", max(self.learnt.ease - EASE_STEP, EASE_LEAST))
        else:
            self._learn("ease", min(self.learnt.ease + EASE_BACK, 1.0))

    def _clicked(self, press: tuple[float, float], config: GestureConfig) -> None:
        (peak, low), known = press, self.learnt
        known.clicks += 1
        ahead = PROFILE_RATE * (peak - config.pinch_open - known.opened)
        self._learn("opened", known.opened + ahead)
        ahead = PROFILE_RATE * (low - config.pinch_closed - known.closed)
        self._learn("closed", known.closed + ahead)
        self._limit(config)

    def _limit(self, config: GestureConfig) -> None:
        known = self.learnt
        room = PROFILE_SPAN * max(config.pinch_open - config.pinch_closed, 0.15)
        known.opened = min(max(known.opened, -room), room)
        known.closed = min(max(known.closed, -room / 2), room / 2)
        known.ease = min(max(known.ease, EASE_LEAST), 1.0)
        known.speed = min(max(known.speed, SPEED_LOW), SPEED_HIGH)
        known.calm = min(max(known.calm, -CALM_MOST), CALM_MOST)
        known.flick = min(max(known.flick, 1.0), FLICK_MOST)
        known.ring = min(max(known.ring, 1.0), RING_MOST)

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
            self._learn("speed", max(self.learnt.speed - SPEED_STEP, SPEED_LOW))
        elif past < PAST / 3 and runs >= SHORT:
            self._learn("speed", min(self.learnt.speed + SPEED_STEP, SPEED_HIGH))
        else:  # trajeto limpo: o que foi mudado por acaso volta devagar
            self._learn("speed", self.learnt.speed + SPEED_BACK * (1 - self.learnt.speed))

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
            self._learn("calm", min(self.learnt.calm + CALM_STEP, CALM_MOST))
        elif level < QUIET and self.learnt.calm > 0:
            self._learn("calm", max(self.learnt.calm - CALM_STEP / 2, 0.0))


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
