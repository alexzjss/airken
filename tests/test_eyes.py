"""O olhar como cursor, com uma pessoa sintética diante de uma tela de 29 cm de altura."""

import math
import time

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from airken.config import BigConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.eyes import Course, Sight, Watch, measure
from airken.pipeline import Pipeline
from airken.stage import Stage, hop
from airken.types import BodyFrame, Face, HandFrame, Mode, MoveTo, Target
from airken.ui.eyes import EyesWindow, placement
from airken.vision.body import cut, eyes_box

SCREEN, IMAGE = 16 / 9, 9 / 16


def look(x, y, noise=None, turn=(0.0, 0.0)):
    """O rosto de quem olha para (x, y): a cabeça faz parte do caminho e o olho, o resto."""
    gaze = np.degrees(np.arctan2([(x - 0.5) * 29 * SCREEN, (y - 0.5) * 29], 65.0))
    head = 0.4 * gaze + turn
    eye = 0.4 * np.sin(np.radians(gaze - head + (2.0, -1.5)))
    if noise is not None:
        eye = eye + noise.normal(0, 0.003, 2)
    one = (float(eye[0]), float(eye[1]), 0.3)
    return Face(float(head[0]), float(-head[1]), 0.0, 0.5, 0.5, 0.19, eyes=one * 2)


def calibrated(path=None, seed=1):
    sight, noise, t = Sight(path), np.random.default_rng(seed), 0.0
    course = Course(sight, SCREEN)
    course.update(t, None)
    course.start(t)
    while course.view.phase != "done":
        t += 1 / 24
        round_ = course.view.phase == "turn"
        turn = (12 * math.sin(2 * t), 7 * math.cos(1.4 * t)) if round_ else (0.0, 0.0)
        course.update(t, measure(look(*course.view.dot, noise, turn), IMAGE))
    assert t < 70
    return sight, course.view


def test_calibration_learns_where_the_person_looks():
    sight, view = calibrated()
    assert view.verdict == "good" and sight.ready
    for x, y in ((0.2, 0.3), (0.8, 0.6), (0.5, 0.9)):
        for turn in ((0, 0), (5, 3)):
            seen = sight.see(measure(look(x, y, turn=turn), IMAGE))
            assert math.dist(seen, (x * SCREEN, y)) < 0.08


def test_no_eyes_no_calibration():
    sight, t = Sight(), 0.0
    course = Course(sight, SCREEN)
    course.start(t)
    while course.view.phase != "done" and t < 120:
        t += 0.05
        course.update(t, None)
    assert course.view.verdict == "none" and not sight.ready
    assert measure(Face(0, 0, 0, 0.5, 0.5, 0.2), IMAGE) is None
    assert measure(Face(0, 0, 0, 0.5, 0.5, 0.2, blink=0.9, eyes=(0.0,) * 6), IMAGE) is None


def test_it_is_kept_and_a_refused_one_is_forgotten(tmp_path):
    path = tmp_path / "eyes.json"
    sight, _ = calibrated(path)
    sight.save()
    row = measure(look(0.7, 0.2), IMAGE)
    before = sight.see(row)
    assert Sight(path).see(row) == pytest.approx(before, abs=0.01)
    sight.fit([row + i for i in range(8)], [(i / 8, 0.5) for i in range(8)], SCREEN)
    sight.restore()
    assert sight.see(row) == pytest.approx(before, abs=0.01)
    path.write_text("{quebrado")
    assert not Sight(path).ready


def test_a_click_corrects_a_phone_that_moved():
    sight, _ = calibrated()
    row = measure(look(0.5, 0.5), IMAGE)
    spot = sight.see(row) + (0.1, 0.0)
    for _ in range(8):
        sight.learn(row, spot)
    assert math.dist(sight.see(row), spot) < 0.02
    sight.learn(row, spot + 1.0)  # clicou sem olhar: não ensina nada
    assert math.dist(sight.see(row), spot) < 0.02


def test_a_fixation_ignores_one_bad_reading_and_follows_a_jump():
    watch, row = Watch(), np.zeros(10)
    for i in range(10):
        watch.update(i / 24, np.array((0.5, 0.5)), row, 0.05)
    watch.update(10 / 24, np.array((1.4, 0.1)), row, 0.05)
    assert watch.place == pytest.approx((0.5, 0.5))
    for i in range(11, 14):
        watch.update(i / 24, np.array((1.2, 0.2)), row, 0.05)
    assert watch.place == pytest.approx((1.2, 0.2))


