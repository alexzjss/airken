"""O rosto como mouse, com uma pessoa simulada que vê o cursor e o corrige."""

import math
import os
from collections import deque

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from airken import face as fm
from airken.config import BigConfig, Config, FaceConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.lessons import BIG, SMALL, FaceTutorial, wanted
from airken.pipeline import Pipeline
from airken.stage import Stage
from airken.types import (
    Action,
    BodyFrame,
    ButtonDown,
    ButtonUp,
    EngineState,
    Face,
    GrabEnd,
    GrabStart,
    HandFrame,
    Mode,
    MoveTo,
    Scroll,
    Shortcut,
    Target,
)
from gesture_hands import FIST, OPEN, PINCH, View, joints, render

SCREEN, IMAGE = 16 / 9, 9 / 16


class Desk:
    cursor = None

    def execute(self, command): ...

    def release_all(self): ...


class Camera:
    owner = now = None

    def latest(self):
        return self.now


class Rig:
    """Uma pessoa a um metro do celular: o rosto treme como no vídeo que serviu de medida."""

    def __init__(self, items=(), noise=0.2, **face):
        self.t, self.i, self.turn = 100.0, 0, np.zeros(2)
        self.noise, self.rng = noise, np.random.default_rng(3)
        self.camera, self.ran, self.idle = Camera(), [], math.inf
        self.stage = Stage(NullShell(), config=StageConfig())
        self.items = items
        self.config = Config(face=FaceConfig(**face), gestures=GestureConfig(move="face"))
        self.pipe = Pipeline(
            None, None, Desk(), self.config.gestures, big=BigConfig(head=False), stage=self.stage,
            body=self.camera, on_pose=self.ran.append, facing=self.config.face,
            idle_seconds=lambda: self.idle,
        )  # fmt: skip
        self.stage._everywhere = lambda: self.items
        self.seen = deque([(0.5, 0.5)] * 6, maxlen=6)  # a pessoa reage com 0,2 s de atraso
        self.out = []

    @property
    def xy(self):
        return self.pipe._nose.xy

    def step(self, turn=(0.0, 0.0), mouth=0.0, pose=None, y=0.5, face=True):
        self.t, self.i = self.t + 1 / 30, self.i + 1
        self.turn = self.turn + np.array(turn) / 30
        yaw, down = self.turn + self.rng.normal(0, self.noise, 2)
        who = Face(yaw, -down, 0.0, 0.5, 0.5, 0.14, mouth=mouth) if face else None
        self.camera.now = BodyFrame(self.t, IMAGE, who)
        view = View(side="right", aspect=IMAGE, scale=1.0)
        hands = () if pose is None else (render(joints(pose), (0.7, y), view),)
        output = self.pipe._advance(HandFrame(self.i, self.t, IMAGE, hands))
        self.out += output.commands
        self.seen.append(self.xy or (0.5, 0.5))
        return output

    def wait(self, secs, **how):
        for _ in range(round(secs * 30)):
            output = self.step(**how)
        return output

    def aim(self, x, y, near=0.01, most=8.0, **how):
        """Vira o rosto até o cursor, como ela o vê, chegar ali."""
        began, speed, inside = self.t, np.zeros(2), 0
        while inside < 8 and self.t - began < most:
            off = (np.array((x, y)) - self.seen[0]) * (SCREEN, 1.0)
            wish = off / fm.GAIN * 1.6
            wish *= min(1.0, 70 / max(np.linalg.norm(wish), 1e-6))
            speed += 0.35 * (wish - speed)
            self.step(speed, **how)
            inside = inside + 1 if math.dist(self.xy or (9, 9), (x, y)) < near else 0
        return self.t - began if inside >= 8 else math.inf

    def ready(self):
        self.wait(1.3)
        assert self.xy is not None
        self.out.clear()
        return self

    def take(self):
        found, self.out = [c for c in self.out if not isinstance(c, MoveTo)], []
        return found


def names(commands):
    return [type(c).__name__ + getattr(c, "button", "") for c in commands]


# --- apontar ---


def test_one_second_of_looking_is_the_whole_setup():
    rig = Rig()
    began = rig.t
    while rig.xy is None:
        rig.step()
    assert rig.t - began < 1.3 and rig.xy == (0.5, 0.5)


def test_a_face_that_never_stops_still_starts():
    pointer, t = fm.FacePointer(), 0.0
    while pointer.xy is None and t < 10:
        t += 1 / 30
        pointer.update(t, Face(6 * math.sin(5 * t), 0, 0, 0.5, 0.5, 0.14))
    assert t < 4


def test_every_corner_and_small_buttons_are_reached():
    rig = Rig().ready()
    rng = np.random.default_rng(5)
    times = [rig.aim(*rng.uniform(0.03, 0.97, 2), near=0.018) for _ in range(20)]
    assert max(times) < 8 and np.median(times) < 3
    spots = []
    for _ in range(30):
        rig.step()
        spots.append(rig.xy)
    assert (np.std(spots, axis=0) < 0.006).all()  # parado, fica parado


