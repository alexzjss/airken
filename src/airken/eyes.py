"""O olhar como cursor: a calibração, a estimativa e a vez de cada um, olhos ou mão.

Uma câmera comum erra o ponto olhado por alguns centímetros, e o olho nunca para. Por isso o
olhar só leva o cursor até perto, um elemento conhecido o segura, e a mão corrige o resto.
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
        self._middle = self._weights = None
        self._load()

    @property
    def ready(self) -> bool:
        return self._weights is not None

    @property
    def verdict(self) -> str:
        return "good" if self.error <= GOOD else "fair" if self.error <= FAIR else "poor"

    def fit(self, rows: Sequence[np.ndarray], spots: Sequence[Point], aspect: float) -> bool:
        """``spots`` em frações da tela. O erro vem de prever cada ponto só com os outros."""
        if len({tuple(spot) for spot in spots}) < FEWEST:
            return False
        a, y = np.array(rows, float), np.array(spots, float) * (aspect, 1.0)
        misses = []
        for spot in np.unique(y, axis=0):
            out = (y == spot).all(axis=1)
            middle, weights = _solve(a[~out], y[~out])
            seen = np.median(_predict(a[out], middle, weights), axis=0)
            misses.append(math.dist(seen, spot))
        self.error = float(np.mean(misses))
        self._rows, self._spots = a, y
        self._middle, self._weights = _solve(a, y)
        self.bias = np.zeros(2)
        return True

    def see(self, row: np.ndarray) -> np.ndarray:
        """O ponto olhado, em alturas de tela a partir do canto."""
        return _predict(row[None], self._middle, self._weights)[0] + self.bias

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
        }

    def restore(self) -> None:
        """Desiste da calibração nova: volta à guardada, se houver."""
        self.error, self.bias = math.inf, np.zeros(2)
        self._rows = self._spots = self._middle = self._weights = None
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
            weights = _solve(a, y)
            self.error, self.bias = float(data["error"]), np.array(data["bias"], float).reshape(2)
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("Calibração do olhar ilegível")
            return
        self._rows, self._spots = a, y
        self._middle, self._weights = weights


def _solve(a: np.ndarray, y: np.ndarray) -> tuple[tuple[np.ndarray, np.ndarray], np.ndarray]:
    """Mínimos quadrados puxados para a geometria: poucos pontos não bastam para tudo."""
    middle = a.mean(axis=0), y.mean(axis=0)
    a, y = a - middle[0], y - middle[1]
    prior = np.stack([PRIOR_X, PRIOR_Y], axis=1)
    pull = np.diag((NOISE / LOOSE) ** 2)
    return middle, np.linalg.solve(a.T @ a + pull, a.T @ y + pull @ prior)


def _predict(a: np.ndarray, middle, weights: np.ndarray) -> np.ndarray:
    return (a - middle[0]) @ weights + middle[1]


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


# --- olhos ou mão ---

HAND_MOVES = 0.012  # m: daí em diante é a mão que corrige
CALM, CALM_FOR = 0.05, 0.25  # m/s e s de mão parada para os olhos voltarem a levar
DRIFT = 0.8  # s em que a mão parada acomoda o repouso
CLOSING = 0.35  # pinça a caminho: o olho costuma sair antes de os dedos se tocarem


class Lead:
    """Quem leva o cursor. Os olhos, até a mão andar; a mão, até o olhar ir para longe."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.by_eyes = True
        self._home: np.ndarray | None = None
        self._left: np.ndarray | None = None  # para onde se olhava quando a mão assumiu
        self._calm: float | None = None
        self._t = -math.inf

    def rest(self) -> None:
        """Clicou ou rolou: a mão parte de onde estiver."""
        self._home = self._calm = None

    def update(
        self,
        t: float,
        gaze: np.ndarray | None,
        cursor: np.ndarray,
        hand: np.ndarray,
        speed: float,
        closing: float,
        error: float,
    ) -> np.ndarray | None:
        """Para onde o olhar leva o cursor agora; ``None`` deixa como está."""
        dt, self._t = min(max(t - self._t, 0.0), 0.1), t
        if self._home is None:
            self._home = hand
        self._calm = None if speed > CALM else self._calm if self._calm is not None else t
        far = max(0.14, 2.0 * error)
        if self.by_eyes:
            if math.dist(hand, self._home) > HAND_MOVES:
                self.by_eyes, self._left = False, gaze if gaze is not None else cursor
                return None
            if speed <= CALM:
                self._home = self._home + (hand - self._home) * (1.0 - math.exp(-dt / DRIFT))
        else:
            calm = self._calm is not None and t - self._calm >= CALM_FOR
            if gaze is None or not calm:
                return None
            if min(math.dist(gaze, self._left), math.dist(gaze, cursor)) < far:
                return None
            self.by_eyes, self._home = True, hand
        if gaze is None or closing > CLOSING:
            return None
        return gaze


