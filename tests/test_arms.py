"""O braço inteiro: varrer, levar, lançar e puxar, sozinhos e dentro do programa."""

import numpy as np
import pytest

from airken.big.arms import Sweep, Throw
from airken.big.hands import look
from airken.config import BigConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.gestures.engine import EngineOutput
from airken.pipeline import BLIND, Pipeline
from airken.stage import Stage
from airken.types import Action, BodyFrame, EngineState, HandFrame, Mode, MoveTo, Shortcut
from gesture_hands import FIST, OPEN, View, joints, render
from test_eyes import IMAGE, Desk, calibrated
from test_eyes import look as face

SHOULDERS = np.array([(0.40, 0.55), (0.60, 0.55)])
WIDE = 0.20 * IMAGE
REST = (0.0, 1.0)


def body(t, left=REST, right=REST, aspect=IMAGE, who=None):
    """Pulsos em larguras de ombro, a partir de cada ombro."""
    pose = np.full((33, 3), 0.9, np.float32)
    for side, wrist in ((0, left), (1, right)):
        pose[11 + side, :2] = SHOULDERS[side]
        pose[13 + side, :2] = SHOULDERS[side] + (0, 0.1)
        pose[15 + side, :2] = SHOULDERS[side] + np.array(wrist) * WIDE / (aspect, 1.0)
    return BodyFrame(t, aspect, who, pose)


def swing(*legs, fps=15):
    """Cada trecho: segundos e o fim de cada pulso. O corpo é lido a 15 Hz."""
    t, now, frames = 1.0, (np.array(REST), np.array(REST)), []
    for secs, *ends in legs:
        steps = max(round(secs * fps), 1)
        for i in range(1, steps + 1):
            t += 1 / fps
            at = [a + (np.array(b) - a) * i / steps for a, b in zip(now, ends, strict=True)]
            frames.append(body(t, *at))
        now = tuple(np.array(e, float) for e in ends)
    return frames


def sweeps(frames):
    sweep = Sweep()
    return [way for f in frames if (way := sweep.update(f))]


UP = (0.3, -0.2)


def test_repeating_the_same_side_repeats_and_the_way_back_does_not():
    once = ((0.2, REST, (-0.4, -0.15)), (0.4, REST, (0.3, -0.2)))
    assert sweeps(swing((0.5, REST, UP), (0.5, REST, UP), *once, *once, *once)) == ["left"] * 3


def test_slow_low_and_vertical_moves_are_not_sweeps():
    assert sweeps(swing((0.5, REST, UP), (2.0, REST, (-0.5, -0.2)))) == []
    assert sweeps(swing((0.2, REST, (0.9, 1.0)), (0.2, REST, (-0.4, 1.0)))) == []
    throw = ((0.5, REST, UP), (0.13, REST, (-0.15, -0.35)), (0.2, REST, (0.0, -0.8)))
    assert sweeps(swing(*throw)) == []


def test_two_arms_to_one_side_carry_and_opening_them_does_not():
    ready = (0.5, (-0.2, -0.1), (0.2, -0.1))
    carry = (0.2, (0.3, -0.1), (0.7, -0.1))
    assert sweeps(swing(ready, ready, carry, (0.4, *carry[1:]))) == ["both-right"]
    opened = (0.2, (-0.7, -0.2), (0.7, -0.2))
    assert sweeps(swing(ready, ready, opened, (0.4, *opened[1:]))) == []


def hand(t, pose, y, side="right"):
    view = View(side=side, aspect=IMAGE, scale=1.0)
    return HandFrame(round(t * 30), t, IMAGE, (render(joints(pose), (0.6, y), view),))


def throws(*parts):
    """Trechos (pose, altura, segundos); entre eles a mão some por 0,2 s."""
    throw, t, found = Throw(), 1.0, []
    for pose, y, secs in parts:
        for _ in range(round(secs * 30)):
            t += 1 / 30
            if way := throw.update(t, look(hand(t, pose, y))):
                found.append(way)
        t += 0.2
    return found, throw


