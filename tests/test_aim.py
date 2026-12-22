"""Acertar só com o olhar: dúvida, segunda olhada, permanência, cabeça e confirmação."""

import math

import numpy as np
import pytest

from airken.aim import Aim, Click, Wink, aside
from airken.big.grip import Grip
from airken.big.hands import look as seen
from airken.config import BigConfig, EyesConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.pipeline import Pipeline
from airken.stage import Stage
from airken.types import (
    BodyFrame,
    ButtonDown,
    GrabEnd,
    GrabStart,
    HandFrame,
    Mode,
    Target,
    TargetSet,
)
from airken.voice.commands import understand
from gesture_hands import FIST, OPEN, PINCH, View, joints, render
from test_eyes import IMAGE, SCREEN, Desk, calibrated
from test_eyes import look as face

ERROR = 0.12
ALONE = Target(0.70, 0.70, 0.74, 0.73, "button")
PAIR = (Target(0.20, 0.20, 0.23, 0.23, "button"), Target(0.25, 0.20, 0.28, 0.23, "button"))
ROW = tuple(Target(0.1 + 0.04 * i, 0.5, 0.13 + 0.04 * i, 0.53, "button") for i in range(12))


class Person:
    """Olha para um ponto da tela por um tempo."""

    def __init__(self, items, **config):
        self.aim = Aim(EyesConfig(**({"dwell": False} | config)))
        self.items, self.t, self.error = items, 0.0, ERROR

    def look(self, x, y, seconds=0.5, head=(0.0, 0.0), menu=False):
        clicks = []
        for _ in range(round(seconds * 30)):
            self.t += 1 / 30
            click = self.aim.update(
                self.t, (x * SCREEN, y), self.error, self.items, SCREEN, head, menu
            )
            clicks += [click] if click else []
        return clicks


def at(target):
    return pytest.approx(((target.x0 + target.x1) / 2, (target.y0 + target.y1) / 2))


def test_a_lonely_button_is_clicked_at_once():
    who = Person((ALONE, *PAIR))
    who.look(0.74, 0.76)
    assert who.aim.item == ALONE
    assert who.aim.confirm(who.t).place == at(ALONE)
    again = who.aim.confirm(who.t + 0.3)
    assert again.place == at(ALONE)  # dois toques seguidos caem no mesmo lugar


def test_neighbours_become_cards_and_the_second_look_decides():
    who = Person((ALONE, *PAIR))
    who.look(0.24, 0.22)
    assert who.aim.confirm(who.t) is None
    view = who.aim.view
    assert view.reading == "cards" and len(view.boxes) == 2
    apart = (view.boxes[1].x0 - view.boxes[0].x0) * SCREEN
    assert apart > 3 * ERROR
    assert who.aim.confirm(who.t + 0.1) is None  # ainda nem deu para ler
    who.look(0.72, 0.55)
    assert who.aim.confirm(who.t).place == at(PAIR[1]) and who.aim.view is None


def test_a_crowd_grows_and_then_splits():
    who = Person(ROW)
    goal = ROW[5]
    x, y = (goal.x0 + goal.x1) / 2, 0.515
    who.look(x + 0.03, y + 0.05)
    assert who.aim.confirm(who.t) is None and who.aim.view.reading == "zoom"
    x0, y0, x1, y1 = who.aim.view.poses[0]
    who.look((x - x0) / (x1 - x0) + 0.02, (y - y0) / (y1 - y0))
    click = who.aim.confirm(who.t)
    if click is None:
        view = who.aim.view
        assert view.reading == "cards"
        card = next(b for b, p in zip(view.boxes, view.poses, strict=True) if p[0] == goal.x0)
        who.look((card.x0 + card.x1) / 2, 0.5)
        click = who.aim.confirm(who.t)
    assert click.place == at(goal)


def test_nothing_known_grows_and_clicks_the_point():
    who = Person(())
    who.look(0.5, 0.5)
    assert who.aim.confirm(who.t) is None and not who.aim.view.boxes
    who.look(0.9, 0.5)
    x0, _, x1, _ = who.aim.view.poses[0] if who.aim.view else (0, 0, 0, 0)
    assert who.aim.confirm(who.t).place[0] == pytest.approx(x0 + 0.9 * (x1 - x0), abs=0.01)


