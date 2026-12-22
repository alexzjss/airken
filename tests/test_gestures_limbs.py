"""Giro da mão, toques na mesa, mão de apoio e olhar."""

import math

import numpy as np
import pytest

import gesture_hands as sim
from airken.big.gaze import Gaze
from airken.gestures.desk import Desk
from airken.gestures.support import Support
from airken.gestures.twist import Twist
from airken.types import EngineOutput, Face, HandFrame, Zoom

RING_PINCH = sim.Pose((0.05, 0.10, 0.52, 0.10), (-0.004, 0.004, -0.012), 16)


# --- giro ---


@pytest.mark.parametrize("pitch", [75, 0])  # braço para a tela; mão erguida, girando no plano
@pytest.mark.parametrize("side", ["left", "right"])
def test_clockwise_is_positive_in_the_image(pitch, side):
    twist, hand = Twist(), sim.joints(sim.LOOSE)
    for i in range(20):
        view = sim.View(side=side, pitch=pitch, roll=2 * i)
        twist.update(sim.render(hand, (0.5, 0.5), view), i / 30)
    for i in range(20, 30):
        twist.update(sim.render(hand, (0.5, 0.5), view), i / 30)
    assert twist.angle == pytest.approx(38, abs=5)


def test_forearm_turn_counts_with_the_hand_raised():
    def turned(to):
        twist, hand = Twist(), sim.joints(sim.LOOSE)
        for i in range(30):
            view = sim.View(yaw=to * min(i, 20) / 20)
            twist.update(sim.render(hand, (0.5, 0.5), view), i / 30)
        return twist.angle

    assert abs(turned(40)) == pytest.approx(40, abs=5)
    assert turned(40) == pytest.approx(-turned(-40), abs=3)


def test_noise_and_opening_fingers_barely_turn():
    s = sim.Sim(noise=1.5 / 1280)
    twist = Twist()
    for i in range(90):
        mix = 0.5 - 0.5 * math.cos(i / 8)
        twist.update(s.hand(sim.OPEN, target=sim.MIDDLE_PINCH, mix=mix), i / 30)
    assert abs(twist.angle) < 12


def test_ring_carries_the_turn():
    s = sim.Sim().arm()
    s.go(sim.LOOSE_V, secs=0.2)
    s.hold(0.3)
    out = s.go(sim.LOOSE_MIDDLE, secs=0.12) + s.hold(0.1)
    for i in range(12):
        s.turn(roll=3 * i)
        out += s.hold(1 / 30)
    out += s.hold(0.2)
    moves = [c for c in out if type(c).__name__ == "RingMove"]
    assert moves and moves[-1].turn > 22


# --- mesa ---


class Table:
    def __init__(self, **view):
        self.view = sim.View(**{"pitch": 40, "scale": 1.2, **view})
        self.desk, self.t, self.fired = Desk(), 0.0, []

    def go(self, a, b=None, secs=0.1, at=(0.5, 0.8), to=None):
        frames = max(round(secs * 30), 1)
        for i in range(1, frames + 1):
            u = i / frames
            place = np.array(at) + (np.array(to or at) - at) * u
            self.t += 1 / 30
            hand = sim.render(sim.joints(a, b or a, u), place, self.view)
            found = self.desk.update(HandFrame(0, self.t, 16 / 9, (hand,)))
            if found >= 0:
                self.fired.append(found)

    def tap(self, pose, gap=0.12, **where):
        self.go(REST, pose, 0.08, **where)
        self.go(pose, secs=0.05, **where)
        self.go(pose, REST, 0.08, **where)
        self.go(REST, secs=gap, **where)


REST = sim.Pose((0.15, 0.12, 0.15, 0.18), (-0.060, -0.030, -0.015))
TOUCHES = {
    0: sim.Pose((0.42, 0.15, 0.12, 0.10), (-0.004, 0.004, -0.012), 8),
    1: sim.Pose((0.10, 0.52, 0.12, 0.10), (-0.004, 0.004, -0.012), 12),
    2: RING_PINCH,
    3: sim.Pose((0.05, 0.05, 0.15, 0.62), (-0.004, 0.004, -0.012), 20),
}


@pytest.mark.parametrize("finger", TOUCHES)
def test_two_taps_on_a_finger(finger):
    table = Table()
    table.go(REST, secs=0.4)
    table.tap(TOUCHES[finger])
    assert table.fired == []
    table.tap(TOUCHES[finger])
    assert table.fired == [finger]


def test_one_tap_slow_taps_or_a_moving_hand_do_nothing():
    table = Table()
    table.go(REST, secs=0.4)
    table.tap(TOUCHES[0], gap=0.9)
    table.tap(TOUCHES[0], gap=0.9)
    table.tap(TOUCHES[0])
    table.tap(TOUCHES[1])
    table.go(REST, TOUCHES[0], 0.08)
    table.go(TOUCHES[0], secs=0.8)  # segurando algo
    table.go(TOUCHES[0], REST, 0.08)
    table.tap(TOUCHES[0], at=(0.3, 0.8))
    table.tap(TOUCHES[0], at=(0.5, 0.8))
    assert table.fired == []


