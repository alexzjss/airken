from __future__ import annotations

import ctypes
import logging
import sys
import threading
from dataclasses import replace

import pytest

from airken.config import DesktopConfig
from airken.desktop import (
    EmergencyHotkey,
    NullDesktop,
    _structs,
    api,
    create_desktop,
    list_monitors,
    set_dpi_awareness,
)
from airken.desktop.api import Monitor, MouseEvent, Rect, Show, WindowInfo
from airken.desktop.controller import DesktopController, to_absolute, to_pixel
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Direction,
    GrabEnd,
    GrabMove,
    GrabStart,
    MoveTo,
    ReleaseAll,
    Scroll,
)

MAIN = Monitor("A", Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), True)
LEFT = Monitor("B", Rect(-2560, -200, 0, 1240), Rect(-2560, -200, 0, 1200), False)

NORMAL_STYLE = (
    api.WS_CAPTION | api.WS_SYSMENU | api.WS_THICKFRAME | api.WS_MINIMIZEBOX | api.WS_MAXIMIZEBOX
)
OWN_PID, APP_PID, ADMIN_PID = 1, 2, 3


def window(hwnd=10, frame=(400, 200, 1200, 800), **kwargs) -> WindowInfo:
    frame = Rect(*frame)
    rect = Rect(frame.left - 7, frame.top, frame.right + 7, frame.bottom + 7)
    values = dict(
        hwnd=hwnd,
        pid=APP_PID,
        class_name="App",
        rect=rect,
        frame=frame,
        style=NORMAL_STYLE,
        ex_style=0,
        normal=rect,
    )
    return WindowInfo(**(values | kwargs))


def maximized(monitor=MAIN, **kwargs) -> WindowInfo:
    work = monitor.work
    return window(
        frame=work,
        rect=Rect(work.left - 8, work.top - 8, work.right + 8, work.bottom + 8),
        maximized=True,
        normal=Rect(300, 100, 1100, 700),
        **kwargs,
    )


class FakeApi:
    """Um Windows de brinquedo: ``windows`` vai da frente para o fundo."""

    own_pid = OWN_PID

    def __init__(self, *windows: WindowInfo, monitors=(MAIN,)) -> None:
        self.windows = list(windows)
        self.screens = list(monitors)
        self.events: list[MouseEvent] = []
        self.placements: list[tuple] = []
        self.moves: list[tuple[int, int, int]] = []
        self.closed: list[int] = []
        self.activated: list[int] = []
        self.hung: set[int] = set()
        self.input_works = True
        self.deferred: list | None = None  # lista = placements só valem em settle()
        self.hits = 0
        self.hit_override: int | None = None

    def monitors(self):
        return self.screens

    def send_mouse(self, events):
        if self.input_works:
            self.events += events
        return self.input_works

    def windows_near(self, x, y, margin):
        return [i for i in self.windows if i.rect.inflated(margin).contains(x, y)]

    def window(self, hwnd):
        return next((i for i in self.windows if i.hwnd == hwnd), None)

    def update(self, hwnd, **changes):
        self.windows = [replace(i, **changes) if i.hwnd == hwnd else i for i in self.windows]

    def hit_test(self, hwnd, x, y):
        self.hits += 1
        top = next((i for i in self.windows if i.rect.contains(x, y)), None)
        if top is None or top.hwnd != hwnd:
            return None
        if self.hit_override is not None:
            return self.hit_override
        frame = top.frame
        left, right = x < frame.left, x >= frame.right
        up, down = y < frame.top + 4, y >= frame.bottom
        table = {
            (True, False, False, False): 10,
            (False, True, False, False): 11,
            (False, False, True, False): 12,
            (True, False, True, False): 13,
            (False, True, True, False): 14,
            (False, False, False, True): 15,
            (True, False, False, True): 16,
            (False, True, False, True): 17,
        }
        return table.get((left, right, up, down), api.HTCLIENT)

    def is_hung(self, hwnd):
        return hwnd in self.hung

    def is_above_us(self, pid):
        return pid == ADMIN_PID

    def activate(self, hwnd):
        self.activated.append(hwnd)

    def move_window(self, hwnd, x, y):
        info = self.window(hwnd)
        if info is None:
            return False
        self.moves.append((hwnd, x, y))
        dx, dy = x - info.rect.left, y - info.rect.top
        self.update(hwnd, rect=info.rect.moved(dx, dy), frame=info.frame.moved(dx, dy))
        return True

    def set_placement(self, hwnd, show, normal, *, restore_to_maximized=False):
        self.placements.append((show, normal, restore_to_maximized))

        def apply():
            if show is Show.RESTORE:
                frame = Rect(normal.left + 7, normal.top, normal.right - 7, normal.bottom - 7)
                self.update(
                    hwnd,
                    rect=normal,
                    frame=frame,
                    normal=normal,
                    maximized=False,
                    arranged=False,
                )
            else:
                self.update(
                    hwnd,
                    normal=normal,
                    maximized=show is Show.MAXIMIZE,
                    minimized=show is Show.MINIMIZE,
                )

        if self.deferred is None:
            apply()
        else:
            self.deferred.append(apply)
        return True

    def settle(self):
        for apply in self.deferred:
            apply()
        self.deferred.clear()

    def post_close(self, hwnd):
        self.closed.append(hwnd)
        return True