def test_looking_away_or_waiting_closes_it():
    who = Person((ALONE, *PAIR))
    who.look(0.24, 0.22)
    who.aim.confirm(who.t)
    who.look(0.5, 0.98, 1.5)
    assert who.aim.view is None
    who.look(0.24, 0.22)
    who.aim.confirm(who.t)
    who.look(0.4, 0.5, 7)
    assert who.aim.view is None


def test_without_the_second_look_it_takes_the_best():
    who = Person((ALONE, *PAIR), closer=False, cards=False)
    who.look(0.21, 0.22)
    assert who.aim.confirm(who.t).place == at(PAIR[0])


def test_staying_clicks_buttons_once_and_never_links():
    who = Person((ALONE,), dwell=True)
    assert len(who.look(0.72, 0.71, 4)) == 1
    who.look(0.2, 0.2)
    assert len(who.look(0.72, 0.71, 1.5)) == 1
    link = Person((Target(0.70, 0.70, 0.74, 0.73, "link"),), dwell=True)
    assert link.look(0.72, 0.71, 4) == []


def test_hands_free_from_start_to_end():
    who = Person((ALONE, *PAIR), dwell=True)
    assert who.look(0.24, 0.22, 1.3) == [] and who.aim.view.reading == "cards"
    assert [c.place for c in who.look(0.3, 0.5, 1.6)] == [at(PAIR[0])]


def test_a_small_turn_of_the_head_moves_to_the_neighbour():
    who = Person(PAIR)
    who.look(0.21, 0.215, 1.0)
    assert who.aim.item == PAIR[0]
    who.look(0.21, 0.215, 0.5, head=(1.0, 0.0))
    assert who.aim.item == PAIR[0]  # ninguém fica com a cabeça parada
    who.look(0.21, 0.215, 0.5, head=(6.5, 0.0))
    assert who.aim.item == PAIR[1]


def test_a_number_chooses():
    who = Person((ALONE, *PAIR))
    assert who.aim.number(0.0, 1) is None
    who.look(0.24, 0.22)
    who.aim.confirm(who.t)
    assert who.aim.number(who.t, 9) is None
    assert who.aim.number(who.t, 2).place == at(PAIR[1])


def test_only_a_long_wink_counts():
    def shut(seconds):
        wink, t, found = Wink(), 0.0, []
        for level, secs in ((0.1, 0.3), (0.9, seconds), (0.1, 0.2)):
            for _ in range(round(secs * 30)):
                t += 1 / 30
                found.append(wink.update(t, level))
        return max(found)

    assert shut(0.2) == 0 and shut(2.0) == 0
    assert shut(0.6) == pytest.approx(0.6, abs=0.05)


def test_thirds():
    assert [aside((x * SCREEN, 0.5), SCREEN) for x in (-0.1, 0.5, 0.9)] == ["left", "full", "right"]


# --- a mão ---


def hand(t, pose, x=0.6, y=0.5):
    view = View(side="right", aspect=IMAGE, scale=1.0)
    return HandFrame(round(t * 30), t, IMAGE, (render(joints(pose), (x, y), view),))


def asks(*parts):
    grip, t, found = Grip(), 0.0, []
    for pose, secs, y in parts:
        for _ in range(round(secs * 30)):
            t += 1 / 30
            if (ask := grip.update(t, seen(hand(t, pose, y=y)))).kind:
                found.append(ask)
    return found


def test_the_hand_asks_wherever_it_is():
    for y in (0.3, 0.9):
        assert [a.kind for a in asks((OPEN, 0.3, y), (PINCH, 0.4, y), (OPEN, 0.3, y))] == ["click"]
    quick = asks((OPEN, 0.3, 0.5), (FIST, 0.3, 0.5), (OPEN, 0.3, 0.5))
    assert [a.kind for a in quick] == ["take", "drop"] and quick[1].still
    assert not asks((OPEN, 0.3, 0.5), (FIST, 1.5, 0.5), (OPEN, 0.3, 0.5))[1].still
    assert asks((FIST, 1.0, 0.5)) == [] and asks((PINCH, 1.0, 0.5)) == []  # já chegou fechada


# --- tudo junto ---


class Screen:
    def __init__(self, items):
        self.items, self.t = items, 0.0

    def look_at(self, *_): ...

    def look_everywhere(self): ...

    def everywhere(self):
        return TargetSet(self.t, self.items)

    def latest(self):
        return self.everywhere()


