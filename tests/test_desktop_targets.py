from __future__ import annotations

import threading
import time

import pytest

from airken.config import DesktopConfig
from airken.desktop import targets as t
from airken.desktop.api import Monitor, Rect
from airken.desktop.controller import to_pixel
from airken.desktop.targets import AppTimeout, Finder, Found, UiaTargetSource, Window

SCREEN = Rect(0, 0, 1920, 1080)
APP = Window(1, "App", Rect(0, 0, 1600, 1000), 96)
WEB = Window(2, "MozillaWindowClass", Rect(0, 0, 1600, 1000), 96)


def box(x, y, width=80, height=30, kind="button") -> Found:
    return Found(Rect(x, y, x + width, y + height), kind)


def pick(*found, at=(500, 500), reach=300, screen=SCREEN):
    return t.select(found, screen, *at, reach)


# --- Filtro ---


def test_filters_by_size_area_reach_and_screen():
    good = box(500, 500)
    assert pick(
        good,
        box(500, 540, width=5),
        box(100, 100, 1000, 800, "listitem"),
        box(900, 500),
        box(-200, 500),
        Found(Rect(0, 0, 0, 0), "button"),
    ) == [good]


def test_partly_visible_element_is_clipped():
    assert pick(box(-40, 500), at=(10, 500)) == [box(0, 500, 40)]
    assert pick(box(-76, 500), at=(10, 500)) == []


def test_nested_prefers_the_inner_unless_it_is_a_small_part():
    tab, close = box(400, 480, 240, 40, "tab"), box(610, 490, 20, 20)
    assert set(pick(tab, close)) == {tab, close}
    item, link = box(400, 480, 240, 40, "listitem"), box(402, 482, 230, 36, "link")
    assert pick(item, link) == [link]
    group = box(300, 400, 400, 200, "group")
    assert set(pick(group, tab, close)) == {tab, close}
    assert pick(group) == [group]
    assert len(pick(tab, tab._replace(kind="listitem"))) == 1


def test_nearest_come_first():
    near, far = box(520, 500), box(700, 500)
    assert pick(far, near) == [near, far]


def test_normalise_inverts_to_pixel():
    screen = Rect(-2560, -200, 0, 1240)
    rect = Rect(-2000, 10, -1900, 50)
    target = t.normalise(Found(rect, "link"), screen)
    assert to_pixel(screen, target.x0, target.y0) == (-2000, 10)
    assert to_pixel(screen, target.x1, target.y1) == (-1901, 49)
    assert target.kind == "link"


def test_lattice_is_fixed_on_screen_bounded_and_centred():
    a, b = t.lattice(500, 500, 130, 1), t.lattice(507, 497, 130, 1)
    assert len(set(a) & set(b)) > 0.8 * len(a)
    for reach in (50, 130, 400, 900):
        assert 1 <= len(t.lattice(500, 500, reach, 1)) <= t.MAX_PROBES * 1.4
    gaps = [(x - 500) ** 2 + (y - 500) ** 2 for x, y in a]
    assert gaps == sorted(gaps) and gaps[-1] <= 130**2


# --- Estratégia ---


class FakeReader:
    """Um desktop de brinquedo cujo relógio só anda quando algo é lido."""

    def __init__(self, info=APP, elements=()):
        self.info = info
        self.elements = list(elements)
        self.now = 0.0
        self.scan_cost = self.probe_cost = 0.001
        self.stuck = False
        self.scans = self.probes = 0
        self.cover = Rect(0, 0, 0, 0)  # outra janela por cima
        self.closed = threading.Event()

    def clock(self):
        return self.now

    def hwnd_at(self, x, y):
        if self.cover.contains(x, y):
            return 0
        return self.info.hwnd if self.info.rect.contains(x, y) else 0

    def window(self, hwnd):
        return self.info

    def _spend(self, cost):
        self.now += 0.2 if self.stuck else cost
        if self.stuck:
            raise AppTimeout

    def scan(self, hwnd):
        self.scans += 1
        self._spend(self.scan_cost)
        return list(self.elements)

    def probe(self, x, y):
        self.probes += 1
        self._spend(self.probe_cost)
        hits = [e for e in self.elements if e.rect.contains(x, y)]
        return min(hits, key=lambda e: e.rect.width * e.rect.height, default=None)

    def close(self):
        self.closed.set()


def finder(reader):
    return Finder(reader, reader.clock)


def test_native_window_is_scanned_once_per_ttl():
    reader = FakeReader(elements=[box(500, 500), box(1400, 900)])
    find = finder(reader)
    for x in (500, 510, 520):
        assert find.find(SCREEN, x, 500, 130) == [box(500, 500)]
    assert reader.scans == 1 and reader.probes == 0
    assert find.find(SCREEN, 1400, 900, 130) == [box(1400, 900)] and reader.scans == 1
    reader.now += t.SCAN_TTL
    find.find(SCREEN, 500, 500, 130)
    assert reader.scans == 2


def test_scan_skips_what_another_window_covers():
    reader = FakeReader(elements=[box(500, 500), box(500, 560)])
    reader.cover = Rect(480, 550, 700, 700)
    assert finder(reader).find(SCREEN, 500, 500, 130) == [box(500, 500)]


def test_moved_window_is_read_again():
    reader = FakeReader(elements=[box(500, 500)])
    find = finder(reader)
    find.find(SCREEN, 500, 500, 130)
    reader.info = APP._replace(rect=Rect(10, 0, 1610, 1000))
    reader.elements = [box(510, 500)]
    assert find.find(SCREEN, 500, 500, 130) == [box(510, 500)]