def norm(px: int, py: int, rect: Rect = MAIN.rect) -> tuple[float, float]:
    return (px - rect.left) / (rect.width - 1), (py - rect.top) / (rect.height - 1)


def pointer(event: MouseEvent, virtual: Rect = MAIN.rect) -> tuple[int, int]:
    """O mesmo que o Windows faz com coordenadas absolutas."""
    assert event.flags == api.MOUSE_MOVE | api.MOUSE_ABSOLUTE | api.MOUSE_VIRTUALDESK
    return (
        virtual.left + event.dx * virtual.width // 65536,
        virtual.top + event.dy * virtual.height // 65536,
    )


def make(*windows, monitors=(MAIN,), **config):
    fake = FakeApi(*windows, monitors=monitors)
    return fake, DesktopController(fake, DesktopConfig(**config))


# --- Coordenadas ---


@pytest.mark.parametrize("size", [1, 800, 1366, 1920, 3841, 15360])
@pytest.mark.parametrize("start", [0, -2560])
def test_absolute_round_trips_every_pixel(size, start):
    virtual = Rect(start, start, start + size, start + size)
    for pixel in range(start, start + size):
        dx, dy = to_absolute(virtual, pixel, pixel)
        assert 0 <= dx <= 65535 and dx == dy
        assert start + dx * size // 65536 == pixel


def test_corners_and_out_of_range_stay_on_monitor():
    assert to_pixel(LEFT.rect, 0, 0) == (-2560, -200)
    assert to_pixel(LEFT.rect, 1, 1) == (-1, 1239)
    assert to_pixel(LEFT.rect, -3, 7) == (-2560, 1239)


def test_move_on_secondary_monitor_with_negative_origin():
    fake, desktop = make(monitors=(MAIN, LEFT), monitor=1)
    desktop.execute(MoveTo(0.5, 0.5))
    virtual = Rect(-2560, -200, 1920, 1240)
    assert pointer(fake.events[0], virtual) == to_pixel(LEFT.rect, 0.5, 0.5)


def test_missing_monitor_falls_back_to_primary():
    fake, desktop = make(monitor=5)
    desktop.execute(MoveTo(1, 1))
    assert pointer(fake.events[0]) == (1919, 1079)


def test_config_changes_apply_live_with_fresh_geometry():
    fake = FakeApi(window())
    config = DesktopConfig()
    desktop = DesktopController(fake, config)
    desktop.execute(MoveTo(0, 0))
    fake.screens = [MAIN, LEFT]
    config.monitor = 1
    desktop.execute(MoveTo(0, 0))
    assert pointer(fake.events[1], Rect(-2560, -200, 1920, 1240)) == (-2560, -200)
    fake.screens = [MAIN]
    config.monitor = 0
    config.edge_magnet_px = 0
    desktop.execute(ButtonDown(*norm(1210, 500)))
    assert pointer(fake.events[2]) == (1210, 500)


# --- Botões e roda ---


def test_click_moves_and_presses_in_order():
    fake, desktop = make()
    desktop.execute(ButtonDown(*norm(100, 100)))
    desktop.execute(ButtonUp(*norm(120, 100)))
    move, down, move_up, up = fake.events
    assert pointer(move) == (100, 100) and down.flags == api.MOUSE_LEFTDOWN
    assert pointer(move_up) == (120, 100) and up.flags == api.MOUSE_LEFTUP


