"""Medidas da mão a partir dos 21 pontos do MediaPipe, sem estado, e a histerese que
transforma essas medidas em estados discretos.

Os limiares citados nos comentários vieram de ~2.900 mãos reais (HaGRID v1/v2 e amostras
do MediaPipe) passadas pelo HandLandmarker. Unidades:
- distâncias de pinça: em comprimentos de palma (pulso até as juntas, ~9 cm);
- extensão dos dedos: 0 = enrolado no punho, 1 = esticado.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from airken.types import Hand

WRIST, THUMB_TIP, INDEX_TIP, MIDDLE_TIP = 0, 4, 8, 12
_MCP = np.array([5, 9, 13, 17])

# --- Limiares, em pares entrar/sair ---
FIST_ON, FIST_OFF = 0.25, 0.45  # punho real: p90 = 0,22; pinça com dedos dobrados: p2 = 0,35
FIST_LENGTH = 0.40
PINCH_MIN_OPENNESS = 0.30  # abaixo disto o polegar está perto do indicador porque é punho
SCROLL_UP_ON, SCROLL_UP_OFF = 0.62, 0.50  # indicador e médio esticados
# Anelar e mínimo só precisam estar MAIS dobrados que os outros dois: soltos, eles nunca
# chegam a fechar. Dois dedos juntos: p2 = 0,26; palma aberta: p98 = -0,01.
SCROLL_REL_ON, SCROLL_REL_OFF = 0.22, 0.10
# Pontas do indicador e do médio, em palmas. Juntos: p95 = 0,30; em V: p5 = 0,39.
PAIR_ON, PAIR_OFF = 0.32, 0.42
PALM_EXT_ON, PALM_EXT_OFF = 0.72, 0.60
PALM_EXT_EASED = 0.15  # a mão cansada não estica os dedos
PALM_FACING_ON, PALM_FACING_OFF = 0.35, 0.20
PALM_UPRIGHT = 0.25  # em palmas; aceita a mão bem inclinada
PALM_THUMB = 0.50  # polegar afastado; um "ok" bem aberto também tem os dedos esticados
MIDDLE_FREE = 0.50  # médio solto o bastante para tocar o polegar de propósito
SIDE_SURE = 0.25  # curvatura que basta para contradizer o rótulo esquerda/direita


@dataclass(frozen=True, slots=True, eq=False)
class HandFeatures:
    anchor: tuple[float, float]  # imagem normalizada; ponto que move o cursor
    scale: float  # alturas de imagem por metro
    fingers: tuple[float, float, float, float]  # extensão: indicador, médio, anelar, mínimo
    openness: float  # 0 punho .. 1 aberta; um único dedo esticado já conta como aberta
    pinch_index: float
    pinch_middle: float
    side: float  # do polegar à lateral do indicador
    pair: float  # distância entre as pontas do indicador e do médio
    facing: float  # 1 = palma de frente para a câmera, -1 = dorso
    upright: float  # em palmas: 1 = dedos para cima, -1 = para baixo, 0 = para a câmera
    length: float  # em palmas: comprimento da palma visto na imagem; ~0 = aponta para a câmera


def extract(hand: Hand, aspect: float) -> HandFeatures | None:
    """None quando os pontos são inválidos ou degenerados."""
    image = np.asarray(hand.points, dtype=float)[:, :2] * (aspect, 1.0)
    world = np.asarray(hand.world, dtype=float)
    if not (np.isfinite(image).all() and np.isfinite(world).all()):
        return None

    # Escala por todos os pontos contra o modelo 3D: não encolhe quando a mão inclina
    # nem quando fecha, ao contrário de medir a palma na imagem.
    flat = world[:, :2] - world[:, :2].mean(axis=0)
    spread = float(np.linalg.norm(flat))
    scale = float(np.linalg.norm(image - image.mean(axis=0))) / spread if spread > 1e-3 else 0.0
    palm = float(np.linalg.norm(world[[5, 9, 17]] - world[WRIST], axis=1).mean())
    if scale < 1e-3 or palm < 1e-3:
        return None

    fingers = tuple(_extension(world, mcp) for mcp in _MCP)
    up = image[9] - image[WRIST]

    # Juntas quase não se mexem ao pinçar ou fechar a mão; o pulso amortece o giro que
    # acompanha o fechamento do punho.
    anchor = 0.75 * image[_MCP].mean(axis=0) + 0.25 * image[WRIST]
    return HandFeatures(
        anchor=(float(anchor[0]) / aspect, float(anchor[1])),
        scale=scale,
        fingers=fingers,
        openness=max(sum(fingers) / 4, max(fingers) - 0.10),
        pinch_index=_gap(image, world, THUMB_TIP, INDEX_TIP, scale, palm),
        pinch_middle=_gap(image, world, THUMB_TIP, MIDDLE_TIP, scale, palm),
        side=_beside(image, world, scale, palm),
        pair=_gap(image, world, INDEX_TIP, MIDDLE_TIP, scale, palm),
        facing=_facing(world, palm, hand.side),
        upright=float(-up[1]) / scale / palm,
        length=float(np.linalg.norm(up)) / scale / palm,
    )


def _facing(world: np.ndarray, palm: float, side: str) -> float:
    """Palma ou dorso. O rótulo da mão oscila em vista oblíqua, mas dedos e polegar sempre
    ficam do lado da palma: só quando essa curvatura é fraca o rótulo decide."""
    normal = np.cross(world[5] - world[WRIST], world[17] - world[WRIST])
    normal /= max(float(np.linalg.norm(normal)), 1e-9)
    curl = (world[[8, 12, 16, 20]] - world[_MCP]).mean(axis=0) + world[THUMB_TIP] - world[WRIST]
    inward = float(normal @ curl) / palm
    if abs(inward) > SIDE_SURE:
        return float(normal[2]) * (-1.0 if inward > 0 else 1.0)
    return float(normal[2]) * (1.0 if side == "right" else -1.0)


def _extension(world: np.ndarray, mcp: int) -> float:
    """Média de dois sinais: alcance a partir do pulso e retidão do dedo.

    Sozinho, cada um falha: o alcance confunde pinça com punho e a retidão confunde
    dedo dobrado só na base com dedo esticado.
    """
    joints = world[mcp : mcp + 4]
    bones = float(np.linalg.norm(np.diff(joints, axis=0), axis=1).sum())
    straight = float(np.linalg.norm(joints[3] - joints[0])) / max(bones, 1e-6)
    base = float(np.linalg.norm(joints[0] - world[WRIST]))
    reach = float(np.linalg.norm(joints[3] - world[WRIST])) / max(base, 1e-6)
    return ((straight + reach) / 2 - 0.6) / 0.8


def _gap(image: np.ndarray, world: np.ndarray, a: int, b: int, scale: float, palm: float) -> float:
    """Distância entre duas pontas. A imagem é bem mais precisa que a profundidade estimada; o
    3D entra com meio peso só para barrar pontas alinhadas com a câmera sem se tocarem."""
    flat = float(np.linalg.norm(image[a] - image[b])) / scale
    deep = float(np.linalg.norm(world[a] - world[b]))
    return max(flat, 0.5 * deep) / palm


def _beside(image: np.ndarray, world: np.ndarray, scale: float, palm: float) -> float:
    """Do polegar aos dois primeiros ossos do indicador, com a mesma mistura de ``_gap``."""

    def away(points: np.ndarray) -> float:
        found = math.inf
        for a, b in ((points[5], points[6]), (points[6], points[7])):
            bone = b - a
            part = float((points[THUMB_TIP] - a) @ bone) / max(float(bone @ bone), 1e-12)
            spot = a + bone * min(max(part, 0.0), 1.0)
            found = min(found, float(np.linalg.norm(points[THUMB_TIP] - spot)))
        return found

    return max(away(image) / scale, 0.5 * away(world)) / palm


def is_palm(f: HandFeatures, held: bool, ease: float = 0.0) -> bool:
    ext, facing = (PALM_EXT_OFF, PALM_FACING_OFF) if held else (PALM_EXT_ON, PALM_FACING_ON)
    return (
        min(f.fingers) > ext - PALM_EXT_EASED * ease
        and f.facing > facing
        and f.upright > PALM_UPRIGHT
        and f.pinch_index > PALM_THUMB
    )


def is_fist(f: HandFeatures, held: bool) -> bool:
    if held:
        return f.openness < FIST_OFF
    # Apontar direto para a câmera encurta os dedos e o modelo vê um punho (40% das fotos).
    return f.openness < FIST_ON and f.length > FIST_LENGTH


def is_scroll(f: HandFeatures, held: bool) -> bool:
    """Indicador e médio esticados e JUNTOS; separados, continuam apontando."""
    if held:
        up, rel, pair = SCROLL_UP_OFF, SCROLL_REL_OFF, PAIR_OFF
    else:
        up, rel, pair = SCROLL_UP_ON, SCROLL_REL_ON, PAIR_ON
    index, middle, ring, pinky = f.fingers
    straight = min(index, middle)
    return straight > up and straight - max(ring, pinky) > rel and f.pair < pair


class Latch:
    """Estado que só muda após dois quadros E um tempo mínimo de confirmação.

    O tempo sozinho deixaria passar um quadro ruim a 20 fps; a contagem sozinha seria
    curta demais a 60 fps.
    """

    def __init__(self, on_seconds: float, off_seconds: float):
        self._delays = (on_seconds, off_seconds)
        self.reset()

    def reset(self, state: bool = False) -> None:
        self.state = state
        self.since: float | None = None  # começo da confirmação em curso

    @property
    def pending(self) -> bool:
        return self.since is not None

    def update(self, t: float, raw: bool, seconds: float | None = None) -> bool:
        """True no quadro em que o estado muda. ``seconds`` troca o tempo de confirmação."""
        if raw == self.state:
            self.since = None
            return False
        if self.since is None:
            self.since = t
            return False
        delay = self._delays[self.state] if seconds is None else seconds
        if t - self.since < delay - 1e-6:
            return False
        self.state, self.since = raw, None
        return True
