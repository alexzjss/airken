"""O olhar como cursor: a calibração e a estimativa. Quem decide o alvo é ``airken.aim``.

Uma câmera comum erra o ponto olhado por alguns centímetros, e o olho nunca para.
Distâncias em alturas de tela, salvo indicação; ângulos em graus.
"""

from __future__ import annotations

import json
import logging
import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from airken.types import Face

log = logging.getLogger(__name__)

Point = tuple[float, float]

FACE_CM = 19.0  # altura média de um rosto, da testa ao queixo
BLINK = 0.45

# Colunas de ``measure``: íris x e y (larguras de olho), pálpebra, yaw, pitch, roll, cabeça x e y
# (cm) e duas curvaturas. ``SCALE`` traz todas para perto de 1.
SCALE = np.array([0.05, 0.03, 0.05, 6.0, 6.0, 6.0, 4.0, 4.0, 1.0, 1.0])
# O que a geometria diz antes de medir ninguém: a ~65 cm de uma tela de 29 cm de altura, um grau
# vale 0,039 altura, e um grau de olho move a íris 0,007 da largura dele. O ângulo da cabeça é lido
# num recorte centrado nela, em relação à linha até o celular: sair do lugar quase se anula.
_DEGREE, _IRIS = 0.039, 0.007
PRIOR_X = np.array([_DEGREE / _IRIS * 0.05, 0, 0, _DEGREE * 6, 0, 0, 0, 0, 0, 0])
PRIOR_Y = np.array([0, _DEGREE / _IRIS * 0.03, 0, 0, -_DEGREE * 6, 0, 0, 0, 0, 0])
# Quanto a pessoa pode fugir disso, e quanto uma leitura parada ainda erra
LOOSE = np.array([0.20, 0.20, 0.15, 0.15, 0.15, 0.05, 0.10, 0.10, 0.05, 0.05])
NOISE = 0.05

FEWEST = 6  # pontos medidos para a calibração valer
GOOD, FAIR = 0.10, 0.18  # erro médio
BIAS, BIAS_MOST, BIAS_NEAR = 0.35, 0.25, 0.40  # quanto cada clique corrige, e até onde


def measure(face: Face | None, aspect: float) -> np.ndarray | None:
    """As medidas de que o olhar depende; ``None`` sem olhos abertos à vista."""
    if face is None or len(face.eyes) != 6 or face.blink > BLINK or face.size <= 0:
        return None
    rx, ry, rl, lx, ly, ll = face.eyes
    x, y = (rx + lx) / 2, (ry + ly) / 2
    cm = FACE_CM / face.size
    row = np.array([
        x, y, (rl + ll) / 2, face.yaw, face.pitch, face.roll,
        (face.x - 0.5) * aspect * cm, (face.y - 0.5) * cm, 0.0, 0.0,
    ]) / SCALE  # fmt: skip
    row[8], row[9] = row[0] * abs(row[0]) / 4, row[1] * abs(row[1]) / 4
    return row