def test_a_hand_thrown_up_open_and_pulled_down_closed():
    assert throws((FIST, 0.6, 0.3), (OPEN, 0.4, 0.4))[0] == ["up"]
    found, throw = throws((OPEN, 0.4, 0.4), (FIST, 0.6, 0.3))
    assert found == ["down"] and throw.busy  # a mão que puxou não agarra a janela
    assert throws((FIST, 0.5, 0.3), (OPEN, 0.5, 0.4))[0] == []


class Eyes:
    owner = None
    now = None

    def latest(self):
        return self.now


@pytest.fixture
def rig():
    ran = []
    source = Eyes()
    pipe = Pipeline(
        None, None, Desk(), GestureConfig(move="eyes"), big=BigConfig(head=False),
        stage=Stage(NullShell(), config=StageConfig()), body=source, on_pose=ran.append,
    )  # fmt: skip
    pipe.sight, _ = calibrated()
    pipe.ran = ran
    return pipe


def play(pipe, frames, hands=(), seeing=True):
    out = []
    for i, f in enumerate(frames):
        who = face(0.5, 0.5) if seeing else None
        pipe._body.now = BodyFrame(f.t, f.aspect, who, f.pose)
        frame = hands[i] if hands else HandFrame(i, f.t, f.aspect)
        out += pipe._advance(frame).commands
    return [c.action for c in out if isinstance(c, Shortcut)]


SWEEP = ((0.8, REST, UP), (0.2, REST, (0.8, -0.15)), (0.4, REST, (0.8, -0.15)))


def test_a_sweep_needs_eyes_on_the_screen(rig):
    assert play(rig, swing(*SWEEP)) == [Action.NEXT_WINDOW]


def test_without_eyes_or_with_the_switch_off_nothing_happens(rig):
    assert play(rig, swing(*SWEEP), seeing=False) == []
    rig._big.config.arms = False
    assert play(rig, swing(*SWEEP)) == [] and rig.ran == []


def test_two_arms_carry_the_window(rig):
    both = (0.2, (0.3, -0.1), (0.7, -0.1))
    play(rig, swing((0.8, (-0.2, -0.1), (0.2, -0.1)), both, (0.4, *both[1:])))
    assert rig.ran == ["front:right"]


@pytest.mark.parametrize("engaged", [True, False])
def test_a_throw_needs_the_control_on(rig, engaged):
    hands = [hand(1 + i / 30, FIST, 0.6) for i in range(10)]
    hands += [hand(1.5 + i / 30, OPEN, 0.4) for i in range(12)]
    for f in hands:
        rig._body.now = BodyFrame(f.t, IMAGE, face(0.5, 0.5))
        if engaged and f.t < 1.4:
            rig._engaged = f.t
        rig._advance(f)
    assert rig.ran == (["here:maximize"] if engaged else [])


def test_the_hand_waits_for_the_eyes(rig):
    pointing = EngineState(Mode.POINTING, (0.5, 0.5))
    rig._fixed.t = 10.0
    assert not rig._blind(pointing, 10.0 + BLIND / 2)
    assert rig._blind(pointing, 10.1 + BLIND)
    assert not rig._blind(EngineState(Mode.PINCHING, (0.5, 0.5)), 20.0)  # não larga um arrasto


def test_the_hand_only_nudges_around_the_gaze(rig):
    far = EngineOutput(EngineState(Mode.POINTING, (0.9, 0.5)), (MoveTo(0.9, 0.5),))
    gaze, cursor = np.array((0.9, 0.5)), np.array((1.6, 0.5))
    out = rig._near_gaze(far, cursor, gaze, 0.2)
    assert out.state.cursor == pytest.approx((1.1 / (16 / 9), 0.5))
    assert rig._near_gaze(far, gaze + 0.05, gaze, 0.2) is far
