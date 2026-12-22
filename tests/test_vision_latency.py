import random

import numpy as np
import pytest

from airken.vision.latency import FlashLatencyMeter

H, W = 72, 128


def simulate(
    latency,
    *,
    fps=30.0,
    seconds=14.0,
    screen=(0, H, 0, W),
    noise=0.0,
    drift=0.0,
    auto_exposure=False,
    jitter=0.0,
    stall_every=0,
    flicker=True,
    seed=1,
):
    """A câmera entrega no instante t o que a tela mostrava em t - latency."""
    rng = np.random.default_rng(seed)
    meter = FlashLatencyMeter(random.Random(seed))
    flashes, t, bright = [], 100.0, False
    while t < 100.0 + seconds:
        flashes.append((t, bright))
        t += meter.next_interval()
        bright = not bright
    background = rng.uniform(60, 140, (H, W))
    y0, y1, x0, x1 = screen
    gain, pending, last_arrival = 1.0, list(flashes), 0.0
    for n in range(int(seconds * fps)):
        captured = 100.0 + n / fps
        arrival = captured + latency + rng.uniform(0, jitter)
        if stall_every and n % stall_every == 0:
            arrival += 0.35
        arrival = max(arrival, last_arrival + 1e-3)
        last_arrival = arrival
        while pending and pending[0][0] <= arrival:
            meter.flashed(*pending.pop(0))
        shown = [b for when, b in flashes if when <= captured]
        lit = bool(shown and shown[-1]) and flicker
        image = background.copy()
        image[y0:y1, x0:x1] = 210 if lit else 40
        if auto_exposure:  # a câmera compensa o clarão aos poucos
            area = (y1 - y0) * (x1 - x0) / (H * W)
            gain += 0.15 * (1.0 - 0.35 * area * lit - gain)
            image *= gain
        image += drift * np.sin(n / fps / 3) + rng.normal(0, noise, image.shape)
        rgb = np.repeat(np.clip(image, 0, 255).astype(np.uint8)[:, :, None], 3, axis=2)
        meter.frame(rgb, arrival)
    return meter.result()


@pytest.mark.parametrize("latency", [0.04, 0.13, 0.27, 0.62])
def test_known_delay(latency):
    result = simulate(latency)
    assert result is not None and result.samples >= 8
    # A medida é o primeiro quadro que mostra a mudança: até um período de câmera a mais.
    assert latency * 1000 - 2 <= result.median_ms <= latency * 1000 + 1000 / 30 + 2
    assert result.p90_ms >= result.median_ms
    assert result.message


def test_partial_screen_noise_drift_and_auto_exposure():
    result = simulate(
        0.15, screen=(20, 50, 70, 110), noise=6, drift=25, auto_exposure=True, jitter=0.02
    )
    assert result is not None and result.samples >= 8
    assert 145 <= result.median_ms <= 210


def test_network_stalls_are_rejected_as_outliers():
    result = simulate(0.1, stall_every=37, seconds=20)
    assert result is not None
    assert result.median_ms < 140 and result.p90_ms < 160


def test_no_screen_in_view_gives_nothing():
    assert simulate(0.1, flicker=False, noise=10, drift=20) is None


def test_messages_grade_the_delay():
    assert "ótimo" in simulate(0.04).message
    assert "alto" in simulate(0.6).message


def test_needs_data_and_bounds_interval():
    meter = FlashLatencyMeter(random.Random(0))
    assert meter.result() is None
    values = [meter.next_interval() for _ in range(100)]
    assert min(values) >= 0.6 and max(values) <= 1.2 and len(set(values)) > 90