class Sight:
    """De medidas do rosto a um ponto da tela, para uma pessoa, um celular e um monitor."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self.error = math.inf  # erro médio nos pontos que a conta não viu
        self.bias = np.zeros(2)
        self._rows: np.ndarray | None = None
        self._spots: np.ndarray | None = None
        self._middle = self._weights = self._knots = None
        self._bent = False
        self.misses = np.zeros(0)  # o erro de cada medida, na ordem recebida
        self._load()

    @property
    def ready(self) -> bool:
        return self._weights is not None

    @property
    def verdict(self) -> str:
        return "good" if self.error <= GOOD else "fair" if self.error <= FAIR else "poor"

    def fit(
        self,
        rows: Sequence[np.ndarray],
        spots: Sequence[Point],
        aspect: float,
        groups: Sequence[int] | None = None,
    ) -> bool:
        """``spots`` em frações da tela. O erro vem de prever cada grupo (sem ``groups``, cada
        ponto) só com os outros."""
        if len({(round(4 * x), round(4 * y)) for x, y in spots}) < FEWEST:
            return False
        a, y = np.array(rows, float), np.array(spots, float) * (aspect, 1.0)
        if groups is None:
            groups = np.unique(y, axis=0, return_inverse=True)[1].reshape(-1)
        groups = np.asarray(groups)
        off, self._bent = _held_out(a, y, groups)
        self.misses = np.linalg.norm(off, axis=1)
        # No uso cada olhar dura umas três medidas: o tremor delas se compensa, o desvio não
        parts = [
            np.linalg.norm(part.mean(axis=0))
            for g in np.unique(groups)
            for part in np.array_split(off[groups == g], max((groups == g).sum() // PARTS, 1))
        ]
        self.error = float(np.mean(parts))
        self._rows, self._spots = a, y
        self._solve()
        self.bias = np.zeros(2)
        return True

    def _solve(self) -> None:
        self._middle, self._weights = _solve(self._rows, self._spots)
        self._knots = None
        if self._bent:
            seen = _predict(self._rows, self._middle, self._weights)
            self._knots = seen, self._spots - seen

    def see(self, row: np.ndarray) -> np.ndarray:
        """O ponto olhado, em alturas de tela a partir do canto."""
        seen = _predict(row[None], self._middle, self._weights)
        if self._knots is not None:
            seen = _bend(seen, *self._knots)
        return seen[0] + self.bias

    def touch_up(self, rows: Sequence[np.ndarray], spots: Sequence[Point], aspect: float) -> bool:
        """Poucos pontos bastam para achar o quanto tudo saiu do lugar desde a calibração.

        Falso se cada ponto diz uma coisa: aí só calibrando de novo."""
        if not self.ready or len(rows) < 2:
            return False
        off = np.array([np.array(p) * (aspect, 1.0) - self.see(r) + self.bias
                        for r, p in zip(rows, spots, strict=True)])  # fmt: skip
        middle = np.median(off, axis=0)
        if np.linalg.norm(off - middle, axis=1).mean() > max(FAIR, 1.5 * self.error):
            return False
        self.bias = middle
        return True

    def learn(self, row: np.ndarray, spot: np.ndarray) -> None:
        """Quem clica olhava para lá: corrige o celular ou a cadeira que saiu do lugar."""
        miss = spot - self.see(row)
        if math.hypot(*miss) <= BIAS_NEAR:
            self.bias = np.clip(self.bias + BIAS * miss, -BIAS_MOST, BIAS_MOST)

    def export(self) -> dict:
        if not self.ready:
            return {}
        return {
            "error": round(self.error, 4),
            "bias": [round(float(v), 4) for v in self.bias],
            "rows": np.round(self._rows, 4).tolist(),
            "spots": np.round(self._spots, 4).tolist(),
            "bent": self._bent,
        }

    def restore(self) -> None:
        """Desiste da calibração nova: volta à guardada, se houver."""
        self.error, self.bias = math.inf, np.zeros(2)
        self._rows = self._spots = self._middle = self._weights = self._knots = None
        self._load()

    def save(self) -> None:
        if self._path is None or not self.ready:
            return
        try:
            self._path.write_text(json.dumps(self.export()), "utf-8")
        except OSError:
            log.warning("Não foi possível guardar a calibração do olhar", exc_info=True)

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            data = json.loads(self._path.read_text("utf-8"))
            a, y = np.array(data["rows"], float), np.array(data["spots"], float)
            if a.ndim != 2 or a.shape[1] != len(SCALE) or y.shape != (len(a), 2):
                raise ValueError("formato desconhecido")
            error, bias = float(data["error"]), np.array(data["bias"], float).reshape(2)
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("Calibração do olhar ilegível")
            return
        self.error, self.bias, self._bent = error, bias, bool(data.get("bent"))
        self._rows, self._spots = a, y
        self._solve()


def _solve(a: np.ndarray, y: np.ndarray) -> tuple[tuple[np.ndarray, np.ndarray], np.ndarray]:
    """Mínimos quadrados puxados para a geometria: poucos pontos não bastam para tudo."""
    middle = a.mean(axis=0), y.mean(axis=0)
    a, y = a - middle[0], y - middle[1]
    prior = np.stack([PRIOR_X, PRIOR_Y], axis=1)
    pull = np.diag((NOISE / LOOSE) ** 2)
    return middle, np.linalg.solve(a.T @ a + pull, a.T @ y + pull @ prior)


def _predict(a: np.ndarray, middle, weights: np.ndarray) -> np.ndarray:
    return (a - middle[0]) @ weights + middle[1]


# A conta é quase reta e o olho não: o que sobra varia devagar de um canto a outro da tela
BEND, STIFF = 0.22, 4.0  # alturas de tela; quantas medidas a correção pede para valer
WORTH = 0.95


def _bend(seen: np.ndarray, knots: np.ndarray, left: np.ndarray) -> np.ndarray:
    near = np.exp(-((seen[:, None] - knots[None]) ** 2).sum(axis=2) / (2 * BEND**2))
    return seen + near @ left / (near.sum(axis=1, keepdims=True) + STIFF)


def _held_out(a: np.ndarray, y: np.ndarray, groups: np.ndarray) -> tuple[np.ndarray, bool]:
    """O erro de cada medida prevista só com os outros grupos, e se vale a pena curvar."""
    straight, bent = np.empty_like(y), np.empty_like(y)
    for group in np.unique(groups):
        out = groups == group
        middle, weights = _solve(a[~out], y[~out])
        knots, seen = _predict(a[~out], middle, weights), _predict(a[out], middle, weights)
        straight[out] = seen - y[out]
        bent[out] = _bend(seen, knots, y[~out] - knots) - y[out]
    better = np.linalg.norm(bent, axis=1).mean() < WORTH * np.linalg.norm(straight, axis=1).mean()
    return (bent, True) if better else (straight, False)


# --- fixações ---

SACCADE = 0.09  # mais longe que isso do ponto fixado, o olho foi a outro lugar
SETTLED = 3  # leituras seguidas no lugar novo
STEADY_FOR = 0.7  # s somados numa fixação, para tirar o tremor da leitura
STALE = 0.5


class Watch:
    """Separa o olhar parado dos saltos: parado, a média tira o tremor; no salto, vai na hora."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.place: np.ndarray | None = None
        self.since = self.t = -math.inf
        self._near: deque[tuple[float, np.ndarray, np.ndarray]] = deque()
        self._away: list[tuple[float, np.ndarray, np.ndarray]] = []

    @property
    def row(self) -> np.ndarray | None:
        """As medidas desta fixação."""
        return np.median([r for _, _, r in self._near], axis=0) if self._near else None

    def update(self, t: float, seen: np.ndarray, row: np.ndarray, error: float) -> None:
        if t - self.t > STALE:
            self.reset()
        self.t = t
        reading = (t, seen, row)
        if self.place is not None and math.dist(seen, self.place) <= max(SACCADE, 0.8 * error):
            self._near.append(reading)
            self._away.clear()
            while self._near[0][0] < t - STEADY_FOR:
                self._near.popleft()
        else:
            self._away.append(reading)
            if len(self._away) < SETTLED:
                return
            recent = self._away[-SETTLED:]
            middle = np.median([p for _, p, _ in recent], axis=0)
            if max(math.dist(p, middle) for _, p, _ in recent) > max(SACCADE, 0.8 * error):
                return  # ainda em voo
            self._near, self.since = deque(recent), recent[0][0]
            self._away.clear()
        self.place = np.median([p for _, p, _ in self._near], axis=0)


