"""Objetos 3D para o visualizador: lê STL e OBJ e os transforma numa nuvem de pontos de luz.

A nuvem custa o mesmo para uma peça de cem faces ou de um milhão, e é o que dá o ar de holograma.
Nada aqui depende de placa de vídeo.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SUFFIXES = (".stl", ".obj")
MOST_BYTES = 300_000_000
MOST_FACES = 3_000_000
SURFACE, EDGES = 110_000, 60_000  # pontos
SHARP = math.cos(math.radians(28))  # duas faces que dobram mais que isto formam uma aresta
MOST_PARTS = 40
_FACE = re.compile(rb"^f[ \t]+(.+)$", re.M)
_VERTEX = re.compile(rb"^v[ \t]+(\S+)[ \t]+(\S+)[ \t]+(\S+)", re.M)
_ASCII = re.compile(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)")


class Unreadable(ValueError):
    """Com uma frase pronta para mostrar."""


@dataclass(frozen=True, slots=True, eq=False)
class Solid:
    """Centrado na origem e com raio 1. As arestas vêm primeiro, com normal zero."""

    name: str
    points: np.ndarray  # float32 (n, 3)
    normals: np.ndarray  # float32 (n, 3)
    part: np.ndarray  # int (n,)
    away: np.ndarray  # float32 (peças, 3): para onde cada uma vai ao desmontar

    @property
    def parts(self) -> int:
        return len(self.away)


def load(path: Path) -> Solid:
    if path.stat().st_size > MOST_BYTES:
        raise Unreadable("Arquivo 3D grande demais")
    data = path.read_bytes()
    try:
        corners = _obj(data) if path.suffix.lower() == ".obj" else _stl(data)
    except (ValueError, IndexError) as error:
        raise Unreadable("Não consegui ler este arquivo 3D") from error
    return build(path.stem[:60], corners)


def _stl(data: bytes) -> np.ndarray:
    count = int.from_bytes(data[80:84], "little")
    if len(data) >= 84 and len(data) >= 84 + 50 * count and count:
        kind = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])
        _limit(count)
        return np.frombuffer(data, kind, count, 84)["v"].astype(np.float32)
    found = _ASCII.findall(data)
    _limit(len(found) // 3)
    return np.array(found, dtype=np.float64).reshape(-1, 3, 3).astype(np.float32)


def _obj(data: bytes) -> np.ndarray:
    vertices = np.array(_VERTEX.findall(data), dtype=np.float64).reshape(-1, 3)
    faces: list[tuple[int, int, int]] = []
    if b"\nf " not in data and not data.startswith(b"f "):
        raise ValueError("sem faces")
    seen = 0  # vértices lidos até aqui: índices negativos contam para trás
    relative = re.search(rb"^f[ \t]+-", data, re.M) is not None
    lines = data.splitlines() if relative else (b"f " + face for face in _FACE.findall(data))
    for line in lines:
        if line.startswith(b"v "):
            seen += 1
        elif line.startswith(b"f "):
            corner = [int(word.split(b"/", 1)[0]) for word in line.split()[1:]]
            corner = [n - 1 if n > 0 else seen + n for n in corner]
            faces += [(corner[0], corner[i], corner[i + 1]) for i in range(1, len(corner) - 1)]
            if len(faces) > MOST_FACES:
                _limit(len(faces))
    index = np.array(faces)
    if index.size and index.min() < 0:
        raise ValueError("índice inválido")
    return vertices[index].astype(np.float32)


def _limit(faces: int) -> None:
    if faces > MOST_FACES:
        raise Unreadable("Peça detalhada demais para mostrar")


def build(name: str, corners: np.ndarray, seed: int = 7) -> Solid:
    """``corners``: (faces, 3, 3), em qualquer unidade."""
    corners = corners[np.isfinite(corners).all(axis=(1, 2))]
    if not len(corners):
        raise Unreadable("Não há nenhuma peça neste arquivo")
    low, high = corners.min(axis=(0, 1)), corners.max(axis=(0, 1))
    corners = corners - (low + high) / 2
    size = float(np.sqrt((corners**2).sum(axis=2).max()))
    if size <= 0:
        raise Unreadable("Não há nenhuma peça neste arquivo")
    corners = corners / size
    cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    area = np.linalg.norm(cross, axis=1)
    keep = area > 1e-12
    if not keep.any():
        raise Unreadable("Não há nenhuma peça neste arquivo")
    corners, cross, area = corners[keep], cross[keep], area[keep]
    normals = cross / area[:, None]
    faces = _weld(corners)
    part = _group(_pieces(faces), area)
    random = np.random.default_rng(seed)
    points, owner = _scatter(corners, area, random)
    lines, line_part = _edges(corners, normals, faces, part, random)
    return Solid(
        name,
        np.concatenate([lines, points]).astype(np.float32),
        np.concatenate([np.zeros_like(lines), normals[owner]]).astype(np.float32),
        np.concatenate([line_part, part[owner]]),
        _away(corners, area, part),
    )


def _weld(corners: np.ndarray) -> np.ndarray:
    """Vértices iguais viram o mesmo número: arquivos STL repetem cada um em toda face."""
    grid = np.round(corners.reshape(-1, 3) * 1e5).astype(np.int64)
    key = (grid[:, 0] + 200_000) * 400_001**2 + (grid[:, 1] + 200_000) * 400_001 + grid[:, 2]
    return np.unique(key, return_inverse=True)[1].reshape(-1, 3)


def _pieces(faces: np.ndarray) -> np.ndarray:
    """O número da peça de cada face: faces ligadas por algum vértice são a mesma peça."""
    label = np.arange(int(faces.max()) + 1)
    a = np.concatenate([faces[:, 0], faces[:, 1]])
    b = np.concatenate([faces[:, 1], faces[:, 2]])
    while True:
        one, two = label[a], label[b]
        differ = one != two
        if not differ.any():
            break
        a, b, one, two = a[differ], b[differ], one[differ], two[differ]
        np.minimum.at(label, np.maximum(one, two), np.minimum(one, two))
        while ((up := label[label]) != label).any():
            label = up
    return np.unique(label[faces[:, 0]], return_inverse=True)[1]


def _group(part: np.ndarray, area: np.ndarray) -> np.ndarray:
    """Da maior para a menor; passando do limite, as miúdas andam juntas."""
    order = np.argsort(-np.bincount(part, area), kind="stable")
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    return np.minimum(rank, MOST_PARTS - 1)[part]


def _scatter(corners: np.ndarray, area: np.ndarray, random) -> tuple[np.ndarray, np.ndarray]:
    total = np.cumsum(area)
    owner = np.searchsorted(total, random.random(SURFACE) * total[-1])
    owner = np.minimum(owner, len(area) - 1)
    u, v = random.random((2, SURFACE, 1))
    over = u + v > 1
    u, v = np.where(over, 1 - u, u), np.where(over, 1 - v, v)
    a, b, c = corners[owner, 0], corners[owner, 1], corners[owner, 2]
    return a + (b - a) * u + (c - a) * v, owner


def _edges(corners, normals, faces, part, random) -> tuple[np.ndarray, np.ndarray]:
    """Pontos ao longo das quinas: é o que faz a forma ser lida."""
    pairs = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
    ends = np.concatenate([corners[:, [0, 1]], corners[:, [1, 2]], corners[:, [2, 0]]])
    owner = np.tile(np.arange(len(faces)), 3)
    key = pairs.min(axis=1).astype(np.int64) * (int(faces.max()) + 1) + pairs.max(axis=1)
    order = np.argsort(key, kind="stable")
    key, owner, ends = key[order], owner[order], ends[order]
    first = np.r_[True, key[1:] != key[:-1]]
    start = np.flatnonzero(first)
    count = np.diff(np.r_[start, len(key)])
    second = owner[np.minimum(start + 1, len(key) - 1)]
    bend = (normals[owner[start]] * normals[second]).sum(axis=1)
    sharp = (count == 1) | ((count > 1) & (bend < SHARP))
    start = start[sharp]
    if not len(start):
        return np.zeros((0, 3), np.float32), np.zeros(0, part.dtype)
    lines, of = ends[start], part[owner[start]]
    length = np.linalg.norm(lines[:, 1] - lines[:, 0], axis=1)
    total = np.cumsum(length)
    pick = np.searchsorted(total, random.random(EDGES) * total[-1])
    pick = np.minimum(pick, len(lines) - 1)
    along = random.random((EDGES, 1))
    return lines[pick, 0] + (lines[pick, 1] - lines[pick, 0]) * along, of[pick]


def _away(corners: np.ndarray, area: np.ndarray, part: np.ndarray) -> np.ndarray:
    """Cada peça se afasta do meio. As concêntricas, que não têm lado, saem em fila."""
    count = int(part.max()) + 1
    if count == 1:
        return np.zeros((1, 3), np.float32)
    weight = np.bincount(part, area, count)
    middle = corners.mean(axis=1)
    centre = np.stack([np.bincount(part, area * middle[:, i], count) for i in range(3)], axis=1)
    centre /= weight[:, None]
    away = centre - (centre * weight[:, None]).sum(axis=0) / weight.sum()
    far = np.linalg.norm(away, axis=1)
    stuck = far < 0.12
    away = np.where(stuck[:, None], 0.0, away * (0.55 + 0.75 / np.maximum(far, 0.12))[:, None])
    if stuck.sum() > 1:
        span = corners.max(axis=(0, 1)) - corners.min(axis=(0, 1))
        axis = int(np.argmin(span))
        rows = np.flatnonzero(stuck)
        rows = rows[np.argsort(centre[rows, axis], kind="stable")]
        away[rows, axis] = np.linspace(-0.9, 0.9, len(rows))
    return away.astype(np.float32)


# --- o objeto que vem junto ---


def reactor() -> Solid:
    """Um reator de mesa: serve para experimentar sem ter um arquivo por perto."""
    pieces = [
        _ring(0.80, 1.00, -0.10, 0.10, 72),
        _ring(0.66, 0.76, -0.16, 0.02, 72),
        _ring(0.34, 0.44, -0.04, 0.16, 48),
        _ring(0.0, 0.24, -0.02, 0.10, 36),
        _ring(0.0, 0.70, -0.26, -0.20, 60),
    ]
    for n in range(10):
        pieces.append(_block(math.tau * n / 10, 0.48, 0.63, 0.115, -0.07, 0.09))
    return build("Reator", np.concatenate(pieces).astype(np.float32))


def _ring(inner: float, outer: float, low: float, high: float, sides: int) -> np.ndarray:
    angle = np.linspace(0, math.tau, sides, endpoint=False)
    way = np.stack([np.cos(angle), np.sin(angle)], axis=1)

    def loop(radius: float, z: float) -> np.ndarray:
        return np.column_stack([way * radius, np.full(sides, z)])

    walls = [(loop(outer, low), loop(outer, high)), (loop(outer, high), loop(inner, high)),
             (loop(inner, low), loop(outer, low))]  # fmt: skip
    if inner > 0:
        walls.append((loop(inner, high), loop(inner, low)))
    return np.concatenate([_strip(a, b) for a, b in walls])


def _strip(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    c, d = np.roll(a, -1, axis=0), np.roll(b, -1, axis=0)
    return np.concatenate([np.stack([a, c, d], axis=1), np.stack([a, d, b], axis=1)])


def _block(angle: float, inner: float, outer: float, half: float, low: float, high: float):
    way = np.array([math.cos(angle), math.sin(angle)])
    side = np.array([-way[1], way[0]]) * half
    base = [way * r + side * s for r, s in ((inner, -1), (outer, -1), (outer, 1), (inner, 1))]
    under = np.array([[*spot, low] for spot in base])
    over = np.array([[*spot, high] for spot in base])
    caps = [
        np.stack([loop[[0, 0]], loop[[1, 2]], loop[[2, 3]]], axis=1) for loop in (under[::-1], over)
    ]
    return np.concatenate([_strip(under, over), *caps])


# --- desenhar ---


def project(
    solid: Solid, yaw: float, pitch: float, size: float, opened: float, width: int, height: int
) -> np.ndarray:
    """O brilho de cada ponto da tela, uint8 (height, width). O objeto tem o eixo z para cima."""
    a, b = math.radians(yaw), math.radians(-pitch)
    turn = np.array(
        [
            [math.cos(a), -math.sin(a), 0],
            [math.sin(a) * math.sin(b), math.cos(a) * math.sin(b), -math.cos(b)],
            [math.sin(a) * math.cos(b), math.cos(a) * math.cos(b), math.sin(b)],
        ],
        np.float32,
    )  # tela: x para a direita, y para baixo, z para longe
    points = solid.points
    if opened > 0:
        points = points + solid.away[solid.part] * opened
    spots = points @ turn.T
    reach = 0.40 * min(width, height) * size / (1 + 0.55 * opened)
    depth = 1 / (1 + 0.22 * spots[:, 2])  # quem está perto fica maior
    x = (spots[:, 0] * reach * depth + width / 2).astype(np.int32)
    y = (spots[:, 1] * reach * depth + height / 2).astype(np.int32)
    lines = int(np.argmax(np.any(solid.normals != 0, axis=1)))
    facing = np.abs(solid.normals @ turn[2])
    light = 34 + 120 * (1 - facing) ** 2 + 34 * np.maximum(-(solid.normals @ turn[1]), 0)
    light[:lines] = 215
    light *= np.clip(0.95 - 0.38 * spots[:, 2], 0.3, 1.25)
    inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    x, y, z, light = x[inside], y[inside], spots[inside, 2], light[inside]
    order = np.argsort(-z)  # de longe para perto: o último escrito é o que se vê
    image = np.zeros(width * height, np.uint8)
    image[y[order] * width + x[order]] = np.minimum(light[order], 255).astype(np.uint8)
    return image.reshape(height, width)