class Rig:
    def __init__(self, items, idle=lambda: math.inf, **config):
        self.screen, self.t = Screen(items), 5.0
        self.stage = Stage(NullShell(), self.screen, StageConfig())
        self.pipe = Pipeline(
            None, None, Desk(), GestureConfig(move="eyes"), big=BigConfig(head=False),
            stage=self.stage, body=self, idle_seconds=idle,
            seeing=EyesConfig(**({"dwell": False} | config)),
        )  # fmt: skip
        self.pipe.sight, _ = calibrated()
        self.pipe._enabled = True
        self.body, self.sent = None, []

    owner = None

    def latest(self):
        return self.body

    def play(self, x, y, seconds, pose=None, blink=0.0):
        for _ in range(round(seconds * 30)):
            self.t += 1 / 30
            self.screen.t = self.t
            who = face(x, y)
            who = type(who)(who.yaw, who.pitch, 0, 0.5, 0.5, who.size, blink, 0.0, who.eyes)
            self.body = BodyFrame(self.t, IMAGE, who)
            frame = hand(self.t, pose) if pose else HandFrame(0, self.t, IMAGE)
            output = self.pipe._advance(frame)
            self.stage.map((), output.state, self.t)
            self.sent += output.commands
        return output.state

    def clicks(self):
        return [(c.x, c.y) for c in self.sent if isinstance(c, ButtonDown)]


@pytest.mark.parametrize("how", ["pinch", "fist", "wink", "voice", "stay"])
def test_every_way_of_clicking(how):
    rig = Rig((ALONE,), dwell=how == "stay")
    rig.play(0.72, 0.72, 0.6, OPEN if how in ("pinch", "fist") else None)
    assert rig.pipe._sight_state.mode is Mode.POINTING and not rig.clicks()
    if how in ("pinch", "fist"):
        rig.play(0.72, 0.72, 0.3, PINCH if how == "pinch" else FIST)
        rig.play(0.72, 0.72, 0.3, OPEN)
    elif how == "wink":
        rig.play(0.72, 0.72, 0.6, blink=0.9)
        rig.play(0.72, 0.72, 0.2)
    elif how == "voice":
        rig.stage.press()
        rig.play(0.72, 0.72, 0.1)
    else:
        rig.play(0.72, 0.72, 1.0)
    assert rig.clicks() == [at(ALONE)]


def test_the_doubt_is_shown_and_a_spoken_number_solves_it():
    rig = Rig((ALONE, *PAIR))
    rig.play(0.24, 0.22, 0.6)
    assert rig.stage.press() is None
    rig.play(0.24, 0.22, 0.2)
    assert rig.stage.view.kind == "closer" and rig.stage.numbered and not rig.clicks()
    assert understand("número dois", labels=True).value == "2"
    assert rig.stage.choose_label(2) and not rig.stage.choose_label(7)
    rig.play(0.24, 0.22, 0.1)
    assert rig.clicks() == [at(PAIR[1])] and not rig.stage.view.kind


def test_a_closed_hand_carries_the_window_to_the_gaze():
    rig = Rig((ALONE,))
    rig.play(0.72, 0.72, 0.6, OPEN)
    state = rig.play(0.72, 0.72, 0.3, FIST)
    assert state.mode is Mode.GRABBING
    rig.play(0.1, 0.5, 0.8, FIST)
    assert rig.stage.view.kind == "zone"
    rig.play(0.1, 0.5, 0.3, OPEN)
    start, end = (next(c for c in rig.sent if isinstance(c, k)) for k in (GrabStart, GrabEnd))
    assert (start.x, start.y) == at(ALONE) and end.zone == "left" and not rig.clicks()


def test_real_typing_takes_over():
    idle = [math.inf]
    rig = Rig((ALONE,), idle=lambda: idle[0], dwell=True)
    rig.play(0.72, 0.72, 0.5)
    rig.pipe._sent_t = rig.t - 5
    idle[0] = 0.05
    assert rig.play(0.72, 0.72, 2.0).mode is Mode.IDLE and not rig.clicks()
    idle[0] = math.inf
    assert rig.play(0.72, 0.72, 2.2).mode is Mode.POINTING


def test_eyes_away_from_the_screen_do_nothing():
    rig = Rig((ALONE,), dwell=True)
    assert rig.play(1.9, 0.5, 2.0).mode is Mode.IDLE and not rig.clicks()
    assert np.isfinite(rig.pipe._fixed.place).all()
    assert Click((0.1, 0.1)).count == 1
