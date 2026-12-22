from __future__ import annotations

import numpy as np
import pytest

from airken.big.hands import look
from airken.big.pair import SPLIT_LIMITS, Pair
from airken.handmodel import CORNER
from airken.types import HandFrame, Mode, Split
from gesture_hands import FIST, LOOSE, OPEN, PINCH, View, joints, render


class Two:
    """Duas mãos em metros a partir do centro da imagem; a esquerda é a de apoio."""

    def __init__(self, aspect=16 / 9, scale=1.2):
        self.pair, self.t = Pair(), 10.0
        self.view = View(aspect=aspect, scale=scale)
        self.at = (np.array((-0.15, 0.0)), np.array((0.15, 0.0)))
        self.out = []

    def go(self, poses, secs, left=None, right=None, mode=Mode.POINTING):
        start = self.at
        end = tuple(
            s if to is None else np.array(to) for s, to in zip(start, (left, right), strict=True)
        )
        steps, new = round(secs * 30), []
        for i in range(1, steps + 1):
            at = [s + (e - s) * i / steps for s, e in zip(start, end, strict=True)]
            hands = [
                render(
                    joints(pose),
                    0.5 + place * self.view.scale / (self.view.aspect, 1.0),
                    View(side=side, aspect=self.view.aspect, scale=self.view.scale),
                )
                for pose, place, side in zip(poses, at, ("left", "right"), strict=True)
            ]
            self.t += 1 / 30
            frame = HandFrame(i, self.t, self.view.aspect, tuple(hands))
            new.append(
                self.pair.update(self.t, look(frame), mode, hands[0], self.view.aspect, 16 / 9)
            )
        self.at = end
        self.out += new
        return new


def events(out):
    return [o.event for o in out if o.event]


@pytest.mark.parametrize("aspect", [16 / 9, 9 / 16])
def test_palms_apart_open_and_together_close(aspect):
    two = Two(aspect, scale=1.2)
    two.go((OPEN, OPEN), 0.4, (-0.09, 0), (0.09, 0))
    assert events(two.go((OPEN, OPEN), 0.5, (-0.19, 0), (0.19, 0))) == ["spread"]
    assert events(two.go((OPEN, OPEN), 1.8)) == []
    assert events(two.go((OPEN, OPEN), 0.5, (-0.09, 0), (0.09, 0))) == ["gather"]


def test_two_open_hands_talking_do_nothing():
    two = Two()
    for swing in (0.05, -0.05, 0.05, -0.05):
        two.go((OPEN, OPEN), 0.4, (-0.17 + swing, 0.02), (0.17 + swing, 0))
    two.go((OPEN, LOOSE), 0.8, (-0.25, 0), (0.25, 0))
    assert events(two.out) == []


def test_a_still_frame_shoots_what_it_showed():
    two = Two()
    still = two.go((CORNER, CORNER), 2.0, (-0.12, -0.06), (0.12, 0.06))
    assert events(still) == []  # ainda andando
    still = two.go((CORNER, CORNER), 1.2)
    assert events(still) == ["shot"]
    index = next(i for i, o in enumerate(still) if o.event)
    box, before = still[index].frame, still[index - 1].frame
    assert 0 < box.x0 < 0.4 < 0.6 < box.x1 < 1 and box.y0 < 0.4 and box.y1 > 0.5
    assert before.x0 == pytest.approx(box.x0, abs=0.02)


def test_leaving_the_frame_pose_cancels():
    two = Two()
    out = two.go((CORNER, CORNER), 0.7)
    assert out[-1].frame is not None
    out = two.go((OPEN, LOOSE), 1.0)
    assert events(two.out) == [] and out[-1].frame is None


def test_second_fist_takes_the_window_behind_and_moves_the_split():
    two = Two()
    two.go((OPEN, FIST), 1.2, mode=Mode.GRABBING)
    out = two.go((FIST, FIST), 0.2, mode=Mode.GRABBING)
    first = [c for o in out for c in o.commands]
    assert first[0] == Split(0.5, left=False)  # a mão que já segurava está à direita
    two.go((FIST, FIST), 0.5, (0.15, 0), (0.45, 0))
    two.go((OPEN, FIST), 0.4)
    commands = [c for o in two.out for c in o.commands]
    assert commands[-1] == Split(SPLIT_LIMITS[1], left=False, done=True)
    assert sum(c.done for c in commands) == 1


def test_two_fists_closing_together_are_not_a_split():
    two = Two()
    two.go((OPEN, OPEN), 0.4, mode=Mode.POINTING)
    two.go((FIST, FIST), 2.0, mode=Mode.GRABBING)
    assert not any(o.commands for o in two.out)


def touch(two, pose, finger, secs):
    """Leva a ponta do indicador direito à ponta de um dedo da mão esquerda."""
    palm = two.at[0]
    left = render(joints(OPEN), (0.5, 0.5), View(side="left", aspect=1.0, scale=1.0))
    right = render(joints(LOOSE), (0.5, 0.5), View(aspect=1.0, scale=1.0))
    tip = left.points[4 * (finger + 1)] - 0.5
    return two.go((OPEN, pose), secs, None, palm + tip - (right.points[8] - 0.5))


def test_pointing_at_a_finger_shows_the_menu_and_a_pinch_picks():
    two = Two()
    assert all(o.finger < 0 for o in two.go((OPEN, LOOSE), 0.6))
    touch(two, LOOSE, 1, 0.4)
    out = touch(two, LOOSE, 1, 0.4)
    assert out[-1].finger == 1 and out[-1].capture
    out = touch(two, LOOSE, 3, 0.4)
    assert out[-1].finger == 3
    (tap,) = [o for o in touch(two, PINCH, 3, 0.2) if o.event]
    assert (tap.event, tap.finger) == ("tap", 3)


def test_moving_away_closes_the_menu():
    two = Two()
    touch(two, LOOSE, 2, 0.4)
    assert touch(two, LOOSE, 2, 0.4)[-1].finger == 2
    out = two.go((OPEN, LOOSE), 0.8, None, (0.25, 0.1))
    assert out[-1].finger < 0 and events(two.out) == []


def test_open_hands_close_together_do_not_ask_for_the_menu():
    two = Two()
    touch(two, OPEN, 2, 0.4)
    assert all(o.finger < 0 for o in touch(two, OPEN, 2, 0.8))


@pytest.mark.parametrize("aspect", [16 / 9, 9 / 16])
def test_closed_hands_thrown_open_and_pulled_back(aspect):
    two = Two(aspect, scale=1.0)
    two.go((FIST, FIST), 0.3, (-0.08, 0.1), (0.08, 0.1))
    two.t += 0.2  # no meio do gesto as mãos borram e somem
    two.at = (np.array((-0.15, -0.05)), np.array((0.15, -0.05)))
    (out,) = [o for o in two.go((OPEN, OPEN), 0.5) if o.event]
    assert out.event == "spread" and out.thrown
    two.t += 0.2
    two.at = (np.array((-0.08, 0.1)), np.array((0.08, 0.1)))
    (out,) = [o for o in two.go((FIST, FIST), 0.3) if o.event]
    assert out.event == "gather" and out.thrown


def test_a_window_in_the_fist_is_not_a_burst():
    two = Two(scale=1.0)
    two.go((FIST, FIST), 0.3, (-0.08, 0.1), (0.08, 0.1), Mode.GRABBING)
    two.at = (np.array((-0.15, -0.05)), np.array((0.15, -0.05)))
    assert events(two.go((OPEN, OPEN), 0.5, mode=Mode.GRABBING)) == []
