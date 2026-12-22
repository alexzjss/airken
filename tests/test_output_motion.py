import math

import pytest

from airken.output.motion import SmoothMotion
from airken.output.scroll import INERTIA_SECONDS, MAX_SPEED, ScrollMotion, Spreader

TICK = 1 / 120


def reach(u: float) -> float:
    u = min(max(u, 0.0), 1.0)
    return u**3 * (10 - 15 * u + 6 * u * u)


def play(motion: SmoothMotion, samples: list[tuple[float, float]], end: float, lead: float):
    out, pending = [], list(samples)
    for i in range(round(end / TICK)):
        t = i * TICK
        while pending and pending[0][0] <= t:
            at, x = pending.pop(0)
            motion.feed(at, x, 0.5, lead)
        out.append(motion.sample(t)[0])
    return out


@pytest.mark.parametrize("fps", [24, 60])
def test_reach_is_smooth_and_stops_dead(fps: int) -> None:
    samples = [(i / fps, 0.2 + 0.4 * reach(i / fps / 0.5)) for i in range(round(0.8 * fps))]
    motion = SmoothMotion()
    out = play(motion, samples, 1.15, 0.03)
    raw = play_raw(samples, 1.15)
    assert max(out) < 0.6 + 0.0005  # meio pixel
    assert out[-1] == 0.6 or out[-1] == pytest.approx(0.6, abs=1e-12)
    assert not motion.moving
    assert roughness(out) < roughness(raw) / 4


def play_raw(samples: list[tuple[float, float]], end: float) -> list[float]:
    return [[x for t, x in samples if t <= i * TICK][-1] for i in range(round(end / TICK))]


def roughness(path: list[float]) -> float:
    steps = [b - a for a, b in zip(path, path[1:], strict=False)]
    return sum((b - a) ** 2 for a, b in zip(steps, steps[1:], strict=False))


def test_prediction_reduces_lag_at_constant_speed() -> None:
    samples = [(i / 24, 0.1 + 0.5 * i / 24) for i in range(24)]
    late = [0.1 + 0.5 * 0.9 - play(SmoothMotion(), samples, 0.9, lead)[-1] for lead in (0, 0.03)]
    assert (late[0] - late[1]) / 0.5 == pytest.approx(0.03, abs=0.004)


def test_missing_frames_never_run_away() -> None:
    samples = [(i / 24, 0.1 + 0.5 * i / 24) for i in range(12)]
    out = play(SmoothMotion(), samples, 1.0, 0.03)
    last = samples[-1][1]
    assert max(out) < last + 0.5 * 0.05
    assert out[-1] == last


def test_reversal_and_edges_stay_inside() -> None:
    xs = [0.8, 0.88, 0.96, 1.0, 1.0, 0.9, 0.8, 0.8, 0.8]
    out = play(SmoothMotion(), [(i / 24, x) for i, x in enumerate(xs)], 0.6, 0.03)
    assert max(out) <= 1.0 and 1.0 - max(out) < 1e-9
    assert min(out[60:]) >= 0.8 - 0.001


def drain(motion, start: float, seconds: float) -> list[tuple[float, float]]:
    return [motion.advance(start + i * TICK) for i in range(1, round(seconds / TICK) + 1)]


def test_spread_preserves_total() -> None:
    spread, total = Spreader(), 0.0
    for i in range(20):
        spread.feed(i / 24, 0.1, -0.37)
        for j in range(5):
            total += spread.advance(i / 24 + j / 120)[1]
    total += sum(d[1] for d in drain(spread, 20 / 24, 0.2))
    assert total == pytest.approx(-0.37 * 20, abs=1e-9)
    assert not spread.active


def test_inertia_decays_like_a_phone_and_scales() -> None:
    for inertia in (0.5, 1.0):
        scroll = ScrollMotion()
        scroll.fling(0.0, 0.0, 20.0, inertia)
        total = sum(d[1] for d in drain(scroll, 0.0, 4.0))
        assert total == pytest.approx(20 * INERTIA_SECONDS * inertia, rel=0.04)
        assert not scroll.active
    for vy, inertia in ((1.0, 1.0), (20.0, 0.0)):
        scroll.fling(5.0, 0.0, vy, inertia)
        assert not scroll.active


def test_flicks_accumulate_only_in_the_same_direction() -> None:
    def second(vy: float, wait: float = 0.15) -> float:
        scroll = ScrollMotion()
        scroll.fling(0.0, 0.0, 20.0, 1.0)
        drain(scroll, 0.0, 0.1)
        scroll.touch(0.1)
        assert not scroll.active
        scroll.fling(0.1 + wait, 0.0, vy, 1.0)
        return scroll.advance(0.1 + wait + TICK)[1] / TICK

    assert second(20.0) > 30
    assert second(-20.0) == pytest.approx(-20, rel=0.03)
    assert second(20.0, wait=0.8) == pytest.approx(20, rel=0.03)
    assert second(500.0) <= MAX_SPEED and math.isfinite(second(500.0))
