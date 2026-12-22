"""Exercita o Win32 de verdade, só sobre uma janela criada aqui, em outro processo.

O processo separado é necessário: o controlador ignora as janelas do próprio airken.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import threading
import time

import pytest

if sys.platform != "win32":
    pytest.skip("exige Windows", allow_module_level=True)

from airken.config import DesktopConfig
from airken.desktop import EmergencyHotkey, cursor_position, list_monitors, set_dpi_awareness
from airken.desktop import api as w
from airken.desktop import win32 as win
from airken.desktop._structs import POINT
from airken.desktop.api import Show
from airken.desktop.controller import DesktopController, half_of
from airken.desktop.targets import create_target_source
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Direction,
    GrabEnd,
    GrabMove,
    GrabStart,
    MoveTo,
    Resize,
    ResizeEnd,
    ResizeStart,
    Zoom,
)

pytestmark = pytest.mark.windows

GetCursorPos = win.GetCursorPos
VK_F24 = 0x87  # tecla que ninguém usa


# Controles nativos: classe, estilo, posição na área do cliente. O último está desabilitado.
CONTROLS = (
    ("BUTTON", 0, (20, 20, 100, 30)),
    ("BUTTON", 0, (20, 60, 100, 30)),
    ("BUTTON", 3, (20, 100, 100, 24)),  # BS_AUTOCHECKBOX
    ("EDIT", 0x00800000, (20, 140, 160, 26)),
    ("STATIC", 0, (200, 20, 100, 30)),
    ("BUTTON", 0x08000000, (200, 60, 100, 30)),
)


def run_window(style: int, controls: bool = False) -> None:
    """Corpo do processo filho: uma janela comum, sempre no topo para nada a cobrir."""
    set_dpi_awareness()
    WNDPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t, win.HANDLE, win.UINT, ctypes.c_size_t, ctypes.c_ssize_t
    )

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", win.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", win.HANDLE),
            ("hIcon", win.HANDLE),
            ("hCursor", win.HANDLE),
            ("hbrBackground", win.HANDLE),
            ("lpszMenuName", ctypes.c_wchar_p),
            ("lpszClassName", ctypes.c_wchar_p),
        ]

    default = win._bind(
        win.user32,
        "DefWindowProcW",
        ctypes.c_ssize_t,
        win.HANDLE,
        win.UINT,
        ctypes.c_size_t,
        ctypes.c_ssize_t,
    )
    register = win._bind(win.user32, "RegisterClassW", ctypes.c_uint16, ctypes.POINTER(WNDCLASSW))
    create = win._bind(
        win.user32,
        "CreateWindowExW",
        win.HANDLE,
        win.DWORD,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        win.DWORD,
        *[ctypes.c_int] * 4,
        *[win.HANDLE] * 4,
    )
    dispatch = win._bind(win.user32, "DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(win.MSG))

    def procedure(hwnd, message, wparam, lparam):
        if message == 0x0010:  # WM_CLOSE
            print("WM_CLOSE", flush=True)
        elif message == 0x0002:  # WM_DESTROY
            win.quit_thread(win.current_thread_id())
        elif message in (0x020A, 0x020E):  # WM_MOUSEWHEEL, WM_MOUSEHWHEEL
            delta = ctypes.c_int16(wparam >> 16).value
            print("V" if message == 0x020A else "H", delta, flush=True)
            return 0
        return default(hwnd, message, wparam, lparam)

    callback = WNDPROC(procedure)
    window_class = WNDCLASSW(lpfnWndProc=callback, hbrBackground=6, lpszClassName="AirkenTest")
    assert register(ctypes.byref(window_class))
    work = win.CtypesApi().monitors()[0].work
    visible, topmost = 0x10000000, 0x00000008
    place = (work.left + 150, work.top + 120, 420, 320)
    hwnd = create(topmost, "AirkenTest", "airken", style | visible, *place, None, None, None, None)
    for name, extra, place in CONTROLS if controls else ():
        create(0, name, "segredo", 0x50000000 | extra, *place, hwnd, None, None, None)
    print(hwnd, flush=True)
    message = win.MSG()
    while win.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        dispatch(ctypes.byref(message))


if __name__ == "__main__":
    run_window(int(sys.argv[1]), "controls" in sys.argv)
    sys.exit()


OVERLAPPED = w.WS_CAPTION | w.WS_SYSMENU | w.WS_THICKFRAME | w.WS_MINIMIZEBOX | w.WS_MAXIMIZEBOX


def until(condition, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not (value := condition()):
        if time.monotonic() > deadline:
            return value
        time.sleep(0.02)
    return value


class Target:
    def __init__(self, style: int = OVERLAPPED, *extra: str) -> None:
        self.process = subprocess.Popen(
            [sys.executable, __file__, str(style), *extra], stdout=subprocess.PIPE, text=True
        )
        self.hwnd = int(self.process.stdout.readline())
        self.api = win.CtypesApi()
        self.desktop = DesktopController(self.api, DesktopConfig())
        self.screen = self.api.monitors()[0]
        assert until(lambda: self.info().frame.width > 0)
        self.wait_still()

    def info(self):
        return self.api.window(self.hwnd)

    def wait_still(self):
        """Espera as animações: a posição visível demora a acompanhar a real."""
        last = None
        for _ in range(100):
            current = self.info()
            if current == last:
                return current
            last = current
            time.sleep(0.1)
        raise AssertionError("a janela não parou de mudar")

    def norm(self, x, y):
        rect = self.screen.rect
        return (x - rect.left) / (rect.width - 1), (y - rect.top) / (rect.height - 1)

    def center(self):
        frame = self.info().frame
        return (frame.left + frame.right) // 2, (frame.top + frame.bottom) // 2

    def grab(self):
        x, y = self.center()
        self.desktop.execute(GrabStart(*self.norm(x, y)))
        assert self.desktop._grab is not None
        return x, y

    def throw(self, direction):
        x, y = self.grab()
        self.desktop.execute(GrabMove(*self.norm(x + 40, y + 30)))
        self.desktop.execute(GrabEnd(*self.norm(x + 40, y + 30), direction))

    def readline(self):
        watchdog = threading.Timer(5, self.process.kill)  # sem resposta, vira linha vazia
        watchdog.start()
        try:
            return self.process.stdout.readline()
        finally:
            watchdog.cancel()

    def end(self):
        self.desktop.close()
        self.process.kill()
        self.process.wait()
        self.process.stdout.close()


@pytest.fixture(scope="module", autouse=True)
def dpi():
    set_dpi_awareness()


@pytest.fixture
def target():
    target = Target()
    yield target
    target.end()


@pytest.fixture
def pointer(target):
    """Pula onde a sessão não aceita entrada simulada (bloqueada ou sem desktop)."""
    before, after = POINT(), POINT()
    if not GetCursorPos(ctypes.byref(before)):
        pytest.skip("sessão sem cursor")
    x = before.x + 50 if before.x + 50 < target.screen.rect.right else before.x - 50
    target.desktop.execute(MoveTo(*target.norm(x, target.center()[1])))
    time.sleep(0.1)
    GetCursorPos(ctypes.byref(after))
    if (before.x, before.y) == (after.x, after.y):
        pytest.skip("a sessão não aceita SendInput")
    return target


def cursor():
    point = POINT()
    assert GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def test_dpi_awareness_is_per_monitor_and_repeatable():
    assert set_dpi_awareness() is True
    assert set_dpi_awareness() is True


def test_monitors_cover_the_virtual_screen():
    monitors = list_monitors()
    assert monitors[0].primary and monitors[0].rect[:2] == (0, 0)
    assert monitors[0].name.startswith("\\\\.\\DISPLAY")
    left, top, width, height = (win.GetSystemMetrics(i) for i in (76, 77, 78, 79))
    assert min(m.rect.left for m in monitors) == left
    assert min(m.rect.top for m in monitors) == top
    assert max(m.rect.right for m in monitors) == left + width
    assert max(m.rect.bottom for m in monitors) == top + height
    assert all(m.rect.covers(m.work) for m in monitors)


def test_window_info(target):
    info = target.info()
    assert info.class_name == "AirkenTest"
    assert info.style & OVERLAPPED == OVERLAPPED
    assert info.rect.covers(info.frame)
    assert info.normal == info.rect
    assert info.enabled and not info.maximized and not info.minimized
    assert not target.api.is_hung(target.hwnd)
    assert not target.api.is_above_us(info.pid)
    assert target.api.window(0xDEAD0) is None


def test_hit_test_finds_borders(target):
    info = target.info()
    _, y = target.center()
    assert target.api.hit_test(target.hwnd, *target.center()) == w.HTCLIENT
    assert target.api.hit_test(target.hwnd, info.rect.right - 1, y) == 11
    assert target.api.hit_test(target.hwnd, info.rect.right + 5, y) is None


def test_cursor_lands_on_the_exact_pixel(pointer):
    rect = pointer.screen.rect
    points = [(rect.left, rect.top), (rect.right - 1, rect.bottom - 1), (333, 217), (334, 218)]
    for x, y in points:
        pointer.desktop.execute(MoveTo(*pointer.norm(x, y)))
        until(lambda x=x, y=y: cursor() == (x, y), 1)
        assert cursor() == (x, y)


def test_magnet_resizes_natively(pointer):
    before = pointer.info()
    x, (_, y) = before.frame.right + 10, pointer.center()
    pointer.desktop.execute(ButtonDown(*pointer.norm(x, y)))
    time.sleep(0.2)
    for step in range(10, 61, 10):
        pointer.desktop.execute(MoveTo(*pointer.norm(x + step, y)))
        time.sleep(0.03)
    pointer.desktop.execute(ButtonUp(*pointer.norm(x + 60, y)))
    until(lambda: pointer.info().rect.width >= before.rect.width + 59, 2)
    after = pointer.info().rect
    assert after.left == before.rect.left
    assert after.width == pytest.approx(before.rect.width + 60, abs=1)


def test_wheel_reaches_the_window_in_fractions(pointer):
    pointer.desktop.execute(MoveTo(*pointer.norm(*pointer.center())))
    time.sleep(0.1)
    pointer.api.activate(pointer.hwnd)
    pointer.api.send_input([w.MouseEvent(w.MOUSE_WHEEL, data=-30)])
    assert pointer.readline().split() == ["V", "-30"]
    pointer.api.send_input([w.MouseEvent(w.MOUSE_HWHEEL, data=45)])
    assert pointer.readline().split() == ["H", "45"]


def test_grab_moves_the_window(target):
    before = target.info().rect
    x, y = target.grab()
    target.desktop.execute(GrabMove(*target.norm(x + 60, y + 40)))
    assert until(lambda: target.info().rect == before.moved(60, 40))
    target.desktop.execute(GrabEnd(*target.norm(x + 70, y + 40)))
    assert until(lambda: target.info().rect == before.moved(70, 40))


def test_throw_up_maximizes_and_grab_restores(target):
    before = target.info().rect
    target.throw(Direction.UP)
    assert until(lambda: target.info().maximized)
    info = target.wait_still()
    assert info.normal == before

    x, y = target.grab()
    target.desktop.execute(GrabMove(*target.norm(x + 100, y)))
    assert until(lambda: not target.info().maximized)
    target.desktop.execute(GrabMove(*target.norm(x + 110, y)))
    assert until(lambda: target.info().rect.size == before.size)
    assert until(lambda: abs(target.center()[0] - (x + 110)) <= 12)


def test_throw_down_minimizes_and_keeps_the_place(target):
    before = target.info().rect
    target.throw(Direction.DOWN)
    assert until(lambda: target.info().minimized)
    assert target.info().normal == before
    target.api.set_placement(target.hwnd, Show.RESTORE, before)
    assert until(lambda: target.info().rect == before)


@pytest.mark.parametrize("side", [Direction.LEFT, Direction.RIGHT])
def test_throw_sideways_fills_half_of_the_work_area(target, side):
    before = target.info().rect
    target.throw(side)
    half = half_of(target.screen.work, side)
    until(lambda: target.info().frame == half)
    assert target.wait_still().frame == half
    x, y = target.grab()
    target.desktop.execute(GrabMove(*target.norm(x, y + 60)))
    assert until(lambda: target.info().rect.size == before.size)


def test_fixed_size_window_is_not_snapped():
    target = Target(OVERLAPPED & ~w.WS_THICKFRAME & ~w.WS_MAXIMIZEBOX)
    try:
        size = target.info().rect.size
        target.throw(Direction.LEFT)
        target.throw(Direction.UP)
        info = target.wait_still()
        assert info.rect.size == size and not info.maximized
    finally:
        target.end()


def test_close_asks_the_window(target):
    target.grab()
    target.desktop.execute(CloseGrabbed())
    assert target.process.wait(timeout=5) == 0
    assert target.process.stdout.readline().strip() == "WM_CLOSE"
    target.desktop.execute(GrabMove(0.5, 0.5))


def test_hotkey_fires_reports_conflict_and_restarts():
    fired = threading.Event()
    first = EmergencyHotkey(fired.set, key=VK_F24)
    assert first.start() and first.registered
    second = EmergencyHotkey(lambda: None, key=VK_F24)
    assert second.start() is False
    assert not second.registered and "em uso" in second.error

    press = win._bind(
        win.user32, "keybd_event", None, ctypes.c_uint8, ctypes.c_uint8, win.DWORD, win.c_size_t
    )
    press(VK_F24, 0, 0, 0)
    press(VK_F24, 0, 2, 0)
    received = fired.wait(3)

    first.stop()
    assert not first.registered
    assert second.start() is True
    second.stop()
    if not received:
        pytest.skip("a sessão não aceita teclado simulado")


def test_cursor_position_matches_the_pointer(pointer):
    pointer.desktop.execute(MoveTo(*pointer.norm(333, 217)))
    until(lambda: cursor() == (333, 217), 1)
    assert cursor_position(DesktopConfig()) == pytest.approx(pointer.norm(333, 217))


def test_resize_about_the_centre(target):
    before = target.info().frame
    target.desktop.execute(ResizeStart(*target.norm(*target.center())))
    target.desktop.execute(Resize(1.5, 1.25))
    target.desktop.execute(ResizeEnd())
    until(lambda: target.info().frame.width == round(before.width * 1.5), 2)
    after = target.wait_still().frame
    assert after.size == pytest.approx((before.width * 1.5, before.height * 1.25), abs=2)
    assert (after.left + after.right) / 2 == pytest.approx((before.left + before.right) / 2, abs=2)


def test_min_size_comes_from_the_window(target):
    width, height = target.api.min_size(target.hwnd)
    assert 0 < width < 400 and 0 < height < 300


def test_zoom_sends_wheel_and_leaves_ctrl_up(pointer):
    pointer.desktop.execute(MoveTo(*pointer.norm(*pointer.center())))
    time.sleep(0.1)
    pointer.api.activate(pointer.hwnd)
    pointer.desktop.execute(Zoom(0.5))
    assert pointer.readline().split() == ["V", "60"]
    state = win._bind(win.user32, "GetAsyncKeyState", ctypes.c_int16, ctypes.c_int)
    assert state(w.VK_CONTROL) & 0x8000 == 0


# --- Alvos ---


@pytest.fixture(scope="module")
def source():
    source = create_target_source(DesktopConfig())
    assert source is not None, "a UIA não iniciou"
    yield source
    source.close()
    assert not source._thread.is_alive()


@pytest.fixture
def form(source):
    form = Target(OVERLAPPED, "controls")
    yield form
    form.end()


def expected(form, index):
    x, y, width, height = CONTROLS[index][2]
    corner = POINT(x, y)
    win._bind(win.user32, "ClientToScreen", win.BOOL, win.HANDLE, ctypes.POINTER(POINT))(
        form.hwnd, ctypes.byref(corner)
    )
    x0, y0 = form.norm(corner.x, corner.y)
    x1, y1 = form.norm(corner.x + width - 1, corner.y + height - 1)
    return x0, y0, x1, y1


def look(form, source, ready, radius=0.5):
    corner = form.info().rect
    point = form.norm(corner.left + 120, corner.top + 120)  # no meio dos controles

    def attempt():
        source.look_at(*point, radius)
        time.sleep(0.05)
        # A sessão pode ter outras janelas por perto, com botões próprios
        x0, y0 = form.norm(*form.info().frame[:2])
        x1, y1 = form.norm(*form.info().frame[2:])
        targets = tuple(
            t
            for t in source.latest().targets
            if t.x0 >= x0 and t.y0 >= y0 and t.x1 <= x1 and t.y1 <= y1
        )
        return targets if ready(targets) else None

    found = until(attempt, 10)
    assert found, f"{source.strategy} {source.read_ms:.0f} ms {source.latest()}"
    return found


def check_controls(form, targets):
    boxes = {(t.x0, t.y0, t.x1, t.y1): t.kind for t in targets}
    for index, kind in ((0, "button"), (1, "button"), (2, "checkbox"), (3, "edit")):
        match = [k for box, k in boxes.items() if box == pytest.approx(expected(form, index))]
        assert match == [kind], (index, boxes)
    for index in (4, 5):  # texto parado e botão desabilitado
        assert all(box != pytest.approx(expected(form, index)) for box in boxes)


def test_scan_finds_real_controls_and_caption_buttons(form, source):
    targets = look(form, source, lambda found: len(found) >= 7)
    check_controls(form, targets)
    top = form.norm(0, form.info().frame.top + 45)[1]
    caption = [t for t in targets if t.kind == "button" and t.y0 < top and t.y1 < top]
    assert len(caption) == 3, caption
    assert source.strategy == "scan"
    print(f"scan: {source.read_ms:.1f} ms")


def test_probe_finds_real_controls(form, source, monkeypatch):
    # Mesmo caminho dos navegadores, sobre uma janela cujo conteúdo conhecemos
    monkeypatch.setattr("airken.desktop.targets.BROWSER_CLASSES", ("AirkenTest",))
    monkeypatch.setattr("airken.desktop.targets.PROBE_COLUMN", 20)
    targets = look(form, source, lambda found: len(found) >= 4, radius=130 / 1080)
    check_controls(form, targets)
    assert source.strategy == "probe"
    print(f"probe: {source.read_ms:.1f} ms")


def test_probe_sees_through_our_overlay(form, source, monkeypatch):
    monkeypatch.setattr("airken.desktop.targets.BROWSER_CLASSES", ("AirkenTest",))
    create = win._bind(
        win.user32,
        "CreateWindowExW",
        win.HANDLE,
        win.DWORD,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        win.DWORD,
        *[ctypes.c_int] * 4,
        *[win.HANDLE] * 4,
    )
    # LAYERED | TRANSPARENT | TOPMOST | NOACTIVATE, como a sobreposição do Qt
    overlay = create(
        0x080800A8,
        "STATIC",
        "",
        0x90000000,
        *form.screen.rect[:2],
        *form.screen.rect.size,
        *[None] * 4,
    )
    assert overlay
    alpha = win._bind(
        win.user32,
        "SetLayeredWindowAttributes",
        win.BOOL,
        win.HANDLE,
        win.DWORD,
        ctypes.c_uint8,
        win.DWORD,
    )
    alpha(overlay, 0, 128, 2)
    try:
        look(form, source, lambda found: any(t.kind == "button" for t in found), 0.2)
    finally:
        win._bind(win.user32, "DestroyWindow", win.BOOL, win.HANDLE)(overlay)


# --- menus ---


def in_own_thread(call):
    """Como o ``DesktopShell``: numa thread só dele, que o Qt não preparou de outro modo."""
    from concurrent.futures import ThreadPoolExecutor

    from airken.desktop._shell import WindowsSystem

    def run():
        system = WindowsSystem()
        try:
            return call(system)
        finally:
            system.close()

    with ThreadPoolExecutor(1) as worker:
        return worker.submit(run).result(timeout=60)


def test_shell_lists_acts_on_and_types_into_real_windows(target):
    def act(system):
        assert system.monitors() and isinstance(system.pinned(), list)
        listed = until(lambda: [w for w in system.windows() if w.info.hwnd == target.hwnd])
        assert listed and listed[0].path.lower().endswith(".exe")
        screen = target.screen.work
        place = w.Rect(screen.left + 40, screen.top + 40, screen.left + 440, screen.top + 340)
        assert system.place(target.hwnd, Show.RESTORE, place)
        assert until(lambda: target.info().rect == place)
        system.keys([w.KeyEvent(VK_F24, True), w.KeyEvent(VK_F24, False)])
        assert isinstance(system.set_volume(50), bool)  # a máquina de testes pode não ter som
        volume = system.volume()
        assert volume is None or volume == pytest.approx(0.5, abs=0.02)
        area = target.screen.rect  # sem monitor de verdade não há brilho, mas nada pode falhar
        assert system.brightness(area) is None or 0 <= system.brightness(area) <= 1
        assert isinstance(system.set_brightness(area, 0.5), bool)
        system.close_window(target.hwnd)
        assert until(lambda: not win.IsWindow(target.hwnd))

    in_own_thread(act)


def test_quiet_hours_go_on_and_back():
    def act(system):
        before = system.quiet()
        if before is None:
            pytest.skip("este Windows não tem o Não perturbe")
        try:
            assert system.set_quiet(not before) and system.quiet() is not before
        finally:
            system.set_quiet(before)

    in_own_thread(act)


def test_room_answers_without_media_or_battery():
    from airken.desktop.room import create_room

    room = create_room()
    battery = room.battery()
    assert battery is None or 0 <= battery[0] <= 100
    assert room.locked() in (True, False)  # o runner pode não ter uma tela
    room.start()
    try:
        assert room.track is None
        assert until(lambda: room.ready)
        room.pause()
        room.resume()
        answered = []
        room._jobs.put(lambda player: answered.append(player.pause()))
        assert until(lambda: answered)  # nada caiu no caminho
    finally:
        room.close()


def test_windows_voice_is_found_or_reported():
    from airken.voice.speaker import Speaker

    speaker = Speaker()
    speaker.enabled = True
    speaker.say("")
    assert speaker.available is None  # nada a dizer: nem carrega
    speaker.say("Teste")
    assert until(lambda: speaker.available is not None)
    speaker.hush()
    speaker.close()


def test_installed_apps_are_listed():
    apps = in_own_thread(lambda system: system.installed())
    assert apps and all(app.name and app.launch.startswith("shell:AppsFolder") for app in apps)


def test_shortcut_target_is_read(tmp_path, monkeypatch):
    from airken.desktop import _shell

    folder = tmp_path / _shell.PINNED
    folder.mkdir(parents=True)
    script = (
        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{folder / 'Bloco.lnk'}');"
        "$s.TargetPath=$env:WINDIR+'\\notepad.exe';$s.Save()"
    )
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", script], check=True, timeout=60)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    found = in_own_thread(lambda system: system.pinned())
    assert [app.name for app in found] == ["Bloco"]
    assert found[0].path.lower().endswith("notepad.exe")


def test_window_picture_shows_even_a_covered_window(target):
    from airken.desktop import _screen

    assert until(lambda: _screen.capture_window(target.hwnd, 200) is not None)
    pixels = _screen.capture_window(target.hwnd, 200)
    assert pixels is not None and pixels.shape[2] == 4 and pixels.shape[1] <= 200


def test_screen_capture_has_the_size_asked():
    from airken.desktop._screen import capture

    screen = list_monitors()[0].rect
    image = capture(w.Rect(screen.left, screen.top, screen.left + 200, screen.top + 100))
    assert image is None or image.shape == (100, 200, 4)


def test_everywhere_sees_the_form(form, source):
    source.look_everywhere()

    def seen():
        source.look_everywhere()
        time.sleep(0.05)
        x0, y0, x1, y1 = expected(form, 0)
        for item in source.everywhere().targets:
            if x0 - 0.01 <= (item.x0 + item.x1) / 2 <= x1 + 0.01:
                if y0 - 0.01 <= (item.y0 + item.y1) / 2 <= y1 + 0.01:
                    return item
        return None

    assert until(seen, 15), f"{source.diagnosis()}"


def test_the_keyboard_is_heard_only_while_recording():
    from airken.desktop.keys import KeyWatcher
    from airken.desktop.shell import chord

    seen = []
    watcher = KeyWatcher(seen.append, injected=True)
    assert watcher.start() and watcher.active
    api = win.CtypesApi()
    api.send_input(chord("shift+k"))
    api.send_input(chord("f13") or [w.KeyEvent(0x7C, True), w.KeyEvent(0x7C, False)])
    heard = until(lambda: seen)
    watcher.stop()
    assert not watcher.active
    if not heard:
        pytest.skip("esta sessão não entrega teclas simuladas ao gancho")
    assert (seen[0].name, seen[0].held) == ("k", {"shift"})
    assert seen[0].text.lower() == "k" and not seen[0].dead
    count = len(seen)
    api.send_input(chord("k"))
    time.sleep(0.2)
    assert len(seen) == count


def test_files_go_to_the_real_recycle_bin(tmp_path):
    from airken.sorting import recycle

    paths = [tmp_path / name for name in ("um.txt", "dois ação.txt")]
    for path in paths:
        path.write_text("airken")
    assert recycle([str(path) for path in paths])
    assert not any(path.exists() for path in paths)
    assert not recycle([str(tmp_path / "nunca existiu.txt")])


def test_no_explorer_in_front_means_no_folder(form):
    from airken.desktop._shell import WindowsSystem

    found = []

    def ask():
        system = WindowsSystem()
        try:
            found.append(system.folder())
        finally:
            system.close()

    thread = threading.Thread(target=ask)
    thread.start()
    thread.join(20)
    assert found == [""]
