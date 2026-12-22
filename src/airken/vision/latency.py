"""Atraso real da câmera, sem sincronizar relógios.

O PC pisca uma janela preto/branco, o celular é apontado para a tela e procuramos a mudança
nos quadros recebidos. Os dois instantes vêm do ``time.perf_counter()`` do PC.

O número medido inclui: resposta da tela, exposição e codificação da câmera, rede,
decodificação e a espera pelo próximo quadro. NÃO inclui a inferência nem o que vem depois
(para isso, somar ``PipelineStats.pipeline_ms``).

Uso: a interface chama ``flashed`` ao pintar e espera ``next_interval()`` segundos para trocar
de cor; o pipeline chama ``frame`` para cada quadro; ``result()`` devolve None enquanto não há
dados suficientes. Aqui há só lógica, sem janela nem thread própria.
"""

from __future__ import annotations

import random
import threading
from collections import deque
from dataclasses import dataclass

import numpy as np

_GRID_W, _GRID_H = 32, 18
_MIN_INTERVAL, _MAX_INTERVAL = 0.6, 1.2  # aleatório: um ritmo fixo confundiria L com L + período
_MAX_LAG = 1.0
_LAG_STEP = 0.01
_DRIFT_WINDOW = 2.0  # média móvel que remove a deriva da autoexposição
_HISTORY_S = 30.0
_MIN_CORRELATION = 0.45
_MIN_CONTRAST = 8.0  # níveis de cinza (0..255)
_MIN_SAMPLES = 5


@dataclass(frozen=True, slots=True)
class LatencyResult:
    median_ms: float
    p90_ms: float
    samples: int
    message: str


class FlashLatencyMeter:
    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._lock = threading.Lock()
        self._flashes: deque[tuple[float, bool]] = deque()
        self._frames: deque[tuple[float, np.ndarray]] = deque()

    def next_interval(self) -> float:
        """Segundos até a próxima troca de cor."""
        return self._rng.uniform(_MIN_INTERVAL, _MAX_INTERVAL)

    def reset(self) -> None:
        with self._lock:
            self._flashes.clear()
            self._frames.clear()

    def flashed(self, t: float, bright: bool) -> None:
        with self._lock:
            if self._flashes and self._flashes[-1][1] == bright:
                return  # repintura da mesma cor não é uma transição
            self._flashes.append((t, bright))
            # A transição anterior à janela ainda define a cor no começo dela.
            while len(self._flashes) > 1 and self._flashes[1][0] < t - _HISTORY_S:
                self._flashes.popleft()

    def frame(self, image: np.ndarray, t: float) -> None:
        cells = _shrink(image)
        with self._lock:
            if self._frames and self._frames[0][1].shape != cells.shape:
                self._frames.clear()  # o celular girou ou mudou de resolução
            self._frames.append((t, cells))
            while t - self._frames[0][0] > _HISTORY_S:
                self._frames.popleft()

    def result(self) -> LatencyResult | None:
        with self._lock:
            flashes = list(self._flashes)
            frames = list(self._frames)
        if len(flashes) < _MIN_SAMPLES + 1 or len(frames) < 30:
            return None
        times = np.array([t for t, _ in frames])
        cells = np.stack([c for _, c in frames])
        flash_t = np.array([t for t, _ in flashes])
        state = np.array([1.0 if b else -1.0 for _, b in flashes])

        found = _locate_screen(times, cells, flash_t, state)
        if found is None:
            return None
        lag, weights = found
        signal = cells @ weights
        samples = _edge_delays(times, signal, flash_t, state, lag)
        if len(samples) < _MIN_SAMPLES:
            return None
        return _summarize(samples)


