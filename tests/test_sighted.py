"""A prática do olhar, feita por uma pessoa simulada, do começo ao fim."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from airken.config import Config
from airken.sighted import CLOSE, FAR, SightTutorial, wanted
from airken.stage import hop
from airken.types import Action, EngineState, GrabEnd, Scroll, Shortcut
from gesture_hands import FIST, OPEN, PINCH
from test_aim import Rig, hand
from test_eyes import SCREEN

STATE = EngineState()


def practise(rig):
    tutorial = SightTutorial(Config(), SCREEN)
    rig.pipe._practice, feed = tutorial, rig.pipe._advance
    rig.ran = []
    rig.pipe._on_pose = rig.ran.append

    def advance(frame):
        output = feed(frame)
        tutorial.feed(output.commands, output.state, rig.t)
        return output

    rig.pipe._advance = advance
    return tutorial


def test_a_person_gets_through_the_lessons_of_the_eyes():
    rig = Rig(())
    tutorial = practise(rig)

    def pinch(place):
        rig.play(*place, 0.7, OPEN)
        rig.play(*place, 0.2, PINCH)
        rig.play(*place, 0.3, OPEN)

    def cheer(name):
        assert tutorial.view.step.id == name and tutorial.view.cheer
        rig.play(0.5, 0.95, 1.3)

    for index in (0, 1, 2):
        rig.play(*hop.centre(FAR[index]), 1.0)
    cheer("look")
    rig.play(*hop.centre(FAR[1]), 2.0)
    assert tutorial.view.done == 0  # olhar não basta nesta lição
    pinch(hop.centre(FAR[2]))
    assert tutorial.view.done == 0 and "fora" in tutorial.view.note
    for index in (1, 0):
        pinch(hop.centre(FAR[index]))
    cheer("click")
    for index in (2, 0):
        rig.play(*hop.centre(FAR[index]), 1.8)
    cheer("dwell")
    rig.play(*hop.centre(FAR[1]), 0.6)
    rig.play(*hop.centre(FAR[1]), 0.6, blink=1.0)
    rig.play(*hop.centre(FAR[1]), 0.2)
    cheer("blink")
    for index in (2, 0):
        pinch(hop.centre(CLOSE[index]))
        view = tutorial.view
        if view.closer is not None:
            assert len(set(view.names)) == len(view.names)
            pinch(hop.centre(view.closer.boxes[view.names.index("ABC"[index])]))
    cheer("closer")
    rig.play(0.5, 0.5, 0.6, OPEN)
    rig.play(0.5, 0.5, 0.3, FIST)
    rig.play(0.9, 0.5, 1.0, FIST)
    rig.play(0.9, 0.5, 0.3, OPEN)
    cheer("carry")
    assert rig.stage.closer is None and rig.stage.view.kind == "" and rig.ran == []


def test_arms_and_scroll_count_without_touching_windows():
    tutorial = SightTutorial(Config(), SCREEN)
    while tutorial.view.step.id != "carry":
        tutorial.skip()
    tutorial.feed([GrabEnd(0.5, 0.5, zone="full")], STATE, 1.0)
    assert not tutorial.view.cheer and tutorial.view.note
    tutorial.feed([GrabEnd(0.5, 0.5, zone="right")], STATE, 2.0)
    assert tutorial.view.cheer
    tutorial.feed([], STATE, 4.0)
    for i in range(10):
        tutorial.feed([Scroll(0.0, -0.5)], STATE, 5.0 + i / 30)
    assert tutorial.view.step.id == "scroll" and tutorial.view.cheer
    tutorial.feed([], STATE, 8.0)
    tutorial.feed([Shortcut(Action.PREV_WINDOW)], STATE, 9.0)
    tutorial.feed([], STATE, 11.0)
    tutorial.pose("here:minimize")
    assert tutorial.view.step.id == "up" and "contrário" in tutorial.view.note
    tutorial.pose("here:maximize")
    tutorial.feed([], STATE, 12.0)
    tutorial.feed([], STATE, 14.0)
    assert tutorial.view.step.id == "down"
    tutorial.back()
    assert tutorial.view.step.id == "up"
    tutorial.skip()
    tutorial.skip()
    assert tutorial.view.finished


def test_a_throw_in_practice_does_nothing_to_windows():
    rig = Rig(())
    tutorial = practise(rig)
    while tutorial.view.step.id != "up":
        tutorial.skip()
    rig.play(0.5, 0.5, 0.5)
    for pose, y, frames in ((FIST, 0.6, 10), (OPEN, 0.4, 12)):
        for _ in range(frames):
            rig.t += 1 / 30
            rig.pipe._advance(hand(rig.t, pose, y=y))
    assert rig.ran == []


def test_what_is_off_is_not_taught():
    config = Config()
    config.eyes.dwell = config.eyes.blink = config.eyes.closer = config.eyes.cards = False
    config.big.arms = False
    assert [s.id for s in wanted(config)] == ["look", "click", "carry", "scroll"]


@pytest.mark.parametrize("cards", [True, False])
def test_every_lesson_paints(cards):
    from PySide6.QtWidgets import QApplication

    from airken.aim import Aim
    from airken.ui.lessons import SightLessons

    QApplication.instance() or QApplication([])
    config = Config()
    config.eyes.cards = cards
    tutorial = SightTutorial(config, SCREEN)
    window = SightLessons(tutorial)
    window.resize(960, 540)
    while not tutorial.view.finished:
        aim, step = Aim(tutorial.seeing), tutorial.view.step
        for i in range(20):
            aim.update(i / 30, (0.5 * SCREEN, 0.545), 0.12, tutorial.items, SCREEN)
        aim.confirm(20 / 30)
        tutorial.see(aim, 1.0)
        assert (tutorial.view.closer is not None) == (step.id == "closer")
        window.tick()
        assert not window.grab().isNull()
        tutorial.skip()
    window.close()