def test_wheel_accumulates_fractions_without_losing_any():
    fake, desktop = make()
    for _ in range(1000):
        desktop.execute(Scroll(-0.0013, 0.0031))
    vertical = sum(e.data for e in fake.events if e.flags == api.MOUSE_WHEEL)
    horizontal = sum(e.data for e in fake.events if e.flags == api.MOUSE_HWHEEL)
    assert vertical == pytest.approx(372, abs=1)
    assert horizontal == pytest.approx(-156, abs=1)
    assert all(0 < abs(e.data) < 120 for e in fake.events)


def test_release_all_is_idempotent_and_only_releases_ours():
    fake, desktop = make()
    desktop.release_all()
    assert fake.events == []
    desktop.execute(ButtonDown(0.5, 0.5))
    desktop.execute(ButtonDown(0.5, 0.5, "right"))
    fake.events.clear()
    desktop.release_all()
    desktop.execute(ReleaseAll())
    assert {e.flags for e in fake.events} == {api.MOUSE_LEFTUP, api.MOUSE_RIGHTUP}
    assert len(fake.events) == 2


def test_failed_release_is_retried():
    fake, desktop = make()
    desktop.execute(ButtonDown(0.5, 0.5))
    fake.input_works = False
    desktop.release_all()
    fake.input_works = True
    fake.events.clear()
    desktop.release_all()
    assert [e.flags for e in fake.events] == [api.MOUSE_LEFTUP]


def test_button_up_without_our_down_does_not_release():
    fake, desktop = make()
    desktop.execute(ButtonUp(0.5, 0.5))
    assert all(e.flags != api.MOUSE_LEFTUP for e in fake.events)


def test_close_releases_and_ignores_later_commands():
    fake, desktop = make()
    desktop.execute(ButtonDown(0.5, 0.5))
    desktop.close()
    assert fake.events[-1].flags == api.MOUSE_LEFTUP
    fake.events.clear()
    desktop.execute(ButtonDown(0.5, 0.5))
    assert fake.events == []


def test_errors_never_escape_and_log_once(caplog):
    fake, desktop = make()

    def explode(events):
        raise OSError("boom")

    fake.send_mouse = explode
    for _ in range(5):
        desktop.execute(MoveTo(0.5, 0.5))
    assert len(caplog.records) == 1
    desktop.release_all()


def test_release_all_from_another_thread_during_commands():
    fake, desktop = make(window())
    stop = threading.Event()

    def spam():
        while not stop.is_set():
            desktop.release_all()

    thread = threading.Thread(target=spam)
    thread.start()
    for _ in range(300):
        desktop.execute(ButtonDown(0.4, 0.4))
        desktop.execute(ButtonUp(0.4, 0.4))
    stop.set()
    thread.join()
    downs = sum(e.flags == api.MOUSE_LEFTDOWN for e in fake.events)
    assert downs == 300 == sum(e.flags == api.MOUSE_LEFTUP for e in fake.events)


# --- Ímã de borda ---


@pytest.mark.parametrize(
    ("point", "hit"),
    [
        ((1212, 500), 11),  # 12 px fora da direita
        ((390, 500), 10),
        ((700, 812), 15),
        ((700, 188), 12),  # em cima não há borda invisível: entra na janela
        ((1210, 810), 17),
        ((1198, 500), 11),  # 2 px dentro
    ],
)
def test_magnet_lands_on_resize_area(point, hit):
    fake, desktop = make(window())
    desktop.execute(ButtonDown(*norm(*point)))
    assert fake.hit_test(10, *pointer(fake.events[0])) == hit


def test_magnet_keeps_constant_offset_while_dragging():
    fake, desktop = make(window())
    desktop.execute(ButtonDown(*norm(1212, 500)))
    x, y = pointer(fake.events[0])
    desktop.execute(MoveTo(*norm(1312, 540)))
    desktop.execute(ButtonUp(*norm(1322, 540)))
    assert pointer(fake.events[2]) == (x + 100, y + 40)
    assert pointer(fake.events[3]) == (x + 110, y + 40)
    desktop.execute(MoveTo(*norm(1322, 540)))
    assert pointer(fake.events[5]) == (1322, 540)


