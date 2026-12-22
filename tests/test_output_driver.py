import threading
import time

import pytest

from airken.config import AssistConfig
from airken.output import OutputDriver
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    GrabEnd,
    GrabMove,
    GrabStart,
    MoveTo,
    ReleaseAll,
    Resize,
    ResizeEnd,
    ResizeStart,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
    Zoom,
)
from test_output_study import PX, Rig, Screen, box

BUTTON = box(960, 540, 60, 30)


def glide(rig: Rig, start: float, stop: float, y: float = 0.5, frames: int = 12) -> None:
    for i in range(frames + 1):
        rig.do(MoveTo(start + (stop - start) * i / frames, y))
        rig.run(1 / 24)


def of(rig: Rig, kind: type) -> list:
    return [c for c in rig.screen.log if isinstance(c, kind)]


@pytest.fixture
def rig(monkeypatch) -> Rig:
    return Rig(monkeypatch)


def test_moves_between_frames_and_sleeps_when_settled(rig: Rig) -> None:
    glide(rig, 0.2, 0.6)
    assert len(of(rig, MoveTo)) > 40
    rig.run(0.3)
    assert rig.driver.cursor == (0.6, 0.5)
    assert rig.driver._pause(rig.clock.now) is None


def test_button_is_exact_and_immediate_mid_motion(rig: Rig) -> None:
    glide(rig, 0.2, 0.6)
    rig.do(MoveTo(0.65, 0.5), ButtonDown(0.66, 0.51), ButtonUp(0.66, 0.51))
    assert rig.screen.log[-2:] == [ButtonDown(0.66, 0.51), ButtonUp(0.66, 0.51)]
    count = len(rig.screen.log)
    rig.run(0.3)
    assert len(rig.screen.log) == count


def test_grab_is_rate_limited_and_flushed_in_order(rig: Rig) -> None:
    rig.do(GrabStart(0.2, 0.2))
    for i in range(1, 31):
        rig.do(GrabMove(0.2 + i * 0.01, 0.2))
        rig.run(1 / 30)
    assert len(of(rig, GrabMove)) <= 76
    rig.do(GrabMove(0.6, 0.3), GrabEnd(0.6, 0.3))
    assert rig.screen.log[0] == GrabStart(0.2, 0.2)
    assert rig.screen.log[-2:] == [GrabMove(0.6, 0.3), GrabEnd(0.6, 0.3)]
    rig.do(GrabStart(0.6, 0.3), GrabMove(0.61, 0.3), CloseGrabbed())
    assert rig.screen.log[-2:] == [GrabMove(0.61, 0.3), CloseGrabbed()]


def test_resize_is_interpolated_beyond_one(rig: Rig) -> None:
    rig.do(ResizeStart(0.5, 0.5))
    for i in range(1, 13):
        rig.do(Resize(1 + i / 10, 1.0, -i / 100, 0.0))
        rig.run(1 / 24)
    assert 24 < len(of(rig, Resize)) <= 40
    rig.do(Resize(2.4, 1.0, -0.13, 0.0), ResizeEnd())
    assert rig.screen.log[-2:] == [Resize(2.4, 1.0, -0.13, 0.0), ResizeEnd()]


def test_ends_without_a_hold_are_ignored(rig: Rig) -> None:
    rig.do(Resize(2, 2), ResizeEnd(), GrabMove(0.1, 0.1), GrabEnd(0.1, 0.1), CloseGrabbed())
    rig.do(ButtonUp(0.1, 0.1))
    rig.run(0.2)
    assert rig.screen.log == []


@pytest.mark.parametrize(
    "stop", [ScrollStart(), ButtonDown(0.5, 0.5), GrabStart(0.5, 0.5), ReleaseAll(), Zoom(0.1)]
)
def test_inertia_stops_at_once(rig: Rig, stop) -> None:
    rig.do(ScrollStart(), Scroll(0, 1.0), ScrollEnd(0, 30.0))
    rig.run(0.2)
    before = of(rig, Scroll)
    assert sum(c.dy for c in before) > 3
    rig.do(stop)
    rig.run(0.5)
    assert of(rig, Scroll) == before


