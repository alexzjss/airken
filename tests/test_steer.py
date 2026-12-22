"""A palma como botão e alavanca, a música, as fotos e a janela que ninguém mirou."""

from __future__ import annotations

from functools import partial

import pytest

from airken.big.hands import look
from airken.big.steer import Steer
from airken.config import BigConfig, GestureConfig, StageConfig
from airken.context.mapper import ContextMapper
from airken.desktop.shell import NullShell
from airken.pipeline import Pipeline
from airken.stage import Stage
from airken.types import (
    Action,
    Context,
    GrabStart,
    HandFrame,
    Scene,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
    Zoom,
)
from airken.zones import stretched
from gesture_hands import OPEN, View, joints, render


def palm(t, x=0.5, **view):
    return HandFrame(round(t * 30), t, 16 / 9, (render(joints(OPEN), (x, 0.5), View(**view)),))


def follow(steer, path, turn=True, tilt=True):
    """``path``: segundos de cada pose, sem salto entre elas."""
    out, t, last = [], 0.0, {}
    for seconds, view in path:
        for i in range(round(seconds * 30)):
            t += 1 / 30
            k = min((i + 1) / 6, 1.0)
            now = {n: last.get(n, 0) + k * (view.get(n, 0) - last.get(n, 0)) for n in view | last}
            out.append(steer.update(t, look(palm(t, **now)), turn, tilt))
        last = view
    return out


def test_turning_counts_like_a_ratchet():
    twist = [(1.0, {}), (0.5, {"roll": 45}), (0.5, {"roll": 0}), (0.5, {"roll": 45})]
    steps = [s.steps for s in follow(Steer(), twist)]
    once = sum(steps[: round(1.5 * 30)])
    assert once >= 3 and sum(steps) == 2 * once and min(steps) == 0  # voltar não desfaz
    left = follow(Steer(), [(1.0, {}), (0.5, {"roll": -45})])
    assert sum(s.steps for s in left) < 0


def test_tilting_scrolls_while_tilted():
    steps = follow(Steer(), [(1.0, {}), (1.0, {"pitch": 42}), (0.6, {"pitch": 0})])
    forward = [s.scroll for s in steps]
    assert sum(forward) > 4 and min(forward) >= 0 and forward[-1] == 0
    assert sum(s.scroll for s in follow(Steer(), [(1.0, {}), (1.0, {"pitch": -42})])) < -4


@pytest.mark.parametrize("path", [[(0.4, {}), (1.0, {"roll": 45})], [(2.0, {"roll": 15})]])
def test_a_hand_that_never_settled_or_barely_turned_does_nothing(path):
    assert not any(s.kind for s in follow(Steer(), path))


def test_moving_away_is_pointing():
    steer = Steer()
    for i in range(60):
        t = i / 30
        assert not steer.update(t, look(palm(t, x=0.3 + 0.006 * i, roll=i)), True, True).kind


def run(scene, path, playing=False):
    done = []

    class Desk:
        cursor = None

        def execute(self, command):
            done.append(command)

        def release_all(self): ...

    class Ctx:
        def latest(self):
            return Context(scene)

    stage = Stage(NullShell(), config=StageConfig(hints=False, talk=False))
    pipe = Pipeline(
        None, None, Desk(), GestureConfig(), big=BigConfig(head=False), context=Ctx(), stage=stage
    )
    pipe._publish(ready=True)
    pipe.playing = lambda: playing
    pipe.set_enabled(True)
    t, last = 0.0, {}
    for seconds, view in path:
        for i in range(round(seconds * 30)):
            t += 1 / 30
            k = min((i + 1) / 6, 1.0)
            now = {n: last.get(n, 0) + k * (view.get(n, 0) - last.get(n, 0)) for n in view | last}
            pipe._apply(partial(pipe._advance, palm(t, **now)))
        last = view
    return done


SETTLED = (1.0, {})


@pytest.mark.parametrize(("playing", "louder"), [(True, True), (False, False)])
def test_volume_needs_something_playing(playing, louder):
    done = run(Scene.GENERAL, [SETTLED, (0.8, {}), (0.6, {"roll": 45})], playing)
    assert (Shortcut(Action.VOLUME_UP) in done) is louder
    assert Shortcut(Action.PLAY_PAUSE) not in done


def test_tilt_scrolls_the_page_and_always_ends():
    done = run(Scene.BROWSER, [SETTLED, (0.8, {}), (0.8, {"pitch": 42}), (0.6, {})])
    kinds = [type(c) for c in done]
    assert kinds.count(ScrollStart) == kinds.count(ScrollEnd) == 1
    assert sum(c.dy for c in done if isinstance(c, Scroll)) < -3


# --- mapa ---


def mapped(mapper, commands, scene, start=0.0, step=1 / 30):
    out = []
    for i, command in enumerate(commands):
        out += mapper.map((command,) if command else (), Context(scene), start + i * step)
    return out


SWIPE = [ScrollStart(), *[Scroll(2.0, 0.0)] * 4, ScrollEnd(0.0, 0.0), *[None] * 30]
TRACKS = {Action.NEXT_TRACK, Action.PREV_TRACK}


def test_a_fast_two_finger_swipe_changes_the_track():
    out = mapped(ContextMapper(), SWIPE, Scene.VIDEO)
    assert [c.action for c in out if isinstance(c, Shortcut)] == [Action.NEXT_TRACK]
    slow = [ScrollStart(), *[Scroll(0.4, 0.0)] * 30, ScrollEnd(0.0, 0.0), *[None] * 30]
    found = {c.action for c in mapped(ContextMapper(), slow, Scene.VIDEO) if hasattr(c, "action")}
    assert found == {Action.SEEK_BACK}


def test_in_the_background_only_after_touching_the_volume():
    mapper = ContextMapper()
    assert not [c for c in mapped(mapper, SWIPE, Scene.GENERAL) if isinstance(c, Shortcut)]
    mapper.music(5.0)
    out = [c.action for c in mapped(mapper, SWIPE, Scene.GENERAL, 5.1) if isinstance(c, Shortcut)]
    assert out == [Action.NEXT_TRACK]


def test_a_sweep_in_a_video_seeks_by_distance():
    commands = [Shortcut(Action.NEXT_WINDOW, 5), *[None] * 60]
    out = mapped(ContextMapper(), commands, Scene.VIDEO)
    assert out == [Shortcut(Action.SEEK_FORWARD)] * 5


@pytest.mark.parametrize(("turn", "times"), [(3.0, 1), (-3.0, 3), (1.0, 0)])
def test_two_hands_turn_the_photo(turn, times):
    out = mapped(ContextMapper(), [Zoom(0.0, turn)] * 25, Scene.PHOTOS)
    assert out.count(Shortcut(Action.ROTATE)) == times


@pytest.mark.parametrize(
    ("scale", "fate"),
    [((2.0, 1.0), "full"), ((0.35, 1.0), "minimize"), ((1.3, 1.2), ""), ((0.3, 1.6), "")],
)
def test_what_two_fists_ask_for(scale, fate):
    assert stretched(*scale) == fate


def test_a_fist_that_went_nowhere_takes_the_active_window():
    pipe = Pipeline(None, None, None, GestureConfig())
    pipe._came, pipe._hands_t = (10.0, (0.5, 0.5)), 10.8
    assert pipe._shown(GrabStart(0.51, 0.5)).front
    assert not pipe._shown(GrabStart(0.7, 0.5)).front
    pipe._hands_t = 14.0
    assert not pipe._shown(GrabStart(0.51, 0.5)).front
