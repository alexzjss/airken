import math

import pytest

import gesture_hands as sim
from airken.config import GestureConfig
from airken.gestures.habit import EASE_LEAST, SPEED_HIGH, SPEED_LOW, Habit, Learnt
from airken.types import ButtonDown, ButtonUp, EngineState, Mode, MoveTo

ASPECT = 16 / 9
CONFIG = GestureConfig()


class User:
    """Leva o cursor a um ponto e clica, com ganho e hábitos próprios."""

    def __init__(self, habit: Habit) -> None:
        self.habit, self.t, self.at = habit, 0.0, (0.2, 0.5)

    def step(self, commands=(), pinch=0.0, press=None):
        self.t += 1 / 30
        state = EngineState(Mode.POINTING, self.at, pinch=pinch)
        return self.habit.watch(self.t, commands, state, press, CONFIG, ASPECT)

    def go(self, path) -> None:
        for x in path:
            self.at = (x, 0.5)
            self.step((MoveTo(*self.at),))

    def rest(self, frames=12) -> None:
        for _ in range(frames):
            self.step((MoveTo(*self.at),))

    def click(self, press=(0.8, 0.25)) -> None:
        self.step((ButtonDown(*self.at),))
        self.step((ButtonUp(*self.at),), press=press)

    def almost(self) -> None:
        for pinch in (0.1, 0.5, 0.85, 0.5, 0.1):
            self.step((MoveTo(*self.at),), pinch)


def curve(a, b, frames=12):
    for i in range(1, frames + 1):
        u = i / frames
        yield a + (b - a) * u * u * (3 - 2 * u)


def trips(user, target, times):
    for i in range(times):
        a, b = (0.2, 0.7) if i % 2 == 0 else (0.7, 0.2)
        user.rest()
        user.go(curve(user.at[0], a))
        user.rest()
        target(user, a, b)
        user.rest(3)
        user.click()


def test_overshooting_slows_down_within_limits():
    def past(user, a, b):
        far = b + 0.2 * (b - a)
        user.go(curve(a, far))
        user.go(curve(far, b, 6))

    habit = Habit()
    trips(User(habit), past, 10)
    assert SPEED_LOW < habit.learnt.speed < 0.9
    trips(User(habit), past, 60)
    assert habit.learnt.speed == pytest.approx(SPEED_LOW)
    assert habit.apply(CONFIG).pointer_speed == pytest.approx(SPEED_LOW)


def test_many_strokes_speed_up_and_clean_ones_change_nothing():
    def rowing(user, a, b):
        for i in range(4):
            user.go(curve(a + (b - a) * i / 4, a + (b - a) * (i + 1) / 4, 10))

    habit = Habit()
    trips(User(habit), rowing, 10)
    assert 1.05 < habit.learnt.speed <= SPEED_HIGH
    before = habit.learnt.speed
    trips(User(habit), lambda user, a, b: user.go(curve(a, b)), 30)
    assert 1.0 <= habit.learnt.speed < before
    clean = Habit()
    trips(User(clean), lambda user, a, b: user.go(curve(a, b)), 20)
    assert clean.learnt.speed == 1.0


def test_almost_pinches_make_the_click_easier_but_only_when_repeated():
    habit = Habit()
    user = User(habit)
    for _ in range(40):
        user.rest(4)
        user.almost()
        user.click()
    assert habit.learnt.ease == pytest.approx(EASE_LEAST)
    easier = habit.apply(CONFIG)
    assert easier.pinch_closed > CONFIG.pinch_closed
    alone = Habit()
    user = User(alone)
    for _ in range(10):
        user.almost()
        user.rest(80)  # desistiu: não era uma tentativa de clique
        user.click()
    assert alone.learnt.ease == 1.0


def test_profile_follows_the_hand_and_never_makes_clicking_harder():
    habit = Habit()
    user = User(habit)
    for _ in range(80):
        user.rest(4)
        user.click(press=(0.62, 0.10))
    tuned = habit.apply(CONFIG)
    assert tuned.pinch_open < CONFIG.pinch_open

    def level(c):
        return c.pinch_closed + 0.4 * (c.pinch_open - c.pinch_closed)

    assert level(tuned) >= level(CONFIG) - 1e-9


def test_shaky_hand_gets_steadier():
    habit = Habit()
    user = User(habit)
    for _ in range(10):
        user.go(0.5 + 0.006 * (-1) ** i for i in range(12))
        user.click()
    assert habit.learnt.calm > 0.1
    assert habit.apply(CONFIG).smoothing > CONFIG.smoothing


def test_can_be_turned_off_saved_and_forgotten(tmp_path):
    habit = Habit(tmp_path / "habit.json")
    habit.learnt = Learnt(speed=0.9, ease=0.9, clicks=12)
    assert habit.apply(GestureConfig(learn=False)) == GestureConfig(learn=False)
    habit.save()
    assert Habit(tmp_path / "habit.json").learnt == habit.learnt
    habit.forget()
    assert Habit(tmp_path / "habit.json").learnt == Learnt()
    for bad in ("{", '{"speed": "x"}', '{"speed": 99, "ease": NaN}', "[]"):
        (tmp_path / "habit.json").write_text(bad)
        assert SPEED_LOW <= Habit(tmp_path / "habit.json").learnt.speed <= SPEED_HIGH


SIDE = sim.Pose((0.0, 0.75, 0.85, 0.85), (-0.004, 0.004, -0.004), 6)


def test_thumb_on_the_side_slows_the_cursor_and_a_pinch_still_clicks():
    def travel(pose):
        s = sim.Sim().arm()
        s.go(pose, secs=0.2)
        s.hold(0.5)
        fine, before = s.engine._state().fine, s.cursor
        s.go(to=(0.02, 0.0), secs=0.5)
        return fine, math.dist(before, s.cursor), s

    slow, short, s = travel(SIDE)
    normal, long, _ = travel(sim.LOOSE)
    assert slow and not normal
    assert 0 < short < 0.5 * long
    out = s.go(sim.POINT_PINCH, secs=0.15) + s.hold(0.2) + s.go(sim.LOOSE, secs=0.15)
    assert "ButtonDown" in sim.kinds(out) and "ButtonUp" in sim.kinds(out + s.hold(0.2))


def test_fine_aim_ends_when_the_hand_leaves_in_a_hurry():
    s = sim.Sim().arm()
    s.go(SIDE, secs=0.2)
    s.hold(0.5)
    assert s.engine._state().fine
    s.go(to=(0.2, 0.0), secs=0.3)
    assert not s.engine._state().fine