def test_three_dots_find_how_much_the_phone_moved():
    sight, _ = calibrated()
    moved = (6.0, 2.0)  # graus: outro lugar para o celular
    spot = (0.7, 0.4)

    def miss():
        return math.dist(sight.see(measure(look(*spot, turn=moved), IMAGE)), (0.7 * SCREEN, 0.4))

    sight.bias = np.array((0.2, -0.1))
    before, t = miss(), 0.0
    course = Course(sight, SCREEN, quick=True)
    course.start(t)
    while course.view.phase != "done":
        t += 1 / 24
        course.update(t, measure(look(*course.view.dot, turn=moved), IMAGE))
    assert t < 7 and course.view.verdict == "good"
    assert miss() < 0.05 < before
    kept = sight.bias.copy()
    rows = [measure(look(x, 0.5), IMAGE) for x in (0.1, 0.5, 0.9)]
    assert not sight.touch_up(rows, [(0.9, 0.5), (0.5, 0.1), (0.1, 0.9)], SCREEN)
    np.testing.assert_array_equal(sight.bias, kept)  # sem acordo entre os pontos nada muda


def test_the_guide_says_what_to_fix():
    def wrong(**changes):
        face = dict(yaw=0, pitch=0, roll=0, x=0.5, y=0.5, size=0.3) | changes
        return [how for _, ok, how in placement(Face(**face)) if not ok]

    assert wrong() == []
    assert "Aproxime" in wrong(size=0.1)[0]
    assert "direita" in wrong(yaw=25)[0] and "esquerda" in wrong(yaw=-25)[0]
    assert len(wrong(x=0.1)) == 1 and not placement(None)[0][1]


def test_the_cursor_holds_an_item_near_the_gaze():
    items = (Target(0.2, 0.2, 0.24, 0.23), Target(0.3, 0.2, 0.34, 0.23), Target(0, 0.5, 1, 1))
    assert hop.held(items, (0.21, 0.26), (0.9, 0.1), SCREEN, 0.08) == pytest.approx((0.22, 0.215))
    assert hop.held(items, (0.26, 0.215), (0.22, 0.215), SCREEN, 0.08) is None  # não pisca
    assert hop.held(items, (0.7, 0.8), (0.22, 0.215), SCREEN, 0.08) == (0.7, 0.8)
    assert hop.held((), (0.7, 0.3), (0.2, 0.2), SCREEN, 0.08) == (0.7, 0.3)


def test_the_crop_stays_centred_and_repeats_the_edge():
    box = eyes_box((100.0, 60.0, 90.0), (0, 0, 640, 480))
    assert box == (0, -40, 200, 200)
    assert eyes_box((104.0, 62.0, 92.0), box)[2:] == (200, 200)  # respirar não muda o tamanho
    image = np.arange(300 * 400, dtype=np.uint32).astype(np.uint8).reshape(300, 400)
    image = np.dstack([image] * 3)
    part = cut(image, box)
    assert part.shape == (200, 200, 3)
    np.testing.assert_array_equal(part[40:], image[:160, :200])
    np.testing.assert_array_equal(part[0], part[40])


class Desk:
    cursor = None

    def execute(self, command): ...

    def release_all(self): ...


def test_the_gaze_moves_the_cursor_without_a_hand():
    stage, source = Stage(NullShell(), config=StageConfig()), Desk()
    pipe = Pipeline(
        None, None, Desk(), GestureConfig(move="eyes"), big=BigConfig(head=False), stage=stage,
        body=source,
    )  # fmt: skip
    pipe.sight, _ = calibrated()
    moves = []
    for i in range(12):
        t = 5 + i / 24
        source.latest = lambda t=t: BodyFrame(t, IMAGE, look(0.8, 0.4))
        output = pipe._advance(HandFrame(i, t, IMAGE))
        moves += output.commands
    assert output.state.mode is Mode.POINTING
    assert output.state.cursor == pytest.approx((0.8, 0.4), abs=0.06)
    assert moves and all(isinstance(c, MoveTo) and c.exact for c in moves)


def test_the_window_calibrates_and_asks_before_using():
    app = QApplication.instance() or QApplication([])
    sight = Sight()
    window = EyesWindow(sight, lambda: BodyFrame(time.perf_counter(), IMAGE, look(0.5, 0.5)))
    window.resize(960, 540)
    answers = []
    window.closed.connect(answers.append)
    window.tick()
    window.grab()
    window.show()
    window._start()
    window.tick()
    assert window.course.view.phase == "follow" and not window.usable
    window.grab()
    window.close()
    app.processEvents()
    assert answers == [False]
