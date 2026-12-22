import pytest

from airken.config import GestureConfig
from airken.gestures import CalibrationSession
from airken.types import HandFrame
from gesture_hands import OPEN, PINCH, Sim, View, joints, render


class Rig:
    def __init__(self, fps=30, **config):
        self.session = CalibrationSession(GestureConfig(**config))
        self.fps, self.t, self.view = fps, 5.0, View()

    def show(self, pose, at, secs):
        for _ in range(max(1, round(secs * self.fps))):
            self.t += 1 / self.fps
            hands = () if pose is None else (render(joints(pose), at, self.view),)
            status = self.session.update(HandFrame(0, self.t, self.view.aspect, hands))
        return status


@pytest.fixture(params=[20, 30, 60])
def rig(request):
    return Rig(request.param)


def test_two_corners_define_the_zone_seen_by_the_engine(rig):
    assert rig.show(OPEN, (0.3, 0.3), 0.2).step == "top_left"
    middle = rig.show(PINCH, (0.3, 0.3), 0.35)
    assert middle.step == "top_left" and 0.3 < middle.progress < 0.8
    assert rig.show(PINCH, (0.3, 0.3), 0.5).step == "bottom_right"
    # Sem soltar a pinça, o segundo canto não conta
    status = rig.show(PINCH, (0.7, 0.75), 1.5)
    assert status.step == "bottom_right" and "Abra" in status.message
    rig.show(OPEN, (0.7, 0.75), 0.2)
    status = rig.show(PINCH, (0.7, 0.75), 0.9)
    assert status.step == "done" and status.progress == 1.0
    assert status.zone == pytest.approx((0.3, 0.3, 0.7, 0.75), abs=0.01)

    names = ("zone_x0", "zone_y0", "zone_x1", "zone_y1")
    sim = Sim(config=GestureConfig(**dict(zip(names, status.zone, strict=True))))
    hand = render(joints(OPEN), (0.7, 0.75), sim.view)
    for _ in range(40):
        sim.feed(hand)
    assert sim.states[-1].cursor == pytest.approx((1.0, 1.0), abs=0.01)


def test_moving_hand_never_completes_a_corner(rig):
    rig.show(OPEN, (0.2, 0.3), 0.2)
    for i in range(20):
        status = rig.show(PINCH, (0.2 + 0.03 * i, 0.3), 0.1)
    assert status.step == "top_left"


@pytest.mark.parametrize("second, word", [((0.54, 0.54), "pequena"), ((0.2, 0.2), "abaixo")])
def test_bad_zone_restarts_with_an_explanation(rig, second, word):
    rig.show(OPEN, (0.5, 0.5), 0.2)
    rig.show(PINCH, (0.5, 0.5), 0.9)
    rig.show(OPEN, second, 0.2)
    status = rig.show(PINCH, second, 0.9)
    assert status.step == "top_left" and status.zone is None
    assert word in status.message
    assert word in rig.show(None, second, 0.2).message  # o aviso não some sozinho
    rig.show(OPEN, (0.2, 0.2), 0.2)
    assert rig.show(PINCH, (0.2, 0.2), 0.9).step == "bottom_right"


def test_losing_the_hand_restarts_the_hold(rig):
    rig.show(OPEN, (0.3, 0.3), 0.2)
    rig.show(PINCH, (0.3, 0.3), 0.4)
    assert rig.show(None, None, 0.4).progress == 0
    assert rig.show(PINCH, (0.3, 0.3), 0.3).step == "top_left"


def test_starting_already_pinched_asks_to_open(rig):
    status = rig.show(PINCH, (0.3, 0.3), 1.0)
    assert status.step == "top_left" and "Abra" in status.message


def test_respects_the_control_side():
    rig = Rig(control_side="left")
    rig.show(OPEN, (0.3, 0.3), 0.2)
    assert rig.show(PINCH, (0.3, 0.3), 0.9).step == "top_left"