def _shrink(image: np.ndarray) -> np.ndarray:
    """Reduz a uma grade de brilho médio; o canal verde basta como luminância."""
    plane = image if image.ndim == 2 else image[:, :, 1]
    step = max(1, min(plane.shape[0] // (_GRID_H * 4), plane.shape[1] // (_GRID_W * 4)))
    plane = plane[::step, ::step]
    grid_h, grid_w = min(_GRID_H, plane.shape[0]), min(_GRID_W, plane.shape[1])
    cell_h, cell_w = plane.shape[0] // grid_h, plane.shape[1] // grid_w
    blocks = plane[: grid_h * cell_h, : grid_w * cell_w].reshape(grid_h, cell_h, grid_w, cell_w)
    return blocks.mean(axis=(1, 3), dtype=np.float32).ravel()


def _detrend(times: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Subtrai a média móvel (por tempo, não por contagem: o fps varia)."""
    total = np.concatenate([np.zeros((1, values.shape[1])), np.cumsum(values, axis=0)])
    low = np.searchsorted(times, times - _DRIFT_WINDOW / 2, side="left")
    high = np.searchsorted(times, times + _DRIFT_WINDOW / 2, side="right")
    return values - (total[high] - total[low]) / (high - low)[:, None]


def _locate_screen(
    times: np.ndarray, cells: np.ndarray, flash_t: np.ndarray, state: np.ndarray
) -> tuple[float, np.ndarray] | None:
    """Acha juntos o atraso aproximado e as células que piscam com ele."""
    lags = np.arange(0.0, _MAX_LAG + _LAG_STEP / 2, _LAG_STEP)
    index = np.searchsorted(flash_t, times[:, None] - lags[None, :], side="right") - 1
    expected = np.where(index >= 0, state[np.maximum(index, 0)], 0.0)
    # Só quadros cujo estado esperado é conhecido para qualquer atraso testado.
    valid = times - _MAX_LAG >= flash_t[0]
    if valid.sum() < 30:
        return None
    expected = _detrend(times, expected)[valid]
    observed = _detrend(times, cells.astype(np.float64))[valid]
    expected -= expected.mean(axis=0)
    observed -= observed.mean(axis=0)
    norm_e = np.linalg.norm(expected, axis=0)
    norm_o = np.linalg.norm(observed, axis=0)
    if not norm_e.all():
        return None
    corr = (observed.T @ expected) / (np.maximum(norm_o, 1e-9)[:, None] * norm_e)

    top = max(1, corr.shape[0] // 100)
    score = np.sort(corr, axis=0)[-top:].mean(axis=0)
    best = int(score.argmax())
    if score[best] < _MIN_CORRELATION or best == len(lags) - 1:
        return None
    column = corr[:, best]
    # Só correlação positiva: o resto da imagem escurece quando a autoexposição compensa.
    weights = np.where(column >= max(_MIN_CORRELATION, 0.6 * column.max()), column, 0.0)
    if not weights.any():
        return None
    return float(lags[best]), weights / weights.sum()


def _edge_delays(
    times: np.ndarray,
    signal: np.ndarray,
    flash_t: np.ndarray,
    state: np.ndarray,
    lag: float,
) -> list[float]:
    """Para cada troca, o tempo até o primeiro quadro que passa da metade do caminho.

    Os níveis são locais (logo antes e logo depois), o que torna a medida imune à deriva
    de exposição.
    """
    delays = []
    for i in range(1, len(flash_t)):
        t, sign = flash_t[i], state[i]
        arrival = t + lag
        after_end = arrival + 0.3
        if i + 1 < len(flash_t):
            after_end = min(after_end, flash_t[i + 1] + lag - 0.06)
        before = signal[(times >= arrival - 0.3) & (times < arrival - 0.08)]
        after = signal[(times > arrival + 0.08) & (times <= after_end)]
        if not len(before) or not len(after) or times[-1] < after_end:
            continue
        low, high = np.median(before), np.median(after)
        if sign * (high - low) < _MIN_CONTRAST:
            continue
        crossed = sign * (signal - (low + high) / 2) >= 0
        window = np.flatnonzero((times >= max(t, arrival - 0.2)) & (times <= arrival + 0.2))
        for k in window:
            if crossed[k] and k > 0 and not crossed[k - 1]:
                delays.append(float(times[k] - t))
                break
    return delays


def _summarize(samples: list[float]) -> LatencyResult:
    values = np.array(samples) * 1000
    center = np.median(values)
    spread = 1.4826 * np.median(np.abs(values - center))
    # O piso preserva o jitter normal de rede; só erros grosseiros saem.
    kept = values[np.abs(values - center) <= max(4 * spread, 80.0)]
    median, p90 = float(np.median(kept)), float(np.percentile(kept, 90))
    return LatencyResult(median, p90, len(kept), _message(median, p90, len(kept)))


def _message(median: float, p90: float, samples: int) -> str:
    if median < 100:
        text = "Atraso ótimo."
    elif median < 180:
        text = "Atraso bom."
    elif median < 300:
        text = "Atraso perceptível: prefira Wi-Fi de 5 GHz ou cabo USB e boa iluminação."
    else:
        text = "Atraso alto: confira a rede e feche outros aplicativos no celular."
    if p90 - median > 80:
        text += " O atraso está instável, sinal de Wi-Fi fraco ou congestionado."
    if samples < 10:
        text += " Poucas amostras; continue medindo para um número mais confiável."
    return text