# --- calibração ---

DOTS: tuple[Point, ...] = (
    (0.5, 0.5), (0.06, 0.08), (0.94, 0.08), (0.94, 0.92), (0.06, 0.92), (0.5, 0.08), (0.94, 0.5),
    (0.5, 0.92), (0.06, 0.5), (0.28, 0.3), (0.72, 0.3), (0.72, 0.7), (0.28, 0.7),
)  # fmt: skip
SETTLE, LOOK, LOOK_MOST = 0.75, 0.75, 3.0  # s até o olho chegar, s medindo e s de desistir
TURN_FOR = 5.0  # s girando a cabeça com o olho no centro
READINGS = 8
PARTS = 3  # cada ponto entra em pedaços, para o tremor da leitura também contar


@dataclass(frozen=True, slots=True)
class CourseView:
    phase: str  # wait, dots, turn ou done
    dot: Point | None = None
    progress: float = 0.0  # deste ponto
    step: int = 0
    seen: bool = True  # os olhos estão à vista
    verdict: str = ""  # good, fair, poor ou none (não deu para medir)
    error: float = 0.0


class Course:
    """A calibração: treze pontos e, por fim, a cabeça girando com o olho parado."""

    def __init__(self, sight: Sight, aspect: float) -> None:
        self._sight, self._aspect = sight, aspect
        self._rows: list[np.ndarray] = []
        self._spots: list[Point] = []
        self._readings: list[np.ndarray] = []
        self._step, self._since, self._seen = 0, 0.0, -math.inf
        self.view = CourseView("wait")

    def start(self, t: float) -> None:
        if self.view.phase == "wait":
            self._since = t
            self.view = CourseView("dots", DOTS[0])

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
        if row is not None and spent >= SETTLE:
            self._readings.append(row)
        if phase == "turn":
            if spent >= TURN_FOR:
                self._keep(DOTS[0], len(self._readings) // 5)
                self._finish()
                return
            self.view = CourseView("turn", DOTS[0], spent / TURN_FOR, len(DOTS), seen)
            return
        enough = len(self._readings) >= READINGS and spent >= SETTLE + LOOK
        if enough or spent >= LOOK_MOST:
            if len(self._readings) >= READINGS // 2:
                self._keep(DOTS[self._step], PARTS)
            self._readings, self._since, self._step = [], t, self._step + 1
            if self._step == len(DOTS):
                self.view = CourseView("turn", DOTS[0], 0.0, self._step, seen)
                return
            spent = 0.0
        done = min(spent / (SETTLE + LOOK), 1.0)
        self.view = CourseView("dots", DOTS[self._step], done, self._step, seen)

    def _keep(self, spot: Point, parts: int) -> None:
        for part in np.array_split(np.array(self._readings), max(parts, 1)):
            if len(part):
                self._rows.append(np.median(part, axis=0))
                self._spots.append(spot)

    def _finish(self) -> None:
        # Só troca a calibração antiga se a nova der certo
        if self._sight.fit(self._rows, self._spots, self._aspect):
            self.view = CourseView("done", verdict=self._sight.verdict, error=self._sight.error)
        else:
            self.view = CourseView("done", verdict="none")