@pytest.mark.parametrize(
    ("target", "point"),
    [
        (window(), (1190, 500)),  # barra de rolagem
        (window(), (1185, 212)),  # botão fechar
        (window(), (1225, 500)),  # longe
        (window(style=NORMAL_STYLE & ~api.WS_THICKFRAME), (1210, 500)),
        (window(enabled=False), (1210, 500)),
        (window(pid=OWN_PID), (1210, 500)),
        (maximized(), (1918, 3)),
    ],
)
def test_magnet_leaves_other_clicks_alone(target, point):
    fake, desktop = make(target)
    desktop.execute(ButtonDown(*norm(*point)))
    assert pointer(fake.events[0]) == point


def test_magnet_respects_what_the_window_answers():
    fake, desktop = make(window())
    fake.hit_override = 20  # HTCLOSE
    desktop.execute(ButtonDown(*norm(1198, 201)))
    assert pointer(fake.events[0]) == (1198, 201)
    assert fake.hits == 1


def test_magnet_ignores_edges_behind_another_window():
    front = window(hwnd=11, frame=(1100, 100, 1500, 900))
    fake, desktop = make(front, window())
    desktop.execute(ButtonDown(*norm(1205, 500)))
    assert pointer(fake.events[0]) == (1205, 500)


def test_magnet_reach_scales_with_dpi():
    fake, desktop = make(window(dpi=192))
    desktop.execute(ButtonDown(*norm(1225, 500)))
    assert pointer(fake.events[0]) != (1225, 500)


def test_magnet_never_targets_outside_the_screen():
    fake, desktop = make(window(frame=(960, 0, 1920, 1040)))
    desktop.execute(ButtonDown(*norm(1919, 500)))
    assert pointer(fake.events[0]) == (1919, 500)


# --- Agarrar e mover ---


def grab(desktop, x, y):
    desktop.execute(GrabStart(*norm(x, y)))


def test_grab_moves_preserving_offset_and_skips_repeats():
    fake, desktop = make(window())
    grab(desktop, 700, 400)
    assert fake.activated == [10]
    desktop.execute(GrabMove(*norm(700, 400)))
    assert fake.moves == []
    desktop.execute(GrabMove(*norm(750, 420)))
    desktop.execute(GrabMove(*norm(750, 420)))
    assert fake.moves == [(10, 443, 220)]
    desktop.execute(GrabEnd(*norm(760, 420)))
    assert fake.windows[0].rect.left == 453
    desktop.execute(GrabMove(*norm(100, 100)))
    assert len(fake.moves) == 2


@pytest.mark.parametrize(
    "front",
    [
        window(hwnd=11, class_name="Progman"),
        window(hwnd=11, class_name="Shell_TrayWnd", ex_style=api.WS_EX_TOOLWINDOW),
        window(hwnd=11, enabled=False),
        window(hwnd=11, pid=OWN_PID),
        window(hwnd=11, pid=ADMIN_PID),
        window(hwnd=11, style=0x80000000),  # menu ou lista suspensa
        window(hwnd=11, frame=MAIN.rect, rect=MAIN.rect, style=0x80080000),  # tela cheia
    ],
)
def test_blocking_windows_are_not_grabbed_nor_seen_through(front):
    fake, desktop = make(front, window())
    grab(desktop, 700, 400)
    desktop.execute(GrabMove(*norm(900, 400)))
    assert fake.moves == [] and fake.activated == []


@pytest.mark.parametrize(
    "overlay",
    [
        window(hwnd=11, pid=OWN_PID, ex_style=api.WS_EX_TRANSPARENT),
        window(hwnd=11, ex_style=api.WS_EX_TOOLWINDOW),
        window(hwnd=11, class_name="XamlExplorerHostIslandWindow", ex_style=api.WS_EX_TRANSPARENT),
    ],
)
def test_overlays_are_seen_through(overlay):
    fake, desktop = make(overlay, window())
    grab(desktop, 700, 400)
    assert fake.activated == [10]


def test_hung_window_is_not_grabbed():
    fake, desktop = make(window())
    fake.hung.add(10)
    grab(desktop, 700, 400)
    assert fake.activated == []


