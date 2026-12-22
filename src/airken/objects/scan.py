"""Papel, livro ou código mostrado à câmera vira imagem reta ou texto. Tudo na memória."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import cv2  # vem junto com o mediapipe
import numpy as np

SIDE = 640  # px da imagem em que se procura
SMALLEST = 0.10  # da área da imagem
STEADY, STEADY_FOR = 0.018, 0.7  # frações da imagem; s parado para valer
GIVE_UP = 25.0
MAX_SIDE = 2400  # px do resultado


@dataclass(frozen=True, slots=True)
class Found:
    kind: str  # "code" ou "sheet"
    text: str = ""
    image: np.ndarray | None = None  # RGB


def find_sheet(rgb: np.ndarray) -> np.ndarray | None:
    """Os quatro cantos, em frações da imagem, em sentido horário a partir do de cima à esquerda."""
    height, width = rgb.shape[:2]
    scale = min(SIDE / max(height, width), 1.0)
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (5, 5), 0)
    _, bright = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # O texto e os dedos furam a folha: fecha os buracos antes de procurar o contorno
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    edges = cv2.dilate(cv2.Canny(gray, 40, 120), np.ones((3, 3), np.uint8))
    best, most = None, SMALLEST * gray.size
    for mask in (bright, edges):
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for contour in contours:
            if cv2.contourArea(contour) < most:
                continue
            hull = cv2.convexHull(contour)
            area = cv2.contourArea(hull)
            corners = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
            if len(corners) != 4 or area <= most or cv2.contourArea(contour) < 0.85 * area:
                continue
            quad = _ordered(corners.reshape(4, 2).astype(np.float32))
            if _is_sheet(quad, gray.shape):
                best, most = quad, area
    return None if best is None else best / (gray.shape[1], gray.shape[0])


def _ordered(points: np.ndarray) -> np.ndarray:
    middle = points.mean(axis=0)
    angles = np.arctan2(points[:, 1] - middle[1], points[:, 0] - middle[0])
    points = points[np.argsort(angles)]
    return np.roll(points, -int(points.sum(axis=1).argmin()), axis=0)


def _is_sheet(quad: np.ndarray, shape: tuple[int, int]) -> bool:
    height, width = shape
    edge = 3
    x, y = quad[:, 0], quad[:, 1]
    outside = (x < edge) | (y < edge) | (x > width - 1 - edge) | (y > height - 1 - edge)
    if outside.sum() > 1:  # é a parede ou a própria imagem, não uma folha
        return False
    for i in range(4):
        a, b = quad[i - 1] - quad[i], quad[(i + 1) % 4] - quad[i]
        cosine = float(a @ b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-6)
        if abs(cosine) > math.cos(math.radians(50)):
            return False
    return True


def straighten(rgb: np.ndarray, quad: np.ndarray) -> np.ndarray:
    """A folha vista de frente, com a sombra tirada."""
    height, width = rgb.shape[:2]
    corners = (quad * (width, height)).astype(np.float32)
    sides = [float(np.linalg.norm(corners[i] - corners[(i + 1) % 4])) for i in range(4)]
    wide, tall = max(sides[0], sides[2]), max(sides[1], sides[3])
    zoom = min(MAX_SIDE / max(wide, tall), 2.0)  # ampliar um pouco ajuda a ler
    size = (max(round(wide * zoom), 8), max(round(tall * zoom), 8))
    target = np.array(
        [(0, 0), (size[0] - 1, 0), (size[0] - 1, size[1] - 1), (0, size[1] - 1)], np.float32
    )
    turn = cv2.getPerspectiveTransform(corners, target)
    flat = cv2.warpPerspective(rgb, turn, size, flags=cv2.INTER_CUBIC)
    trim = max(round(0.006 * max(size)), 1)  # o contorno sempre traz um fio do fundo
    return _even_light(flat[trim:-trim, trim:-trim])


def _even_light(rgb: np.ndarray) -> np.ndarray:
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    if np.percentile(gray, 60) < 90:
        return rgb  # capa escura ou foto: não há papel branco para nivelar
    small = cv2.resize(gray, None, fx=0.25, fy=0.25, interpolation=cv2.INTER_AREA)
    size = max(min(small.shape) // 6 | 1, 3)
    light = cv2.medianBlur(cv2.dilate(small, np.ones((5, 5), np.uint8)), min(size, 255))
    light = cv2.resize(light, (gray.shape[1], gray.shape[0])).astype(np.float32)
    gain = np.clip(245.0 / np.maximum(light, 60), 1.0, 2.5)[..., None]
    return np.clip(rgb.astype(np.float32) * gain, 0, 255).astype(np.uint8)


def read_code(rgb: np.ndarray) -> str:
    try:
        text, *_ = cv2.QRCodeDetector().detectAndDecode(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    except cv2.error:  # alguns códigos cortados na borda
        return ""
    return text


def scan_photo(rgb: np.ndarray) -> Found:
    """Uma foto já tirada: se não há folha nela, vale inteira."""
    if text := read_code(rgb):
        return Found("code", text)
    quad = find_sheet(rgb)
    return Found("sheet", image=rgb if quad is None else straighten(rgb, quad))


def png(rgb: np.ndarray) -> bytes:
    done, data = cv2.imencode(".png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
    if not done:
        raise ValueError("imagem inválida")
    return data.tobytes()


def decode(data: bytes) -> np.ndarray | None:
    """Já em pé: o OpenCV respeita a orientação que o celular anota na foto."""
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return None if image is None else cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class Scanner:
    """Recebe quadros; devolve algo quando a folha fica parada ou um código aparece."""

    def __init__(self) -> None:
        self.quad: np.ndarray | None = None
        self.steady = 0.0  # 0 a 1
        self._recent: deque[tuple[float, np.ndarray, np.ndarray, float]] = deque()

    def update(self, t: float, rgb: np.ndarray) -> Found | None:
        if text := read_code(rgb):
            return Found("code", text)
        self.quad = quad = find_sheet(rgb)
        if quad is None:
            self._recent.clear()
            self.steady = 0.0
            return None
        if self._recent and np.abs(self._recent[0][2] - quad).max() > STEADY:
            self._recent.clear()
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        self._recent.append((t, rgb, quad, float(cv2.Laplacian(gray, cv2.CV_32F).var())))
        held = t - self._recent[0][0]
        self.steady = min(held / STEADY_FOR, 1.0)
        if held < STEADY_FOR or len(self._recent) < 3:
            return None
        _, image, quad, _ = max(self._recent, key=lambda r: r[3])  # o quadro mais nítido
        return Found("sheet", image=straighten(image, quad))