def test_looking_away_freezes_and_holding_recentres():
    rig = Rig().ready()
    rig.aim(0.8, 0.5)
    rig.wait(0.5, turn=(80, 0))
    spot = rig.xy
    assert rig.wait(1.0).state.mode is Mode.IDLE and rig.xy == spot
    rig.take()
    rig.wait(0.3, mouth=0.7)
    rig.wait(0.3)
    assert rig.take() == [] and rig.pipe._nose.away  # um clique fora da tela não existe
    rig.wait(1.2, mouth=0.7)
    rig.wait(0.3)
    assert rig.take() == [] and not rig.pipe._nose.away
    assert rig.xy == pytest.approx((0.5, 0.5), abs=0.05)


# --- o botão ---


def test_the_mouth_clicks_where_it_was_aimed():
    rig = Rig().ready()
    rig.aim(0.3, 0.4)
    aimed = rig.xy
    rig.step(turn=(0, 20), mouth=0.2)  # o queixo puxa o rosto para baixo
    rig.wait(0.2, turn=(0, 8), mouth=0.6)
    rig.wait(0.3)
    down, up = rig.take()
    assert (down.button, type(up)) == ("left", ButtonUp)
    assert (down.x, down.y) == pytest.approx(aimed, abs=0.015)


def test_a_second_click_lands_on_the_same_point():
    rig = Rig().ready()
    for _ in range(2):
        rig.wait(0.15, mouth=0.6)
        rig.wait(0.15)
    first, _, second, _ = rig.take()
    assert (first.x, first.y) == (second.x, second.y)


@pytest.mark.parametrize("pose", [PINCH, FIST])
def test_any_way_of_closing_the_hand_clicks(pose):
    rig = Rig().ready()
    rig.wait(0.4, pose=OPEN)
    rig.wait(0.25, pose=pose)
    rig.wait(0.4, pose=OPEN)
    assert names(rig.take()) == ["ButtonDownleft", "ButtonUpleft"]


def test_a_deep_pinch_of_two_frames_clicks_and_one_frame_does_not():
    for frames, clicks in ((1, 0), (2, 1)):
        rig = Rig().ready()
        rig.wait(0.4, pose=OPEN)
        rig.wait(frames / 30, pose=PINCH)
        rig.wait(0.4, pose=OPEN)
        assert len(rig.take()) == 2 * clicks


def test_a_hand_that_arrives_closed_or_leaves_closed_does_nothing():
    rig = Rig().ready()
    rig.wait(0.6, pose=FIST)
    rig.wait(0.4)
    rig.wait(0.4, pose=OPEN)
    rig.wait(0.15, pose=FIST)
    rig.wait(0.6)
    assert rig.take() == []


def test_holding_still_is_the_right_button():
    rig = Rig().ready()
    rig.wait(0.5, mouth=0.6)
    assert 0 < rig.pipe._face_state.pinch < 1  # o anel está fechando
    rig.wait(0.7, mouth=0.6)
    rig.wait(0.4)
    assert names(rig.take()) == ["ButtonDownright", "ButtonUpright"]


@pytest.mark.parametrize(("pose", "start", "end"), [(FIST, GrabStart, GrabEnd),
                                                    (PINCH, ButtonDown, ButtonUp)])  # fmt: skip
def test_turning_the_head_while_closed_drags(pose, start, end):
    rig = Rig().ready()
    rig.wait(0.4, pose=OPEN)
    rig.wait(0.2, pose=pose)
    rig.wait(0.5, turn=(24, 0), pose=pose)
    assert rig.pipe._button.dragging
    rig.wait(0.4, pose=OPEN)
    found = rig.take()
    kept = [c for c in found if isinstance(c, (start, end))]
    assert [type(c) for c in kept] == [start, end] and kept[1].x - kept[0].x > 0.1
    assert not [c for c in found if getattr(c, "button", "") == "right"]


def test_nothing_stays_pressed_when_the_video_or_the_face_goes(monkeypatch):
    rig = Rig().ready()
    rig.wait(0.2, mouth=0.6)
    rig.wait(0.5, turn=(24, 0), mouth=0.6)
    rig.step(face=False)
    assert names(rig.take()) == ["ButtonDownleft", "ButtonUpleft"]
    rig.wait(1.0)
    rig.wait(0.2, mouth=0.6)
    rig.wait(0.5, turn=(-24, 0), mouth=0.6)
    monkeypatch.setattr("airken.pipeline.time.perf_counter", lambda: rig.t + 1)
    assert names(rig.pipe._tick().commands) == ["ButtonUpleft"]


def test_the_real_mouse_has_the_turn():
    rig = Rig().ready()
    rig.wait(1.5)
    rig.idle = 0.0
    rig.pipe._sent_t = -math.inf
    rig.out.clear()
    assert rig.wait(0.5, turn=(20, 0), mouth=0.6).state.mode is Mode.IDLE and rig.out == []


