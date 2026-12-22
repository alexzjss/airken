import math
from dataclasses import replace

import numpy as np
import pytest

from airken.gestures import features as ft
from airken.gestures.filters import OneEuroFilter
from airken.types import Hand
from gesture_hands import (
    FIST,
    GRIP,
    LOOSE,
    LOOSE_TWO,
    LOOSE_V,
    MIDDLE_PINCH,
    OBLIQUE,
    OPEN,
    PINCH,
    POINT,
    POINT_PINCH,
    TWO,
    View,
    joints,
    render,
)

VIEWS = [
    View(),
    View(side="left"),
    View(scale=0.35),  # ~2,5 m
    View(roll=35),
    View(roll=-35, side="left"),
    View(pitch=-35),
    View(pitch=25, yaw=20),
    View(aspect=9 / 16, scale=0.9),
    View(**{**OBLIQUE, "noise": 0.0}),
]
EXPECTED = {
    "palm": [OPEN],
    "fist": [FIST],
    "scroll": [TWO, LOOSE_TWO],
    "none": [POINT, LOOSE, LOOSE_V, PINCH, GRIP, POINT_PINCH, MIDDLE_PINCH],
}


def classify(f) -> str:
    found = [
        name
        for name, hit in (
            ("palm", ft.is_palm(f, held=False)),
            ("fist", ft.is_fist(f, held=False)),
            ("scroll", ft.is_scroll(f, held=False)),
        )
        if hit
    ]
    assert len(found) <= 1, found
    return found[0] if found else "none"


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("expected", EXPECTED)
def test_each_pose_is_recognised_from_every_viewpoint(expected, view):
    for pose in EXPECTED[expected]:
        f = ft.extract(render(joints(pose), (0.4, 0.6), view), view.aspect)
        assert classify(f) == expected, pose


@pytest.mark.parametrize("label", ["left", "right"])
def test_facing_does_not_depend_on_the_label(label):
    for view, palm in ((View(), True), (View(yaw=180), False)):
        f = ft.extract(replace(render(joints(LOOSE_V), (0.5, 0.5), view), side=label), 16 / 9)
        assert (f.facing > 0) is palm
        f = ft.extract(replace(render(joints(OPEN), (0.5, 0.5), view), side="right"), 16 / 9)
        assert ft.is_palm(f, held=False) is palm


def test_downward_palm_does_not_count():
    f = ft.extract(render(joints(OPEN), (0.5, 0.5), View(roll=150)), 16 / 9)
    assert not ft.is_palm(f, held=False)


@pytest.mark.parametrize("pose", [PINCH, GRIP, FIST, TWO])
def test_anchor_ignores_finger_motion(pose):
    f = ft.extract(render(joints(pose), (0.4, 0.6), View()), 16 / 9)
    assert f.anchor == pytest.approx((0.4, 0.6), abs=1e-6)


def test_invalid_or_degenerate_points_give_none():
    hand = render(joints(OPEN), (0.5, 0.5), View())
    bad = hand.points.copy()
    bad[7] = math.nan
    assert ft.extract(Hand("right", 1, bad, hand.world), 1.5) is None
    assert ft.extract(Hand("right", 1, hand.points, hand.world * 0), 1.5) is None
    assert ft.extract(Hand("right", 1, hand.points * 0, hand.world), 1.5) is None


def test_latch_needs_two_frames_and_time():
    latch = ft.Latch(0.05, 0.05)
    assert not latch.update(0.0, True)
    assert not latch.update(0.02, True)
    assert latch.update(0.06, True)
    assert latch.state
    # Um único quadro contrário, por mais longo que seja o intervalo, não muda nada
    assert not latch.update(0.5, False)
    assert not latch.update(0.6, True)
    assert latch.state and not latch.pending


def test_filter_smooths_noise_and_follows_motion():
    rng = np.random.default_rng(1)
    f = OneEuroFilter(1.2, 0.02)
    out = [f(500 + rng.normal(0, 3), i / 30) for i in range(120)]
    assert np.std(out[30:]) < 1.2
    # 1000 unidades/s: atraso abaixo de 30 ms de movimento
    f.reset()
    for i in range(60):
        y = f(1000 * i / 60, i / 60)
    assert 1000 * 59 / 60 - y < 30


def test_filter_survives_irregular_time_and_bad_values():
    f = OneEuroFilter()
    f([0.0, 0.0], 1.0)
    assert np.allclose(f([5.0, 5.0], 1.0), 0)  # mesmo instante
    assert np.allclose(f([5.0, 5.0], 0.5), 0)  # volta no tempo
    assert np.isfinite(f([5.0, 5.0], 1.0 + 1e-9)).all()
    assert np.isfinite(f([math.nan, 1.0], 1.1)).all()
    assert np.allclose(f([5.0, 5.0], 1000.0), 5, atol=0.01)