def test_scroll_and_zoom_keep_totals(rig: Rig) -> None:
    for _ in range(10):
        rig.do(Scroll(0.05, -0.3))
        rig.run(1 / 24)
    rig.run(0.2)
    assert sum(c.dy for c in of(rig, Scroll)) == pytest.approx(-3.0)
    assert sum(c.dx for c in of(rig, Scroll)) == pytest.approx(0.5)
    rig.do(Zoom(1.0))
    rig.run(1 / 60)
    rig.do(Shortcut(Action.TASK_VIEW))
    assert sum(c.amount for c in of(rig, Zoom)) == pytest.approx(1.0)
    assert rig.screen.log[-1] == Shortcut(Action.TASK_VIEW)


# --- mira ---


def approach(rig: Rig, x: float, y: float) -> None:
    glide(rig, x - 0.2, x, y)
    for _ in range(12):
        rig.do(MoveTo(x, y))
        rig.run(1 / 24)


def test_click_near_a_target_lands_inside_and_offset_bleeds_only_when_moving(monkeypatch) -> None:
    rig = Rig(monkeypatch, [BUTTON], magnet=0.6)
    x, y = BUTTON.x0 - 8 / 1920, 0.51
    approach(rig, x, y)
    assert rig.driver.target == BUTTON
    rig.do(ButtonDown(x, y), ButtonUp(x + 1 / 1920, y))
    down, up = rig.screen.log[-2:]
    assert BUTTON.x0 < down.x < BUTTON.x1 and (down.x, down.y) == (up.x, up.y)
    assert rig.driver.cursor == (down.x, down.y)
    for _ in range(24):
        rig.do(MoveTo(x + 1 / 1920, y))
        rig.run(1 / 24)
    assert rig.driver.cursor == pytest.approx((down.x, down.y), abs=1e-9)
    glide(rig, x, x - 0.3, y)
    rig.run(0.3)
    assert rig.driver.cursor == pytest.approx((x - 0.3, y), abs=1e-6)


def test_each_click_reports_what_the_magnet_did(monkeypatch) -> None:
    for targets, dx, magnet, expected in (
        ([BUTTON], -8, 0.6, "snapped"),
        ([BUTTON], 5, 0.6, "inside"),
        ([], -8, 0.6, "none"),
        ([BUTTON], -8, 0.0, "off"),
    ):
        rig, seen = Rig(monkeypatch, targets, magnet=magnet), []
        rig.driver._on_click = seen.append
        x = BUTTON.x0 + dx / 1920
        approach(rig, x, 0.51)
        rig.do(ButtonDown(x, 0.51))
        assert [c["magnet"] for c in seen] == [expected]
        assert (seen[0]["target"] is not None) == (expected in ("snapped", "inside"))


def test_drag_after_snap_keeps_offset(monkeypatch) -> None:
    rig = Rig(monkeypatch, [BUTTON], magnet=1.0)
    x, y = BUTTON.x0 - 8 / 1920, 0.51
    approach(rig, x, y)
    rig.do(ButtonDown(x, y))
    gap = rig.screen.log[-1].x - x
    assert gap > 0
    glide(rig, x, x + 0.2, y)
    rig.do(ButtonUp(x + 0.2, y))
    assert rig.screen.log[-1].x == pytest.approx(x + 0.2 + gap, abs=1e-9)


def test_does_not_snap_when_far_inside_or_onto_text_and_containers(monkeypatch) -> None:
    edit, page = box(960, 540, 60, 30, "edit"), box(960, 540, 900, 500, "listitem")
    for targets, dx, magnet in (
        ([BUTTON], -40, 1.0),
        ([BUTTON], 3, 1.0),
        ([BUTTON], -8, 0.0),
        ([edit], -8, 1.0),
        ([page], -8, 1.0),
    ):
        rig = Rig(monkeypatch, targets, magnet=magnet)
        x = BUTTON.x0 + dx / 1920
        approach(rig, x, 0.51)
        shown = rig.driver.cursor
        rig.do(ButtonDown(x, 0.51))
        down = rig.screen.log[-1]
        assert (down.x, down.y) == pytest.approx(shown, abs=1e-9)
        if dx < 0:
            assert down.x == pytest.approx(x, abs=1e-9)


def test_scrolling_invalidates_targets_and_requests_are_throttled(monkeypatch) -> None:
    rig = Rig(monkeypatch, [BUTTON], magnet=1.0)
    approach(rig, BUTTON.x0 - 8 / 1920, 0.51)
    asked = [t for t, *_ in rig.source.asked]
    assert min(b - a for a, b in zip(asked, asked[1:], strict=False)) > 0.06
    rig.do(Scroll(0, 1.0))
    assert rig.driver.target is None
    x = BUTTON.x0 - 8 / 1920
    rig.do(ButtonDown(x, 0.51))
    assert rig.screen.log[-1] == ButtonDown(x, 0.51)