def test_speech_and_a_half_open_mouth_do_not_click():
    mouth = fm.Mouth()
    talk = [0.05, 0.2, 0.28, 0.1, 0.3, 0.4, 0.1, 0.0] * 20
    assert not any(mouth.update(i / 30, v) for i, v in enumerate(talk))


def test_resting_on_a_button_clicks_once_and_text_never_does():
    button = Target(0.45, 0.45, 0.55, 0.55, "button")
    rig = Rig((button,), noise=0.05, dwell=True).ready()
    rig.wait(2.5)
    assert len([c for c in rig.take() if isinstance(c, ButtonDown)]) <= 1
    rig = Rig((button,), noise=0.0, dwell=True)
    rig.wait(4.0)
    assert names(rig.take()) == ["ButtonDownleft", "ButtonUpleft"]
    rig = Rig((Target(0.4, 0.4, 0.6, 0.6, "text"),), noise=0.0, dwell=True)
    rig.wait(4.0)
    assert rig.take() == []


# --- a prática ---

STATE = EngineState()


def practise(rig):
    tutorial = FaceTutorial(rig.config, SCREEN)
    rig.pipe._practice, feed = tutorial, rig.pipe._advance

    def advance(frame):
        output = feed(frame)
        tutorial.feed(output.commands, output.state, rig.t)
        return output

    rig.pipe._advance = advance
    return tutorial


def middle(item):
    return (item.x0 + item.x1) / 2, (item.y0 + item.y1) / 2


def test_a_person_gets_through_the_whole_practice():
    rig = Rig()
    tutorial = practise(rig)

    def cheer(name):
        assert tutorial.view.step.id == name and tutorial.view.cheer, tutorial.view
        rig.wait(1.3)

    rig.wait(1.2)
    cheer("center")
    for item in BIG:
        rig.aim(*middle(item), near=0.05)
        rig.wait(0.5)
    cheer("move")
    rig.aim(0.5, 0.2)
    rig.wait(0.2, mouth=0.8)
    rig.wait(0.6)
    assert tutorial.view.done == 0 and "fora" in tutorial.view.note
    for index in (1, 0):
        rig.aim(*middle(BIG[index]), near=0.04)
        rig.wait(0.2, mouth=0.8)
        rig.wait(0.2)
    cheer("mouth")
    assert rig.config.face.mouth_need == pytest.approx(0.44, abs=0.02)  # aprendeu
    for index in (2, 1):
        rig.aim(*middle(BIG[index]), near=0.04, pose=OPEN)
        rig.wait(0.2, pose=PINCH)
        rig.wait(0.2, pose=OPEN)
    cheer("hand")
    for index in (2, 0):
        rig.aim(*middle(SMALL[index]), near=0.012)
        rig.wait(0.2, mouth=0.8)
        rig.wait(0.2)
    cheer("small")
    rig.wait(0.4, pose=OPEN)
    rig.wait(0.2, pose=FIST)
    rig.wait(0.5, turn=(24, 0), pose=FIST)
    rig.wait(0.3, pose=OPEN)
    cheer("drag")
    rig.aim(*middle(BIG[2]), near=0.04)
    rig.wait(1.2, mouth=0.8)
    cheer("right")
    assert rig.ran == []


def test_scroll_and_arms_count_without_touching_windows():
    tutorial = FaceTutorial(Config(), SCREEN)
    while tutorial.view.step.id != "scroll":
        tutorial.skip()
    for i in range(10):
        tutorial.feed([Scroll(0.0, -0.5)], STATE, 5.0 + i / 30)
    assert tutorial.view.cheer
    tutorial.feed([], STATE, 8.0)
    tutorial.feed([Shortcut(Action.PREV_WINDOW)], STATE, 9.0)
    tutorial.feed([], STATE, 11.0)
    tutorial._sees, tutorial._ready = "", True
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


def test_leaving_the_mouth_lesson_restores_the_threshold():
    config = Config()
    usual = config.face.mouth_need
    tutorial = FaceTutorial(config, SCREEN)
    while tutorial.view.step.id != "mouth":
        tutorial.skip()
    assert config.face.mouth_need < usual
    tutorial.close()
    assert config.face.mouth_need == usual


def test_what_is_off_is_not_taught():
    config = Config()
    config.face.mouth = config.big.arms = False
    assert [s.id for s in wanted(config)] == ["center", "move", "hand", "small", "drag", "right",
                                              "scroll"]  # fmt: skip


def test_every_lesson_paints():
    from PySide6.QtWidgets import QApplication

    from airken.ui.lessons import LessonsWindow

    QApplication.instance() or QApplication([])
    tutorial = FaceTutorial(Config(), SCREEN)
    window = LessonsWindow(tutorial)
    window.resize(960, 540)
    while not tutorial.view.finished:
        tutorial.feed([], EngineState(Mode.POINTING, (0.4, 0.6), pinch=0.4), 1.0)
        window.tick()
        assert not window.grab().isNull()
        tutorial.skip()
    window.close()