# --- mão de apoio ---


class Two:
    """A direita controla; a esquerda apoia."""

    def __init__(self):
        self.s = sim.Sim().arm((0.1, 0.0))
        self.s.go(sim.LOOSE, secs=0.2)
        self.support, self.helper, self.out, self.modes = Support(), sim.OPEN, [], []

    def go(self, pose=None, to=None, secs=0.2, helper=None):
        s = self.s
        pose, to = pose or s.pose, np.asarray(s.at if to is None else to, dtype=float)
        frames, start = max(round(secs * 30), 1), s.at
        got = []
        for i in range(1, frames + 1):
            u = i / frames
            mine = s.hand(s.pose, start + (to - start) * u, pose, u)
            view = sim.View(side="left")
            other = sim.render(sim.joints(self.helper), s.anchor((-0.25, 0.0)), view)
            s.t += 1 / 30
            frame = HandFrame(0, s.t, s.view.aspect, (other, mine))
            self.support.update(frame, s.engine.hand)
            raw = s.engine.process(frame)
            out = self.support.map(raw, s.engine.travelled[1])
            if self.support.back_to is not None:
                s.engine.jump(*self.support.back_to)
                self.support.back_to = None
            got += out.commands
            self.modes.append(out.state.mode.value)
        s.pose, s.at = pose, to
        return got

    def help(self, pose):
        self.helper = pose
        return self.go(secs=0.4)


def test_open_helper_turns_a_pinch_into_a_window_grab():
    two = Two()
    two.go(secs=0.4)
    assert two.support.pose == "open" and two.support.label == "Mover janela"
    out = two.go(sim.LOOSE_TAP, secs=0.12) + two.go(secs=0.1)
    out += two.go(to=(0.18, 0.0), secs=0.4)
    assert two.modes[-1] == "grabbing"
    out += two.go(sim.LOOSE, secs=0.12) + two.go(secs=0.1)
    assert sim.kinds(out) == ["GrabStart", "GrabEnd"]
    assert any(type(c).__name__ == "GrabMove" for c in out)


def test_closing_the_helper_selects_text_until_it_opens():
    two = Two()
    two.go(secs=0.4)
    out = two.help(sim.FIST)
    assert sim.kinds(out) == [] and two.support.pose == "fist"
    out = two.go(to=(0.16, 0.0), secs=0.4)
    assert sim.kinds(out) == ["ButtonDown"]
    assert next(c for c in out if type(c).__name__ == "ButtonDown").plain
    assert two.modes[-1] == "pinching"
    assert sim.kinds(two.help(sim.OPEN)) == ["ButtonUp"]


def test_a_fist_never_seen_open_means_nothing():
    two = Two()
    two.helper = sim.FIST
    out = two.go(secs=0.5) + two.go(to=(0.16, 0.0), secs=0.4)
    assert two.support.pose == "" and sim.kinds(out) == []


def test_two_fingers_zoom_and_the_cursor_returns():
    two = Two()
    two.go(secs=0.2)
    two.help(sim.TWO)
    assert two.support.pose == "two"
    where = two.s.cursor
    out = two.go(to=(0.1, -0.08), secs=0.5)
    zoomed = sum(c.amount for c in out if isinstance(c, Zoom))
    assert 2.5 < zoomed < 4.5 and all(isinstance(c, Zoom) for c in out)
    two.help(sim.OPEN)
    assert two.s.cursor == pytest.approx(where, abs=0.03)


def test_one_hand_alone_changes_nothing():
    s, support = sim.Sim().arm(), Support()
    for _ in range(10):
        s.t += 1 / 30
        frame = HandFrame(0, s.t, s.view.aspect, (s.hand(),))
        support.update(frame, s.engine.hand)
        raw = s.engine.process(frame)
        assert support.map(raw, 0.0) == EngineOutput(raw.state, raw.commands)
    assert support.hand is None and support.pose == ""


# --- olhar ---


def looks(yaws, pitch=lambda i: 0.0):
    gaze, found = Gaze(), []
    for i, yaw in enumerate(yaws):
        if side := gaze.update(i / 10, Face(yaw, pitch(i), 0, 0.5, 0.4, 0.2)):
            found.append(side)
    return found


def test_turning_and_stopping_chooses_a_side():
    yaws = [4.0] * 10 + [10, 14] + [17.0] * 10 + [10, 5] + [3.0] * 10
    assert looks(yaws) == ["right", "left"]


def test_reading_drifting_and_looking_down_choose_nothing():
    assert looks([3 * math.sin(i / 3) for i in range(100)]) == []
    assert looks([0.15 * i for i in range(100)]) == []
    down = looks([0.0] * 10 + [12.0] * 10 + [0.0] * 10, lambda i: -25.0 if 10 <= i < 20 else 0.0)
    assert down == []
