import pytest

from airken.config import GestureConfig
from airken.gestures import TrainingSession
from airken.types import HandFrame
from gesture_hands import (
    LOOSE_MIDDLE,
    LOOSE_TWO,
    LOOSE_V,
    LOOSE_V_TAP,
    OBLIQUE,
    OPEN,
    Sim,
)


class Trainee(Sim):
    def __init__(self, **kw):
        super().__init__(**{**OBLIQUE, "fps": 24, "flicker": 0.1, **kw})
        self.session = TrainingSession(self.config)
        self.pose = LOOSE_V
        self.seen = []

    def feed(self, *hands):
        self.t += 1 / self.fps
        self.seen.append(self.session.update(HandFrame(0, self.t, self.view.aspect, hands)))
        return []

    @property
    def last(self):
        return self.seen[-1]

    def tap(self, pose, times):
        for _ in range(times):
            self.go(pose, secs=0.25)
            self.hold(0.15)
            self.go(LOOSE_V, secs=0.25)
            self.hold(0.2)


@pytest.mark.parametrize("aspect, seed", [(9 / 16, 0), (9 / 16, 1), (16 / 9, 2), (4 / 3, 3)])
def test_full_training_takes_about_twenty_seconds(aspect, seed):
    user = Trainee(aspect=aspect, seed=seed)
    start = user.t
    user.hold(2.8)
    assert user.last.step == "pinch"
    user.tap(LOOSE_V_TAP, 4)
    assert user.last.step == "middle"
    user.tap(LOOSE_MIDDLE, 3)
    assert user.last.step == "scroll"
    user.go(LOOSE_TWO)
    user.hold(1.3)
    assert user.last.step == "done" and user.last.progress == 1.0
    assert user.t - start < 20
    profile = user.last.profile
    assert profile["trained"] is True
    assert set(profile) <= {f for f in GestureConfig.__dataclass_fields__}
    assert profile["pinch_open"] - profile["pinch_closed"] > 0.15
    assert profile["middle_open"] - profile["middle_closed"] > 0.15
    # O perfil funciona no motor
    sim = Sim(config=GestureConfig(**profile), **{**OBLIQUE, "fps": 24, "aspect": aspect}).arm()
    sim.go(LOOSE_V)
    sim.hold(0.5)
    sim.go(LOOSE_V_TAP, secs=0.12)
    sim.hold(0.1)
    assert sim.mode.value == "pinching"


def test_unmeasured_middle_keeps_the_defaults():
    user = Trainee()
    user.hold(2.8)
    user.tap(LOOSE_V_TAP, 4)
    user.hold(6)
    assert "médio" in user.last.message
    user.hold(5)
    user.go(LOOSE_TWO)
    user.hold(1.3)
    assert user.last.step == "done"
    assert user.last.profile["middle_open"] == GestureConfig().middle_open


def test_without_pinches_it_fails_without_a_profile():
    user = Trainee()
    user.hold(36)
    assert user.last.step == "failed" and user.last.profile is None
    assert "tente de novo" in user.last.message


def test_a_missing_hand_pauses_and_warns():
    user = Trainee()
    user.gone(1)
    assert "Mostre a mão" in user.last.message
    user.hold(2.8)
    assert user.last.step == "pinch"
    user.gone(20)
    assert user.last.step == "pinch"
    user.tap(LOOSE_V_TAP, 4)
    assert user.last.step == "middle"


def test_rotating_the_phone_does_not_invent_pinches():
    user = Trainee()
    user.hold(2.8)
    user.tap(LOOSE_V_TAP, 1)
    before = user.last.progress
    user.turn(aspect=16 / 9, scale=1.8)
    user.hold(1)
    assert user.last.progress == before
    user.tap(LOOSE_V_TAP, 3)
    assert user.last.step == "middle"


def test_relaxed_open_hand_also_works():
    user = Trainee(roll=0, pitch=0, yaw=0)
    user.pose = OPEN
    user.hold(2.8)
    assert user.last.step == "pinch"