# --- calibração ---

DOTS: tuple[Point, ...] = (
    (0.5, 0.5), (0.06, 0.08), (0.94, 0.08), (0.94, 0.92), (0.06, 0.92), (0.5, 0.08), (0.94, 0.5),
    (0.5, 0.92), (0.06, 0.5), (0.28, 0.3), (0.72, 0.3), (0.72, 0.7), (0.28, 0.7),
)  # fmt: skip
QUICK: tuple[Point, ...] = ((0.12, 0.5), (0.5, 0.15), (0.88, 0.75))
SETTLE, LOOK, LOOK_MOST = 0.75, 0.75, 3.0  # s até o olho chegar, s medindo e s de desistir
FOLLOW_FOR, TURN_FOR = 42.0, 7.0  # s seguindo o ponto; s girando a cabeça com o olho no centro
LEAD_IN = 1.0  # s com o ponto parado antes de sair
READINGS = 8
PARTS = 3  # cada ponto entra em pedaços, para o tremor da leitura também contar
BIN, BLOCK = 0.25, 3.0  # s de cada medida e de cada grupo seguindo o ponto
LAGS = np.arange(0.0, 0.45, 0.05)  # s em que o olho e o vídeo podem vir atrás do ponto
AGAIN = 4  # pontos repetidos onde a medida saiu pior