@pytest.mark.parametrize("deferred", [False, True])
def test_maximized_restores_only_after_real_movement(deferred):
    fake, desktop = make(maximized())
    if deferred:
        fake.deferred = []
    grab(desktop, 960, 520)  # centro da janela
    desktop.execute(GrabMove(*norm(970, 524)))
    assert fake.placements == []
    desktop.execute(GrabMove(*norm(1000, 520)))
    show, rect, _ = fake.placements[0]
    assert show is Show.RESTORE and rect.size == (800, 600)
    assert (rect.left, rect.top) == (600, 220)  # mesmo ponto proporcional
    # Antes de a restauração valer, o tamanho lido ainda é o de maximizada
    desktop.execute(GrabMove(*norm(1010, 520)))
    if deferred:
        fake.settle()
    desktop.execute(GrabMove(*norm(1020, 520)))
    assert fake.moves == [(10, 610, 220), (10, 620, 220)]


def test_system_snapped_window_recovers_its_size():
    fake, desktop = make(
        window(frame=(0, 0, 960, 1040), arranged=True, normal=Rect(300, 100, 1100, 700))
    )
    grab(desktop, 480, 20)
    desktop.execute(GrabMove(*norm(480, 200)))
    assert fake.windows[0].rect.size == (800, 600)


def test_size_change_mid_grab_keeps_the_grip_proportional():
    fake, desktop = make(window(rect=Rect(400, 200, 1200, 800)))
    grab(desktop, 800, 500)
    fake.update(10, rect=Rect(400, 200, 1600, 1100))  # troca de DPI
    desktop.execute(GrabMove(*norm(1000, 600)))
    assert fake.moves == [(10, 400, 150)]


def test_dropped_title_bar_stays_reachable():
    fake, desktop = make(window())
    grab(desktop, 700, 700)
    desktop.execute(GrabEnd(*norm(700, 100)))
    assert fake.windows[0].rect.top == 0


def test_release_all_drops_grab_in_place():
    fake, desktop = make(window())
    grab(desktop, 700, 400)
    desktop.execute(GrabMove(*norm(800, 400)))
    before = fake.windows[0]
    desktop.release_all()
    desktop.execute(GrabMove(*norm(100, 100)))
    desktop.execute(GrabEnd(*norm(100, 100), Direction.DOWN))
    desktop.execute(CloseGrabbed())
    assert fake.windows[0] == before
    assert fake.placements == [] and fake.closed == []


@pytest.mark.parametrize("command", [GrabMove(0.9, 0.9), GrabEnd(0.9, 0.9), CloseGrabbed()])
def test_window_vanishing_mid_grab_is_harmless(command, caplog):
    fake, desktop = make(window())
    grab(desktop, 700, 400)
    fake.windows.clear()
    desktop.execute(command)
    assert fake.moves == [] and fake.closed == [] and caplog.records == []


def test_recycled_hwnd_is_never_closed():
    fake, desktop = make(window())
    grab(desktop, 700, 400)
    fake.update(10, pid=99)
    desktop.execute(CloseGrabbed())
    assert fake.closed == []


def test_close_posts_once_and_ends_grab():
    fake, desktop = make(window())
    grab(desktop, 700, 400)
    desktop.execute(CloseGrabbed())
    desktop.execute(CloseGrabbed())
    assert fake.closed == [10]


def test_elevated_window_is_logged_once(caplog):
    fake, desktop = make(window(pid=ADMIN_PID))
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            desktop.execute(ButtonDown(*norm(700, 400)))
            desktop.execute(ButtonUp(*norm(700, 400)))
            grab(desktop, 700, 400)
    assert len(caplog.records) == 1
    assert "administrador" in caplog.text


# --- Lançar ---


def throw(desktop, start, end, direction):
    grab(desktop, *start)
    desktop.execute(GrabMove(*norm(*end)))
    desktop.execute(GrabEnd(*norm(*end), direction))


def test_throw_up_and_down_keep_the_starting_place():
    start = window().rect
    fake, desktop = make(window())
    throw(desktop, (700, 400), (700, 100), Direction.UP)
    assert fake.placements == [(Show.MAXIMIZE, start, False)]
    fake, desktop = make(window())
    throw(desktop, (700, 400), (700, 900), Direction.DOWN)
    assert fake.placements == [(Show.MINIMIZE, start, False)]


