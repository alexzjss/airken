"""Acha o que parece clicável na imagem da tela, para programas que não informam seus botões.

Só procura manchas do tamanho de um ícone, uma palavra ou um botão. A imagem vive na memória
durante a busca: nada é lido como texto, guardado ou enviado.
"""

from __future__ import annotations

import cv2
import numpy as np

from airken.desktop.api import Rect

EDGE = 28  # contraste mínimo entre vizinhos, de 0 a 255
JOIN = (7, 3)  # px a 96 dpi: letras viram palavras, mas colunas não se juntam
SMALLEST, LARGEST = (9, 8), (460, 96)  # px a 96 dpi
SOLID = 0.22  # fração preenchida; linhas e molduras têm quase nada
FRAME = 64  # px a 96 dpi; um contorno mais alto é um painel, não um botão
MAX_BOXES = 300


def find_boxes(image: np.ndarray, scale: float = 1.0) -> list[Rect]:
    """``image``: altura x largura x canais. Retângulos em pixels dela, em ordem de leitura."""
    if image.size == 0:
        return []
    step = 2 if scale >= 1.75 else 1  # em telas densas, metade dos pixels basta
    small = image[::step, ::step, :3]
    unit = scale / step
    gray = cv2.cvtColor(np.ascontiguousarray(small), cv2.COLOR_BGR2GRAY)
    edges = cv2.morphologyEx(gray, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8))
    _, mask = cv2.threshold(edges, EDGE, 255, cv2.THRESH_BINARY)
    size = tuple(max(round(side * unit), 1) | 1 for side in JOIN)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, cv2.getStructuringElement(0, size))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    if count < 2:
        return []
    left, top, width, height, area = stats[1:].T
    good = (
        (width >= SMALLEST[0] * unit)
        & (height >= SMALLEST[1] * unit)
        & (width <= LARGEST[0] * unit)
        & (height <= LARGEST[1] * unit)
    )
    solid = area >= SOLID * width * height
    # Contorno fechado da altura de um botão: vale por si, com ou sem texto dentro
    frame = ~solid & (height <= FRAME * unit) & (area >= 1.4 * (width + height))
    words = stats[1:][good & solid][:, :4]
    kept = []
    for x, y, w, h in stats[1:][good & frame][:, :4].tolist():
        middle = words[:, :2] + words[:, 2:] / 2
        inside = ((middle > (x, y)) & (middle < (x + w, y + h))).all(axis=1)
        if inside.sum() <= 1:  # com vários dentro é uma barra, e valem os de dentro
            words = words[~inside]
            kept.append((x, y, w, h))
    boxes = np.array([*kept, *words.tolist()], dtype=int).reshape(-1, 4) * step
    row = max(round(12 * scale), 1)
    boxes = sorted(boxes.tolist(), key=lambda b: ((b[1] + b[3] / 2) // row, b[0]))
    return [Rect(x, y, x + w, y + h) for x, y, w, h in boxes[:MAX_BOXES]]