def test_slow_scan_moves_the_window_to_probes():
    reader = FakeReader(elements=[box(500, 500)])
    reader.scan_cost = 0.5
    find = finder(reader)
    for _ in range(4):
        find.find(SCREEN, 500, 500, 130)
        reader.now += 1
    assert reader.scans == 1 and reader.probes > 0


def test_browser_is_never_scanned_and_reads_are_reused():
    reader = FakeReader(WEB, [box(480, 480), box(480, 520, kind="link")])
    find = finder(reader)
    assert len(find.find(SCREEN, 500, 500, 130)) == 2
    first = reader.probes
    find.find(SCREEN, 504, 500, 130)
    assert reader.scans == 0
    assert reader.probes - first < first / 2


def test_probes_stop_at_the_budget_and_continue_later():
    reader = FakeReader(WEB, [box(480, 480), box(400, 400, 30, 30)])
    reader.probe_cost = 0.015
    find = finder(reader)
    before = reader.now
    assert find.find(SCREEN, 500, 500, 160) == [box(480, 480)]
    assert reader.now - before <= t.BUDGET + 0.02
    for _ in range(60):
        found = find.find(SCREEN, 500, 500, 160)
    assert len(found) == 2


def test_scrolled_page_forgets_old_positions():
    reader = FakeReader(WEB, [box(480, 480), box(480, 520, kind="link")])
    find = finder(reader)
    find.find(SCREEN, 500, 500, 130)
    reader.elements = [box(480, 440), box(480, 540, kind="link")]
    assert set(find.find(SCREEN, 500, 500, 130)) == set(reader.elements)


def test_unresponsive_app_is_left_alone_longer_each_time():
    reader = FakeReader(WEB)
    reader.stuck = True
    find = finder(reader)
    calls = 0
    for _ in range(600):  # um minuto a 10 Hz
        assert find.find(SCREEN, 500, 500, 130) == []
        reader.now += 0.1
        calls += 1
    assert 4 <= reader.probes <= 9
    reader.stuck = False
    reader.elements = [box(480, 480)]
    reader.now += t.BACKOFF_MAX
    assert find.find(SCREEN, 500, 500, 130) == [box(480, 480)]


def test_result_is_capped():
    grid = [box(300 + 20 * i, 300 + 20 * j, 15, 15) for i in range(20) for j in range(20)]
    assert len(finder(FakeReader(elements=grid)).find(SCREEN, 500, 500, 400)) == t.MAX_TARGETS


# --- Thread ---


def until(condition, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.005)
    return condition()


def monitors():
    return [Monitor("A", SCREEN, SCREEN, True)]


def test_source_publishes_and_closes():
    reader = FakeReader(elements=[box(500, 500)])
    source = UiaTargetSource(DesktopConfig(), lambda: reader, monitors)
    assert source.wait_ready(2) and source.latest().targets == ()
    source.look_at(500 / 1919, 500 / 1079, 0.1)
    assert until(lambda: source.latest().targets)
    assert to_pixel(SCREEN, source.latest().targets[0].x0, source.latest().targets[0].y0) == (
        500,
        500,
    )
    source.close()
    assert reader.closed.is_set() and not source._thread.is_alive()
    source.look_at(0, 0, 1)
    source.close()


def test_caller_is_never_blocked_and_the_last_request_wins():
    reader = FakeReader(elements=[box(500, 500), box(1000, 900)])
    gate, entered = threading.Event(), threading.Event()
    scan = reader.scan

    def slow(hwnd):
        entered.set()
        gate.wait(5)
        return scan(hwnd)

    reader.scan = slow
    source = UiaTargetSource(DesktopConfig(), lambda: reader, monitors)
    source.look_at(0.1, 0.1, 0.1)
    assert entered.wait(2)
    start = time.perf_counter()
    for _ in range(1000):
        source.look_at(0.26, 0.46, 0.1)
        source.latest()
    source.look_at(1000 / 1919, 900 / 1079, 0.05)
    assert time.perf_counter() - start < 0.5
    gate.set()
    assert until(lambda: [x.kind for x in source.latest().targets] == ["button"])
    assert source.latest().targets[0].y0 == pytest.approx(900 / 1079)
    source.close()


def test_close_is_bounded_when_a_read_hangs():
    reader = FakeReader()
    gate = threading.Event()
    reader.scan = lambda hwnd: gate.wait(10) and []
    source = UiaTargetSource(DesktopConfig(), lambda: reader, monitors)
    source.look_at(0.5, 0.5, 0.1)
    start = time.perf_counter()
    source.close()
    assert time.perf_counter() - start < 2
    gate.set()


def test_failure_to_start_is_reported():
    def broken():
        raise OSError("sem UIA")

    source = UiaTargetSource(DesktopConfig(), broken, monitors)
    assert source.wait_ready(2) is False
    source.look_at(0, 0, 1)
    source.close()


def test_read_errors_clear_the_targets_and_log_once(caplog):
    reader = FakeReader(elements=[box(500, 500)])
    source = UiaTargetSource(DesktopConfig(), lambda: reader, monitors)
    source.look_at(0.26, 0.46, 0.1)
    assert until(lambda: source.latest().targets)

    def broken(x, y):
        raise ValueError

    reader.hwnd_at = broken
    source.look_at(0.26, 0.46, 0.1)
    assert until(lambda: not source.latest().targets)
    before = source.latest().t
    source.look_at(0.26, 0.46, 0.1)
    assert until(lambda: source.latest().t > before)
    source.close()
    assert len(caplog.records) == 1