def _route() -> np.ndarray:
    """Vai e vem em linhas e depois em colunas: cada lugar é visto duas vezes, de dois jeitos."""
    low, high = 0.05, 0.95
    ends = [(0.5, 0.5), (0.5, low)]
    for i, y in enumerate(np.linspace(low, high, 5)):
        ends += [(low, y), (high, y)] if i % 2 == 0 else [(high, y), (low, y)]
    for i, x in enumerate(np.linspace(high, low, 5)):
        ends += [(x, high), (x, low)] if i % 2 == 0 else [(x, low), (x, high)]
    return np.array(ends)


ROUTE = _route()


def followed(spent: float, aspect: float) -> Point:
    """Onde o ponto está, a passo constante."""
    steps = np.linalg.norm(np.diff(ROUTE, axis=0) * (aspect, 1.0), axis=1)
    along = np.concatenate([[0.0], np.cumsum(steps)])
    part = min(max((spent - LEAD_IN) / (FOLLOW_FOR - LEAD_IN), 0.0), 1.0) * along[-1]
    return float(np.interp(part, along, ROUTE[:, 0])), float(np.interp(part, along, ROUTE[:, 1]))


@dataclass(frozen=True, slots=True)
class CourseView:
    phase: str  # wait, follow, dots, turn ou done
    dot: Point | None = None
    progress: float = 0.0  # deste ponto, ou da volta inteira em ``follow``
    step: int = 0
    seen: bool = True  # os olhos estão à vista
    verdict: str = ""  # good, fair, poor ou none (não deu para medir)
    error: float = 0.0
    before: Point | None = None  # de onde o ponto veio


