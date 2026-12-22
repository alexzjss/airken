"""Gestos ensinados pela pessoa: uma pose da mão, mostrada três vezes.

Cada pose vira 14 medidas que não dependem do tamanho nem do lugar da mão. Comparar é medir a
distância entre duas dessas listas, em "folgas": 1 é o quanto a mesma pose costuma variar.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from airken import handmodel as model
from airken.catalog import HORNS, PINKY, SIDE, THREE
from airken.gestures.features import extract
from airken.types import Hand, HandFrame

ENTER, KEEP = 1.0, 1.35  # folgas para reconhecer e para continuar reconhecendo
APART = 1.2  # folgas; mais perto que isto, duas poses se confundem
SHOTS = 3
STILL_SECONDS = 0.7
STILL = 0.45  # folgas entre um quadro e a média recente
AWAY_SECONDS = 0.35
_TIPS = (8, 12, 16, 20)
_FOLGA = np.array(
    [0.20] * 4  # dedos esticados
    + [0.30] * 4  # polegar a cada ponta
    + [0.25, 0.30]  # polegar às juntas do indicador e do mínimo
    + [0.22] * 3  # entre pontas vizinhas
    + [0.45] * 2  # para onde a mão aponta
    + [0.80]  # palma ou dorso
)

# O que a mão faz o tempo todo: um gesto próprio não pode parecer com nada disto
EVERYDAY = {
    "Palma aberta": (model.OPEN,),
    "Mão relaxada": (model.LOOSE, model.LOOSE_V),
    "Apontar": (model.POINT,),
    "Pinça": (model.PINCH, model.GRIP, model.POINT_PINCH, model.LOOSE_TAP),
    "Polegar no médio": (model.MIDDLE_PINCH, model.LOOSE_MIDDLE),
    "Dois dedos juntos": (model.TWO, model.LOOSE_TWO),
    "Mão fechada": (model.FIST,),
    "Mira fina": (SIDE,),
    "Indicador e mínimo": (HORNS,),
    "Três dedos": (THREE,),
    "Só o mínimo": (PINKY,),
}


def describe(hand: Hand, aspect: float) -> tuple[float, ...] | None:
    f = extract(hand, aspect)
    if f is None:
        return None
    world = np.asarray(hand.world, dtype=float)
    palm = float(np.linalg.norm(world[[5, 9, 17]] - world[0], axis=1).mean())

    def gap(a: int, b: int) -> float:
        return float(np.linalg.norm(world[a] - world[b])) / palm

    up = (np.asarray(hand.points)[9, :2] - np.asarray(hand.points)[0, :2]) * (aspect, 1.0)
    up = up / max(float(np.linalg.norm(up)), 1e-6) * min(f.length, 1.0)
    side = -1.0 if hand.side == "left" else 1.0
    return (
        *(min(max(value, 0.0), 1.0) for value in f.fingers),
        *(gap(4, tip) for tip in _TIPS),
        gap(4, 5),
        gap(4, 17),
        *(gap(a, b) for a, b in zip(_TIPS, _TIPS[1:], strict=False)),
        float(up[0]) * side,
        float(up[1]),
        f.facing,
    )


def distance(a: Sequence[float], b: Sequence[float]) -> float:
    """Em folgas. Um único dedo diferente já basta para separar: conta o pior, não só a média."""
    off = np.abs(np.asarray(a) - np.asarray(b)) / _FOLGA
    return float(0.5 * math.sqrt(float((off**2).mean())) + 0.35 * off.max())


@lru_cache(maxsize=1)
def _everyday() -> tuple[tuple[str, tuple[float, ...]], ...]:
    return tuple(
        (name, describe(_as_hand(model.joints(pose)), 1.0))
        for name, poses in EVERYDAY.items()
        for pose in poses
    )


def _as_hand(world: np.ndarray) -> Hand:
    points = np.column_stack([0.5 + 3 * world[:, 0], 0.7 + 3 * world[:, 1], 3 * world[:, 2]])
    return Hand("right", 1.0, points.astype(np.float32), world.astype(np.float32))


def clash(shape: Sequence[float], others: Sequence[tuple[str, Sequence[float]]] = ()) -> str:
    """Nome do gesto com que este se confundiria; vazio se é diferente de todos."""
    known = [*_everyday(), *others]
    name, near = min(((n, distance(shape, s)) for n, s in known), key=lambda pair: pair[1])
    return name if near < APART else ""


def recognise(
    shape: Sequence[float], known: Sequence[tuple[str, Sequence[float]]], held: str = ""
) -> str:
    """O gesto próprio que mais se parece, se nenhum gesto comum se parecer mais."""
    best, near = "", math.inf
    for name, own in known:
        away = distance(shape, own) / (KEEP if name == held else ENTER)
        if away < min(near, 1.0):
            best, near = name, away
    if best and min(distance(shape, s) for _, s in _everyday()) < near:
        return ""
    return best


@dataclass(frozen=True, slots=True)
class LessonState:
    shots: int = 0
    progress: float = 0.0  # da vez atual
    text: str = "Faça o gesto e segure"
    clash: str = ""
    points: tuple[tuple[float, float], ...] = ()
    shape: tuple[float, ...] = ()  # preenchida quando terminou


class Teacher:
    """Aprende uma pose: três vezes, parada, com a mão desfeita no meio."""

    def __init__(self, others: Sequence[tuple[str, Sequence[float]]] = ()) -> None:
        self._others = tuple(others)
        self._shots: list[tuple[float, ...]] = []
        self._run: list[tuple[float, tuple[float, ...], np.ndarray]] = []
        self._points: list[np.ndarray] = []
        self._away_since: float | None = None
        self._resting = False  # esperando a mão se desfazer antes da próxima vez
        self.state = LessonState()

    def update(self, frame: HandFrame) -> LessonState:
        if self.state.shape or self.state.clash:
            return self.state
        hand = frame.hands[0] if len(frame.hands) == 1 else None
        shape = describe(hand, frame.aspect) if hand else None
        if self._resting:
            self._rest(frame.t, shape)
            return self.state
        if shape is None:
            self._run.clear()
            self._say("Mostre uma mão só" if frame.hands else "Faça o gesto e segure")
            return self.state
        if self._run:
            middle = np.mean([s for _, s, _ in self._run], axis=0)
            if distance(shape, middle) > STILL:
                self._run.clear()
        self._run.append((frame.t, shape, _flat(hand)))
        held = frame.t - self._run[0][0]
        if held < STILL_SECONDS or len(self._run) < 5:
            self._say("Segure assim", min(held / STILL_SECONDS, 0.99))
            return self.state
        self._keep()
        return self.state

    def _keep(self) -> None:
        shape = tuple(np.mean([s for _, s, _ in self._run], axis=0).tolist())
        points = np.mean([p for _, _, p in self._run], axis=0)
        self._run.clear()
        if self._shots and distance(shape, self._shots[0]) > ENTER:
            self._shots, self._points = [], []
            self._resting, self._away_since = True, None
            self._say("Ficou diferente da primeira vez. Vamos de novo: solte a mão")
            return
        self._shots.append(shape)
        self._points.append(points)
        if found := clash(shape, self._others):
            self.state = LessonState(clash=found, text=f"Parece demais com “{found}”")
            return
        if len(self._shots) == SHOTS:
            mean = tuple(np.mean(self._shots, axis=0).tolist())
            drawn = tuple(map(tuple, np.mean(self._points, axis=0).round(4).tolist()))
            self.state = LessonState(SHOTS, 1.0, "Aprendido", points=drawn, shape=mean)
            return
        self._resting, self._away_since = True, None
        self._say("Boa. Agora desfaça a mão")

    def _rest(self, t: float, shape: tuple[float, ...] | None) -> None:
        last = self._shots[-1] if self._shots else None
        if shape is not None and last is not None and distance(shape, last) < APART:
            self._away_since = None
            return
        if self._away_since is None:
            self._away_since = t
        if t - self._away_since >= AWAY_SECONDS:
            self._resting = False
            self._say("Faça o gesto outra vez" if self._shots else "Faça o gesto e segure")

    def _say(self, text: str, progress: float = 0.0) -> None:
        self.state = LessonState(len(self._shots), progress, text)


def _flat(hand: Hand) -> np.ndarray:
    """A mão como a câmera a vê, em metros e em volta do meio, para o desenho do cartão."""
    world = np.asarray(hand.world, dtype=float)[:, :2]
    if hand.side == "left":
        world = world * (-1, 1)
    return world - (world.min(axis=0) + world.max(axis=0)) / 2
