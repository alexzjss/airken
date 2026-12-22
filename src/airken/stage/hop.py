"""Pular de um elemento a outro. Geometria pura, em alturas de tela."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from airken.types import Target

CONE = 0.55  # cosseno: até ~57° do sentido da mão
THROW_CONE = 0.80
USUAL_REACH = 0.05  # quanto um lugar de costume conta como mais perto do destino
THROW_REACH = 0.18  # distância máxima entre o destino previsto e o elemento


def centre(item: Target) -> tuple[float, float]:
    return (item.x0 + item.x1) / 2, (item.y0 + item.y1) / 2


def _gap(item: Target, x: float, y: float, aspect: float) -> tuple[float, float]:
    """Vetor do ponto até o elemento. Zero no eixo em que o ponto já está dentro dele."""
    dx = max(item.x0 - x, 0.0) - max(x - item.x1, 0.0)
    dy = max(item.y0 - y, 0.0) - max(y - item.y1, 0.0)
    return dx * aspect, dy


def nearest(items: Sequence[Target], x: float, y: float, aspect: float) -> int:
    """Índice do elemento mais perto do ponto; -1 sem elementos. Entre os que o contêm, o menor."""
    best, score = -1, (math.inf, math.inf)
    for index, item in enumerate(items):
        value = math.hypot(*_gap(item, x, y, aspect)), (item.x1 - item.x0) * (item.y1 - item.y0)
        if value < score:
            best, score = index, value
    return best


def neighbour(
    items: Sequence[Target], x: float, y: float, dx: float, dy: float, aspect: float
) -> int:
    """O próximo elemento no sentido (dx, dy); -1 se não há nenhum."""
    size = math.hypot(dx, dy)
    if size == 0:
        return -1
    ux, uy = dx / size, dy / size
    best, score = -1, math.inf
    for index, item in enumerate(items):
        if item.x0 <= x <= item.x1 and item.y0 <= y <= item.y1:
            continue
        cx, cy = centre(item)
        vx, vy = (cx - x) * aspect, cy - y
        away = math.hypot(vx, vy)
        along = vx * ux + vy * uy
        # Alinhado em um eixo, um elemento largo fica "bem à frente" mesmo com o centro longe
        gx, gy = _gap(item, x, y, aspect)
        edge = gx * ux + gy * uy
        aside = min(abs(vx * uy - vy * ux), abs(gx * uy - gy * ux))
        if along <= 0.004 or edge < 0 or (along < CONE * away and aside > 0.004):
            continue
        value = max(edge, 0.0) + 2.0 * aside + 0.15 * along
        if value < score:
            best, score = index, value
    return best


def thrown(
    items: Sequence[Target],
    start: tuple[float, float],
    end: tuple[float, float],
    aspect: float,
    usual: Callable[[Target], float] = lambda item: 0.0,
) -> int:
    """O elemento onde um peteleco longo deve pousar; -1 se não há nenhum plausível."""
    wx, wy = (end[0] - start[0]) * aspect, end[1] - start[1]
    size = math.hypot(wx, wy)
    if size < 1e-6:
        return -1
    best, score = -1, THROW_REACH
    for index, item in enumerate(items):
        if item.x0 <= start[0] <= item.x1 and item.y0 <= start[1] <= item.y1:
            continue
        cx, cy = centre(item)
        vx, vy = (cx - start[0]) * aspect, cy - start[1]
        away = math.hypot(vx, vy) or 1e-9
        aligned = (vx * wx + vy * wy) / (away * size)
        if aligned < THROW_CONE:
            continue
        off = math.hypot(*_gap(item, *end, aspect)) + 0.05 * (1 - aligned)
        off -= USUAL_REACH * usual(item)
        if off < score:
            best, score = index, off
    return best


def held(
    items: Sequence[Target],
    gaze: tuple[float, float],
    cursor: tuple[float, float],
    aspect: float,
    reach: float,
) -> tuple[float, float] | None:
    """Onde o cursor fica com o olhar em ``gaze``; ``None`` se já está bem onde está.

    ``reach``: quanto o olhar costuma errar. O elemento atual só perde a vez para outro bem mais
    perto, senão o cursor piscaria entre vizinhos.
    """
    here = nearest(items, *cursor, aspect)
    if here >= 0 and math.hypot(*_gap(items[here], *cursor, aspect)) > 0.002:
        here = -1
    found = nearest(items, *gaze, aspect)
    away = math.hypot(*_gap(items[found], *gaze, aspect)) if found >= 0 else math.inf
    if away > reach:
        near = math.hypot((gaze[0] - cursor[0]) * aspect, gaze[1] - cursor[1]) < 0.6 * reach
        return None if near else gaze
    if here >= 0:
        stay = math.hypot(*_gap(items[here], *gaze, aspect))
        if found == here or stay < away + 0.4 * reach:
            return None
    item = items[found]
    if away == 0.0 and item.y1 - item.y0 > 2 * reach:
        return gaze  # grande o bastante para o olhar bastar: o centro dele seria longe
    return centre(item)