class Course:
    """A calibração: seguir um ponto por toda a tela, repetir onde saiu pior e girar a cabeça.

    ``quick``: só três pontos, para corrigir o que saiu do lugar desde a última."""

    def __init__(self, sight: Sight, aspect: float, quick: bool = False) -> None:
        self._sight, self._aspect, self._quick = sight, aspect, quick
        self._rows: list[np.ndarray] = []
        self._spots: list[Point] = []
        self._groups: list[int] = []
        self._readings: list[np.ndarray] = []
        self._trail: list[tuple[float, np.ndarray]] = []
        self._dots: tuple[Point, ...] = QUICK if quick else ()
        self._step, self._since, self._seen = 0, 0.0, -math.inf
        self.view = CourseView("wait")

    def start(self, t: float) -> None:
        if self.view.phase == "wait":
            self._since = t
            if self._quick:
                self.view = CourseView("dots", self._dots[0])
            else:
                self.view = CourseView("follow", followed(0.0, self._aspect))

    def update(self, t: float, row: np.ndarray | None) -> None:
        """``row`` só quando há leitura nova."""
        if row is not None:
            self._seen = t
        phase, seen = self.view.phase, t - self._seen < 0.5
        if phase in ("wait", "done"):
            if phase == "wait":
                self.view = CourseView("wait", seen=seen)
            return
        spent = t - self._since
        if phase == "follow":
            self._follow(t, spent, row, seen)
            return
        if row is not None and spent >= SETTLE:
            self._readings.append(row)
        if phase == "turn":
            if spent >= TURN_FOR:
                self._keep(DOTS[0], len(self._readings) // 5)
                self._finish()
                return
            self.view = CourseView("turn", DOTS[0], spent / TURN_FOR, self._step, seen)
            return
        enough = len(self._readings) >= READINGS and spent >= SETTLE + LOOK
        if enough or spent >= LOOK_MOST:
            if len(self._readings) >= READINGS // 2:
                self._keep(self._dots[self._step], 1 if self._quick else PARTS)
            self._readings, self._since, self._step = [], t, self._step + 1
            if self._step == len(self._dots):
                if self._quick:
                    self._finish()
                else:
                    before = self._dots[-1]
                    self.view = CourseView("turn", DOTS[0], 0.0, self._step, seen, before=before)
                return
            spent = 0.0
        done = min(spent / (SETTLE + LOOK), 1.0)
        before = self._dots[self._step - 1] if self._step else DOTS[0]
        self.view = CourseView("dots", self._dots[self._step], done, self._step, seen,
                               before=before)  # fmt: skip

    def _follow(self, t: float, spent: float, row: np.ndarray | None, seen: bool) -> None:
        if row is not None and spent >= SETTLE:
            self._trail.append((spent, row))
        if spent < FOLLOW_FOR:
            place = followed(spent, self._aspect)
            self.view = CourseView("follow", place, spent / FOLLOW_FOR, 0, seen)
            return
        self._gather()
        self._dots = self._worst()
        self._readings, self._since = [], t
        self.view = CourseView("dots", self._dots[0], 0.0, 0, seen, before=tuple(ROUTE[-1]))

    def _gather(self) -> None:
        """O rastro em medidas de um quarto de segundo, descontado o atraso do olho."""
        bins: dict[int, list[tuple[float, np.ndarray]]] = {}
        for at, row in self._trail:
            bins.setdefault(int(at / BIN), []).append((at, row))
        kept = [found for found in bins.values() if len(found) >= 3]
        if len(kept) < 4 * FEWEST:
            return
        times = np.array([np.mean([at for at, _ in found]) for found in kept])
        rows = np.array([np.median([row for _, row in found], axis=0) for found in kept])

        def spots(lag: float) -> np.ndarray:
            return np.array([followed(at - lag, self._aspect) for at in times])

        def left(lag: float) -> float:
            goal = spots(lag) * (self._aspect, 1.0)
            return float(np.linalg.norm(_predict(rows, *_solve(rows, goal)) - goal, axis=1).mean())

        lag = min(LAGS, key=left)
        self._rows += list(rows)
        self._spots += [tuple(p) for p in spots(lag)]
        self._groups += [int(at / BLOCK) for at in times]

    def _worst(self) -> tuple[Point, ...]:
        """Os lugares em que mais falta medir."""
        trial = Sight()
        if not self._rows or not trial.fit(self._rows, self._spots, self._aspect, self._groups):
            return DOTS
        size = np.array((self._aspect, 1.0))
        places = np.array(self._spots) * size

        def miss(dot: Point) -> float:
            near = np.linalg.norm(places - np.array(dot) * size, axis=1) < 0.35
            return float(trial.misses[near].mean()) if near.any() else math.inf

        return tuple(sorted(DOTS[1:], key=miss, reverse=True)[:AGAIN])

    def _keep(self, spot: Point, parts: int) -> None:
        for part in np.array_split(np.array(self._readings), max(parts, 1)):
            if len(part):
                self._rows.append(np.median(part, axis=0))
                self._spots.append(spot)
                self._groups.append(1000 + self._step)

    def _finish(self) -> None:
        # Só troca a calibração antiga se a nova der certo
        sight = self._sight
        if self._quick:
            done = sight.touch_up(self._rows, self._spots, self._aspect)
        else:
            done = sight.fit(self._rows, self._spots, self._aspect, self._groups)
        if done:
            self.view = CourseView("done", verdict=sight.verdict, error=sight.error)
        else:
            self.view = CourseView("done", verdict="none")
