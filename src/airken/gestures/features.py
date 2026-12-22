"""Medidas da mão a partir dos 21 pontos do MediaPipe, sem estado, e a histerese que
transforma essas medidas em estados discretos.

Os limiares citados nos comentários vieram de ~2.900 mãos reais (HaGRID v1/v2 e amostras
do MediaPipe) passadas pelo HandLandmarker. Unidades:
- distâncias de pinça: em comprimentos de palma (pulso até as juntas, ~9 cm);
- extensão dos dedos: 0 = enrolado no punho, 1 = esticado.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from airken.types import Hand

WRIST, THUMB_TIP, INDEX_TIP, MIDDLE_TIP = 0, 4, 8, 12
_MCP = np.array([5, 9, 13, 17])

# --- Limiares, em pares entrar/sair ---
PINCH_ON, PINCH_OFF = 0.35, 0.50  # "ok" real: p90 = 0,37; mão aberta: p2 = 0,77
RIGHT_ON, RIGHT_OFF = 0.35, 0.50
FIST_ON, FIST_OFF = 0.25, 0.45  # punho real: p90 = 0,22; pinça com dedos dobrados: p2 = 0,35
PINCH_MIN_OPENNESS = 0.30  # abaixo disto o polegar está perto do indicador porque é punho
SCROLL_UP_ON, SCROLL_UP_OFF = 0.72, 0.60  # indicador e médio
SCROLL_DOWN_ON, SCROLL_DOWN_OFF = 0.60, 0.72  # anelar e mínimo
PALM_EXT_ON, PALM_EXT_OFF = 0.80, 0.70
PALM_FACING_ON, PALM_FACING_OFF = 0.65, 0.45
PALM_UPRIGHT = 0.30  # cosseno; aceita a mão inclinada até ~70 graus
# Ao apontar, o polegar encosta no médio dobrado. O clique direito exige médio e anelar soltos;
# com só o médio, 5% das fotos reais de "um dedo" passavam por clique direito.
MIDDLE_FREE = 0.45


@dataclass(frozen=True, slots=True, eq=False)
class HandFeatures:
    anchor: tuple[float, float]  # imagem normalizada; ponto que move o cursor
    scale: float  # alturas de imagem por metro
    fingers: tuple[float, float, float, float]  # extensão: indicador, médio, anelar, mínimo
    openness: float  # 0 punho .. 1 aberta; um único dedo esticado já conta como aberta
    pinch_index: float
    pinch_middle: float
    facing: float  # 1 = palma de frente para a câmera, -1 = dorso
    upright: float  # 1 = dedos para cima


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
    normal = np.cross(world[5] - world[WRIST], world[17] - world[WRIST])
    facing = float(normal[2] / max(np.linalg.norm(normal), 1e-9))
    up = image[9] - image[WRIST]

    # Juntas quase não se mexem ao pinçar ou fechar a mão; o pulso amortece o giro que
    # acompanha o fechamento do punho.
    anchor = 0.75 * image[_MCP].mean(axis=0) + 0.25 * image[WRIST]
    return HandFeatures(
        anchor=(float(anchor[0]) / aspect, float(anchor[1])),
        scale=scale,
        fingers=fingers,
        openness=max(sum(fingers) / 4, max(fingers) - 0.10),
        pinch_index=_gap(image, world, INDEX_TIP, scale, palm),
        pinch_middle=_gap(image, world, MIDDLE_TIP, scale, palm),
        facing=facing if hand.side == "right" else -facing,
        upright=float(-up[1] / max(np.linalg.norm(up), 1e-9)),
    )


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


def _gap(image: np.ndarray, world: np.ndarray, tip: int, scale: float, palm: float) -> float:
    """Distância polegar-ponta. A imagem é bem mais precisa que a profundidade estimada; o
    3D entra com meio peso só para barrar pontas alinhadas com a câmera sem se tocarem."""
    flat = float(np.linalg.norm(image[THUMB_TIP] - image[tip])) / scale
    deep = float(np.linalg.norm(world[THUMB_TIP] - world[tip]))
    return max(flat, 0.5 * deep) / palm


def is_palm(f: HandFeatures, held: bool) -> bool:
    ext, facing = (PALM_EXT_OFF, PALM_FACING_OFF) if held else (PALM_EXT_ON, PALM_FACING_ON)
    return (
        min(f.fingers) > ext
        and f.facing > facing
        and f.upright > PALM_UPRIGHT
        and f.pinch_index > PINCH_OFF  # um "ok" bem aberto também tem os dedos esticados
    )


def is_fist(f: HandFeatures, held: bool) -> bool:
    return f.openness < (FIST_OFF if held else FIST_ON)


def is_scroll(f: HandFeatures, held: bool) -> bool:
    up, down = (SCROLL_UP_OFF, SCROLL_DOWN_OFF) if held else (SCROLL_UP_ON, SCROLL_DOWN_ON)
    index, middle, ring, pinky = f.fingers
    return min(index, middle) > up and max(ring, pinky) < down and f.pinch_index > PINCH_ON


def is_right_pinch(f: HandFeatures, held: bool) -> bool:
    if held:
        return f.pinch_middle < RIGHT_OFF
    return (
        f.pinch_middle < RIGHT_ON
        and f.pinch_index > f.pinch_middle + 0.20
        and min(f.fingers[1], f.fingers[2]) > MIDDLE_FREE
    )


def is_left_pinch(f: HandFeatures) -> bool:
    """Só a entrada; a saída depende do histórico da pinça e fica no motor."""
    middle_closer = f.fingers[1] > MIDDLE_FREE and f.pinch_index > f.pinch_middle + 0.05
    return f.pinch_index < PINCH_ON and f.openness > PINCH_MIN_OPENNESS and not middle_closer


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
        self._since: float | None = None

    @property
    def pending(self) -> bool:
        return self._since is not None

    def update(self, t: float, raw: bool, off_seconds: float | None = None) -> bool:
        """True no quadro em que o estado muda."""
        if raw == self.state:
            self._since = None
            return False
        if self._since is None:
            self._since = t
            return False
        delay = self._delays[1] if self.state else self._delays[0]
        if self.state and off_seconds is not None:
            delay = off_seconds
        if t - self._since < delay - 1e-6:
            return False
        self.state, self._since = raw, None
        return True