def test_minimizing_a_maximized_window_returns_maximized():
    fake, desktop = make(maximized())
    throw(desktop, (700, 400), (700, 900), Direction.DOWN)
    assert fake.placements[-1] == (Show.MINIMIZE, Rect(300, 100, 1100, 700), True)


def test_throw_sideways_fills_half_and_grab_undoes_it():
    fake, desktop = make(window())
    throw(desktop, (700, 400), (900, 400), Direction.RIGHT)
    assert fake.windows[0].frame == Rect(960, 0, 1920, 1040)
    assert fake.windows[0].rect == Rect(953, 0, 1927, 1047)
    throw(desktop, (1400, 400), (1000, 400), Direction.LEFT)
    assert fake.windows[0].frame == Rect(0, 0, 960, 1040)
    # O encaixe é nosso, não do Windows; ainda assim o tamanho original volta
    grab(desktop, 400, 400)
    desktop.execute(GrabMove(*norm(600, 400)))
    assert fake.windows[0].rect.size == window().rect.size


def test_minimized_snapped_window_comes_back_snapped():
    fake, desktop = make(window())
    throw(desktop, (700, 400), (900, 400), Direction.LEFT)
    before = fake.windows[0]
    throw(desktop, (400, 400), (400, 900), Direction.DOWN)
    assert fake.placements[-1] == (Show.MINIMIZE, before.rect, False)
    fake.windows = [before]
    grab(desktop, 400, 400)
    desktop.execute(GrabMove(*norm(600, 400)))
    assert fake.windows[0].rect.size == window().rect.size


def test_snap_while_restore_is_pending_uses_standard_borders():
    fake, desktop = make(maximized())
    fake.deferred = []
    throw(desktop, (700, 400), (300, 400), Direction.LEFT)
    assert fake.placements[-1][1] == Rect(-7, 0, 967, 1047)


@pytest.mark.parametrize(
    ("direction", "style"),
    [
        (Direction.UP, api.WS_MAXIMIZEBOX),
        (Direction.DOWN, api.WS_MINIMIZEBOX),
        (Direction.LEFT, api.WS_THICKFRAME),
    ],
)
def test_unsupported_throw_is_a_plain_drop(direction, style):
    fake, desktop = make(window(style=NORMAL_STYLE & ~style))
    throw(desktop, (700, 400), (750, 420), direction)
    assert fake.placements == []
    assert fake.moves == [(10, 443, 220)]


def test_window_from_another_monitor_maximizes_on_the_controlled_one():
    far = window(frame=(-500, 100, 100, 700))
    fake, desktop = make(far, monitors=(MAIN, LEFT))
    throw(desktop, (50, 400), (800, 100), Direction.UP)
    _, normal, _ = fake.placements[0]
    assert normal.size == far.rect.size
    assert MAIN.work.covers(normal)


# --- Fora do Windows ---


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_void_p) != 8, reason="tamanhos de 64 bits")
def test_struct_sizes_match_win64():
    sizes = {
        _structs.INPUT: 40,
        _structs.MOUSEINPUT: 32,
        _structs.KEYBDINPUT: 24,
        _structs.WINDOWPLACEMENT: 44,
        _structs.MONITORINFOEXW: 104,
        _structs.MSG: 48,
        _structs.TOKEN_MANDATORY_LABEL: 16,
    }
    assert {struct: ctypes.sizeof(struct) for struct in sizes} == sizes
    assert _structs.INPUT.mi.offset == 8


@pytest.mark.skipif(sys.platform == "win32", reason="comportamento fora do Windows")
def test_everything_is_inert_off_windows():
    desktop = create_desktop(DesktopConfig())
    assert isinstance(desktop, NullDesktop)
    desktop.execute(GrabStart(0.5, 0.5))
    desktop.release_all()
    desktop.close()
    assert set_dpi_awareness() is False
    assert list_monitors() == []
    hotkey = EmergencyHotkey(lambda: None)
    assert hotkey.start() is False and hotkey.registered is False and hotkey.error
    hotkey.stop()
    with pytest.raises(ImportError):
        import airken.desktop.win32  # noqa: F401