def test_edges_stay_reachable_with_an_offset(monkeypatch) -> None:
    for sign in (-1, 1):
        rig = Rig(monkeypatch)
        rig.do(MoveTo(0.5, 0.5))
        rig.driver._offset = (0.03 * sign, 0.0)
        for i in range(13):
            rig.do(MoveTo(0.9 + i / 120, 0.5))
            rig.driver._offset = (0.03 * sign, 0.0) if i == 0 else rig.driver._offset
            rig.run(1 / 24)
        assert rig.driver.cursor[0] == pytest.approx(1.0, abs=PX / 4)


def test_engine_restarting_from_the_real_cursor_does_not_jump(rig: Rig) -> None:
    rig.do(MoveTo(0.5, 0.5))
    rig.driver._offset, rig.driver._shown = (0.02, 0.0), (0.52, 0.5)
    rig.do(ReleaseAll())
    rig.do(MoveTo(0.52, 0.5))
    assert rig.driver.cursor == (0.52, 0.5)


# --- thread de verdade ---


class Recorder(Screen):
    def __init__(self) -> None:
        super().__init__()
        self.entered, self.gate = threading.Event(), threading.Event()
        self.hang: type | None = None
        self.error = False
        self.closed = False

    def execute(self, command) -> None:
        if self.hang is type(command):
            self.entered.set()
            self.gate.wait(5)
        if self.error:
            raise RuntimeError("falha de teste")
        super().execute(command)

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def live():
    screen = Recorder()
    driver = OutputDriver(screen, AssistConfig())
    driver.start()
    yield screen, driver
    screen.gate.set()
    driver.close()
    assert screen.closed


def until(condition) -> None:
    limit = time.perf_counter() + 2
    while not condition():
        assert time.perf_counter() < limit
        time.sleep(0.001)


def test_nothing_stale_after_release_all(live) -> None:
    screen, driver = live
    for turn in range(60):
        driver.execute(MoveTo(0.1, 0.1))
        driver.execute(MoveTo(0.9, 0.9))
        driver.execute(ScrollEnd(0, 50))
        driver.execute(ButtonDown(0.5, 0.5) if turn % 2 else Scroll(0, 3))
        time.sleep(0.0005 * (turn % 9))
        driver.release_all()
        size = len(screen.log)
        assert screen.log[-1] == "release"
        time.sleep(0.002)
        assert len(screen.log) == size


def test_hung_desktop_blocks_nobody_and_is_released_later(live) -> None:
    screen, driver = live
    screen.hang = ButtonDown
    driver.execute(ButtonDown(0.5, 0.5))
    assert screen.entered.wait(2)
    begin = time.perf_counter()
    driver.execute(ButtonDown(0.6, 0.6))
    driver.release_all()
    driver.release_all()
    assert time.perf_counter() - begin < 0.5
    screen.gate.set()
    until(lambda: screen.log[-1:] == ["release"])
    assert screen.log == [ButtonDown(0.5, 0.5), "release"]


def test_inner_errors_do_not_kill_the_thread(live, caplog) -> None:
    screen, driver = live
    screen.error = True
    driver.execute(MoveTo(0.1, 0.1))
    driver.execute(MoveTo(0.4, 0.1))
    until(lambda: "falha de teste" in caplog.text)
    screen.error = False
    driver.execute(ButtonDown(0.2, 0.2))
    until(lambda: ButtonDown(0.2, 0.2) in screen.log)


def test_ticks_near_120_hz(live) -> None:
    screen, driver = live
    driver.execute(ScrollEnd(0, 40))
    time.sleep(0.5)
    assert 35 <= len(screen.log) <= 65


def test_exact_jump_lands_at_once_and_the_hand_goes_on_from_there(rig: Rig) -> None:
    glide(rig, 0.2, 0.3)
    rig.do(MoveTo(0.8, 0.4, exact=True))
    rig.run(1 / 120)
    last = of(rig, MoveTo)[-1]
    assert (last.x, last.y) == (0.8, 0.4)
    rig.do(MoveTo(0.81, 0.4))
    rig.run(0.3)
    assert abs(of(rig, MoveTo)[-1].x - 0.81) < 0.01
