"""Passo a passo inicial: perfis, posição do celular, prática e tela de gestos."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dataclasses import fields

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import gesture_hands as sim
from airken import catalog, profiles
from airken.config import Config
from airken.fit import Fit
from airken.gestures.poses import POSES
from airken.handmodel import joints
from airken.stage import menus
from airken.tutorial import DOTS, LESSONS, Tutorial
from airken.types import (
    ButtonDown,
    CaptureStatus,
    EngineState,
    Frame,
    GrabEnd,
    GrabMove,
    GrabStart,
    HandFrame,
    Mode,
    RingEnd,
    RingStart,
    Scroll,
)
from airken.ui.actions import ACTIONS as POSE_ACTIONS
from airken.ui.panel import ControlPanel

POINT = EngineState(Mode.POINTING, (0.5, 0.5))


# --- perfis e catálogo ---


def test_each_profile_is_recognised_until_something_changes():
    config = Config()
    assert profiles.match(config) == "full"
    for profile in profiles.PROFILES:
        config.gestures.pointer_speed = 1.7
        profiles.apply(config, profile.id)
        assert profiles.match(config) == profile.id
        assert config.gestures.pointer_speed == 1.7  # o gosto da pessoa não muda com o perfil
    profiles.apply(config, "couch")
    config.stage.dial = False
    assert profiles.match(config) == ""


def test_profiles_and_cards_only_name_fields_that_exist():
    known = {
        f"{section.name}.{item.name}"
        for section in fields(Config())
        for item in fields(getattr(Config(), section.name))
    }
    for profile in profiles.PROFILES:
        assert set(profile.changes) <= known
    for gesture in catalog.GESTURES:
        assert not gesture.switch or gesture.switch in known
        assert all(f"stage.{name}" in known for name, _ in gesture.actions)
        assert gesture.clip or gesture.figure
    actions = {data for _, data in POSE_ACTIONS}
    stage = Config().stage
    assert {getattr(stage, n) for g in catalog.GESTURES for n, _ in g.actions} <= actions
    assert menus  # os ids existem lá; a interface só os repete


def test_switching_a_pose_off_and_on_gives_back_its_action():
    config, card = Config(), catalog.BY_ID["horns"]
    catalog.set_enabled(card, config, False)
    assert config.stage.horns == "" and not catalog.enabled(card, config)
    catalog.set_enabled(card, config, True)
    assert config.stage.horns == "do:draw"


def test_conflicts_name_the_other_gesture():
    config = Config()
    config.stage.tap_pinky = "act:play_pause"
    found = catalog.conflicts(config)
    config.stage.horns = config.stage.three
    found = catalog.conflicts(config, [("obj:take", "Pegar ou soltar")])
    assert "Pegar ou soltar" in found["three"] and "Três dedos" in found["horns"]
    assert "support" not in found and "two_hands" not in found  # convivem


@pytest.mark.parametrize("name", POSES)
def test_the_animated_pose_is_the_one_the_camera_accepts(name):
    from airken.gestures.poses import Poses

    pose = catalog.BY_ID[name].clip[1].pose
    poses, fired = Poses(), []
    for i in range(30):
        hand = sim.render(joints(pose), (0.5, 0.5), sim.View())
        frame = HandFrame(i, i / 30, 16 / 9, (hand,))
        fired.append(poses.update(frame, frozenset(POSES))[0])
    assert [f for f in fired if f] == [name]


# --- posição do celular ---


def look(fit, brightness=130, at=(0.5, 0.5), scene=None, scale=1.6, frames=12, **view):
    image = np.full((360, 640, 3), scene if scene is not None else brightness, np.uint8)
    hand = sim.render(joints(sim.OPEN), at, sim.View(scale=scale, **view))
    if scene is not None:  # a mão numa imagem não espelhada
        x = 1 - hand.points[:, 0]
        rows = slice(max(int(hand.points[:, 1].min() * 360), 0), int(hand.points[:, 1].max() * 360))
        image[rows, max(int(x.min() * 640), 0) : int(x.max() * 640)] = brightness
    for i in range(frames):
        t = 10 + i / 20
        fit.update(Frame(image, i, t), HandFrame(i, t, 640 / 360, (hand,)))
    return {check.name: check for check in fit.checks(55.0)}


def test_a_good_place_passes_and_silence_waits():
    assert not Fit.good(Fit().checks(0.0))
    fit = Fit()
    checks = look(fit)
    assert Fit.good(tuple(checks.values())), checks


@pytest.mark.parametrize(
    ("setup", "name", "word"),
    [
        (dict(brightness=20), "light", "escuro"),
        (dict(brightness=60), "light", "Pouca luz"),
        (dict(brightness=70, scene=230, at=(0.3, 0.5)), "light", "atrás"),
        (dict(scale=0.5), "distance", "aproxime"),
        (dict(scale=3.8), "distance", "afaste"),
        (dict(at=(0.12, 0.5)), "place", "esquerda"),
        (dict(at=(0.88, 0.5)), "place", "direita"),
        (dict(at=(0.5, 0.9)), "place", "para baixo"),
    ],
)
def test_each_problem_says_what_to_do(setup, name, word):
    checks = look(Fit(), **setup)
    assert checks[name].state == "warn" and word in checks[name].text


# --- tutorial ---


def test_only_what_is_on_is_taught():
    config = Config()
    profiles.apply(config, "essential")
    taught = {lesson.gesture for lesson in Tutorial(config).lessons}
    assert taught == {"arm", "move", "click", "right", "scroll", "ring", "grab", "rest"}
    assert {lesson.gesture for lesson in Tutorial(Config()).lessons} == {x.gesture for x in LESSONS}


def at_lesson(name):
    tutorial = Tutorial(Config())
    while tutorial.view.gesture != name:
        tutorial.skip()
    return tutorial


def test_wrong_gestures_are_explained_and_do_not_count():
    tutorial = at_lesson("click")
    x, y = DOTS[0]
    tutorial.feed((ButtonDown(0.9, 0.9),), POINT, 1.0)
    assert "fora do ponto" in tutorial.view.note and tutorial.view.done == 0
    tutorial.feed((ButtonDown(x, y, "right"),), POINT, 1.1)
    assert "direito" in tutorial.view.note
    tutorial.feed((ButtonDown(x, y),), POINT, 1.2)
    assert tutorial.view.done == 1 and tutorial.view.note == ""
    assert tutorial.view.dots == (DOTS[1],)

    tutorial = at_lesson("grab")
    tutorial.feed((GrabStart(0.5, 0.5), GrabEnd(0.5, 0.5)), POINT, 1.0)
    assert tutorial.view.done == 0 and "mova" in tutorial.view.note
    tutorial.feed((GrabStart(0.5, 0.5), GrabMove(0.8, 0.5), GrabEnd(0.8, 0.5)), POINT, 2.0)
    assert tutorial.view.cheer and tutorial.view.gesture == "grab"
    tutorial.feed((), POINT, 3.5)
    assert tutorial.view.gesture == "three"
    tutorial.pose("horns")
    assert "outra pose" in tutorial.view.note
    tutorial.pose("three")
    tutorial.feed((), POINT, 3.6)
    assert tutorial.view.cheer


def test_ring_and_scroll_need_the_whole_movement():
    tutorial = at_lesson("ring")
    choosing = EngineState(Mode.CHOOSING, (0.5, 0.5))
    tutorial.feed((RingStart(0.5, 0.5),), choosing, 1.0)
    assert tutorial.view.ring
    tutorial.feed((RingEnd(0.03, 0.0),), POINT, 1.5)
    assert not tutorial.view.ring and tutorial.view.done == 0
    tutorial.feed((RingStart(0.5, 0.5), RingEnd(0.0, -0.03)), POINT, 2.0)
    assert tutorial.view.cheer
    tutorial = at_lesson("scroll")
    tutorial.feed((Scroll(0, 9.0),), POINT, 1.0)
    assert tutorial.view.done == 1 and not tutorial.view.cheer
    tutorial.feed((Scroll(0, -9.0),), POINT, 1.1)
    assert tutorial.view.cheer


def test_being_stuck_changes_the_explanation_and_back_returns():
    tutorial = at_lesson("flick")
    first = tutorial.view.text
    tutorial.feed((), POINT, 1.0)
    tutorial.feed((), POINT, 30.0)
    assert tutorial.view.text != first
    tutorial.back()
    assert tutorial.view.gesture == "scroll"


def test_a_real_hand_gets_through_the_whole_tutorial():
    """Do primeiro ao último gesto, com o motor de verdade e nada chegando ao Windows."""
    from airken.big import BigConfig
    from airken.config import StageConfig
    from airken.desktop.shell import NullShell
    from airken.pipeline import Pipeline
    from airken.stage import Stage

    class Untouched:
        cursor = None

        def execute(self, command):
            raise AssertionError(f"chegou ao Windows: {command}")

        def release_all(self):
            pass

    class NoTargets:
        def everywhere(self):
            return None

        latest = everywhere

        def look_everywhere(self):
            pass

    rig = sim.Sim(fps=30)
    pipe = Pipeline(
        None, None, Untouched(), rig.config, big=BigConfig(),
        stage=Stage(NullShell(), NoTargets(), StageConfig()),
    )  # fmt: skip
    pipe._publish(ready=True)
    tutorial = Tutorial(Config())
    clock = [0.0]
    feed = tutorial.feed
    tutorial.feed = lambda commands, state, t: feed(commands, state, clock[0])
    pipe.set_practice(tutorial)
    assert pipe.snapshot().practice and not pipe.snapshot().enabled

    class Engine:
        config = rig.config

        def _state(self):
            return pipe.snapshot().state

        def process(self, frame):
            clock[0] = frame.t
            return pipe._apply(lambda: pipe._advance(frame))

    rig.engine = Engine()
    now = lambda: tutorial.view  # noqa: E731

    def until(name):
        rig.hold(1.5)
        assert now().gesture == name, now()

    def steer(target):
        for _ in range(60):
            cursor = pipe.snapshot().state.cursor
            dx, dy = target[0] - cursor[0], target[1] - cursor[1]
            if max(abs(dx), abs(dy)) < 0.02:
                return
            step = np.clip(np.array([dx, dy]) * 0.12, -0.02, 0.02)
            rig.go(to=rig.at + step, secs=0.3)
            if np.abs(rig.at).max() > 0.15:
                rig.at = np.zeros(2)

    rig.pose = sim.OPEN
    rig.hold(1.0)
    until("move")
    rig.go(sim.LOOSE, secs=0.3)
    for dot in DOTS:
        steer(dot)
    until("click")
    for dot in DOTS:
        steer(dot)
        rig.go(sim.LOOSE_TAP, secs=0.12)
        rig.hold(0.1)
        rig.go(sim.LOOSE, secs=0.12)
        rig.hold(0.3)
    until("right")
    rig.go(sim.OPEN, secs=0.3)
    rig.go(sim.MIDDLE_PINCH, secs=0.2)
    rig.hold(0.1)
    rig.go(sim.OPEN, secs=0.2)
    until("scroll")
    rig.go(sim.LOOSE_TWO, secs=0.3)
    for y in (-0.09, 0.09, -0.09, 0.0):
        rig.go(to=(rig.at[0], y), secs=0.5)
    rig.go(sim.LOOSE, secs=0.3)
    until("flick")
    rig.go(to=(rig.at[0] + 0.045, rig.at[1]), secs=0.13)
    until("ring")
    rig.go(sim.OPEN, secs=0.3)
    rig.go(sim.MIDDLE_PINCH, secs=0.2)
    rig.hold(0.6)
    rig.go(to=(rig.at[0], rig.at[1] - 0.04), secs=0.3)
    rig.go(sim.OPEN, secs=0.2)
    until("grab")
    rig.go(sim.FIST, secs=0.12)
    rig.hold(0.2)
    rig.go(to=(rig.at[0] + 0.10, rig.at[1]), secs=0.6)
    rig.go(sim.OPEN, secs=0.2)
    for name in ("three", "horns", "pinky"):
        rig.go(sim.LOOSE, secs=0.2)
        until(name)
        rig.go(catalog.BY_ID[name].clip[1].pose, secs=0.2)
        rig.hold(0.8)
    rig.go(sim.LOOSE, secs=0.2)
    until("rest")
    rig.gone(3.0)
    assert now().finished
    pipe.set_enabled(False)
    assert not pipe.snapshot().practice


# --- telas ---


@pytest.fixture
def panel():
    QApplication.instance() or QApplication([])
    widget = ControlPanel(Config())
    widget.show()
    yield widget
    widget.close()


def stream(panel, phase="streaming"):
    panel.set_capture_status(CaptureStatus(phase, "https://x", "", 1280, 720, 60.0))


def test_the_whole_walkthrough(panel):
    practice, train = [], []
    panel.setup.practice_requested.connect(practice.append)
    panel.training_requested.connect(lambda: train.append(1))
    panel.start_setup()
    assert panel.views.currentWidget() is panel.setup and panel.setup_bar.isVisible()
    panel.setup.way_buttons["hand"].click()
    assert panel.setup.step == "profile" and panel.config.setup.eyes
    panel.setup.profile_buttons["desk"].click()
    assert profiles.match(panel.config) == "desk"
    assert panel.setup.step == "connect" and panel.views.currentWidget() is panel.body
    stream(panel)
    assert panel.setup.step == "place" and panel.views.currentWidget() is panel.setup
    panel.setup.place_button.click()
    assert panel.setup.step == "train" and train == [1]
    panel.set_training("pinch", 0.5, "")
    panel.set_training("done", 1.0, "")
    panel.training.cancel_button.click()
    assert panel.setup.step == "practice" and practice == [True]
    panel.setup.leave_button.click()
    assert panel.setup.step == "done" and practice == [True, False]
    assert not panel.config.setup.done
    panel.setup.finish()
    assert panel.config.setup.done and panel.views.currentWidget() is panel.body
    assert not panel.setup_bar.isVisible() and panel.tabs.isVisible()


def test_the_walkthrough_with_the_eyes(panel):
    practice, sight, setup = [], [], panel.setup
    setup.practice_requested.connect(practice.append)
    setup.sight_requested.connect(lambda: sight.append(1))
    panel.config.big.arms = False
    panel.start_setup()
    setup.way_buttons["eyes"].click()
    assert setup.step == "connect" and panel.config.big.arms
    assert panel.config.gestures.move == "hand"  # só muda depois de calibrar
    stream(panel)
    assert setup.step == "sight" and panel.trail.names == ("Jeito", "Celular", "Olhar", "Prática",
                                                           "Pronto")  # fmt: skip
    setup.sight_button.click()
    assert sight == [1]
    setup.sighted(False)
    assert setup.step == "sight" and setup.sight_note.text()
    stream(panel, "waiting")
    assert setup.step == "connect"
    stream(panel)
    setup.sighted(True)
    assert setup.step == "practice" and practice == [True]
    setup.leave_practice()
    assert setup.step == "done" and setup.done_parts[True].isVisible()
    assert not setup.done_parts[False].isVisible()


def test_giving_up_on_the_eyes_goes_to_the_hand(panel):
    stream(panel)
    panel.start_setup()
    panel.setup.way_buttons["eyes"].click()
    panel.setup.hand_button.click()
    assert panel.setup.step == "profile" and not panel.setup.eyes


def test_losing_the_phone_goes_back_and_skipping_always_works(panel):
    stream(panel)
    panel.start_setup()
    panel.setup._choose("full")
    assert panel.setup.step == "place"  # já conectado: pula o QR
    stream(panel, "waiting")
    assert panel.setup.step == "connect"
    panel.setup_skip.click()
    assert panel.setup.step == "" and panel.config.setup.done and panel.tabs.isVisible()


def test_practice_alone_returns_to_the_gestures(panel):
    panel.show_gestures()
    panel.gestures_page.practice_button.click()
    assert panel.setup.step == "" and panel.error_box.isVisibleTo(panel.body)
    stream(panel)
    panel.gestures_page.practice_button.click()
    assert panel.setup.step == "practice" and not panel.setup_bar.isVisible()
    panel._escape()
    assert panel.views.currentWidget() is panel.gestures_page


def test_cards_change_the_config(panel):
    page = panel.gestures_page
    page.cards["ring"].switch.click()
    assert not panel.config.stage.ring
    combo = page.cards["horns"].combos["horns"]
    combo._on_activated(combo.findData("obj:take"))
    assert panel.config.stage.horns == "obj:take"
    assert not page.cards["three"].note.isHidden()  # os dois fazem o mesmo agora
    page.cards["horns"].switch.click()
    assert panel.config.stage.horns == "" and page.cards["three"].note.isHidden()
    assert page.profile_note.text() == "Personalizado por você"
    page.profile_buttons["full"].click()
    assert panel.config.stage.ring and page.cards["ring"].switch.isChecked()


def test_every_card_paints_playing_and_still(panel):
    for card in panel.gestures_page.cards.values():
        for playing in (False, True):
            card.clip.play(playing)
            assert not card.clip.grab().isNull()
        card.clip.play(False)
