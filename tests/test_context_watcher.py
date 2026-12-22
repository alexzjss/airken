from __future__ import annotations

import sys
import threading
import time

import pytest

from airken.context.watcher import (
    COMBOBOX,
    DOCUMENT,
    EDIT,
    ContextWatcher,
    Focus,
    Front,
    classify,
    create_context_watcher,
    is_editable,
)
from airken.types import Context, Scene

CHROME = "Chrome_WidgetWin_1"


@pytest.mark.parametrize(
    ("exe", "class_name", "fullscreen", "scene"),
    [
        ("zen.exe", "MozillaWindowClass", False, Scene.BROWSER),
        ("Chrome.EXE", CHROME, False, Scene.BROWSER),
        ("msedge.exe", CHROME, True, Scene.VIDEO),
        ("firefox.exe", "MozillaWindowClass", True, Scene.VIDEO),
        ("vlc.exe", "Qt5QWindowIcon", True, Scene.VIDEO),
        ("vlc.exe", "Qt5QWindowIcon", False, Scene.GENERAL),
        ("applicationframehost.exe", "ApplicationFrameWindow", True, Scene.VIDEO),
        ("netflix.exe", "ApplicationFrameWindow", True, Scene.VIDEO),
        ("calculatorapp.exe", "ApplicationFrameWindow", True, Scene.GENERAL),
        ("powerpnt.exe", "screenClass", True, Scene.SLIDES),
        ("powerpnt.exe", "PPTFrameClass", False, Scene.GENERAL),
        ("soffice.bin", "SALFRAME", True, Scene.SLIDES),
        ("soffice.bin", "SALFRAME", False, Scene.GENERAL),
        ("explorer.exe", "WorkerW", True, Scene.GENERAL),
        ("code.exe", CHROME, True, Scene.GENERAL),
        ("", "", True, Scene.GENERAL),
    ],
)
def test_classify(exe, class_name, fullscreen, scene):
    assert classify(Front(1, exe, class_name, fullscreen)) is scene


@pytest.mark.parametrize(
    ("focus", "expected"),
    [
        (Focus(EDIT, has_value=True, read_only=False), True),
        (Focus(EDIT), True),
        (Focus(EDIT, has_value=True, read_only=True), False),
        (Focus(EDIT, enabled=False), False),
        (Focus(EDIT, password=True, has_value=True, read_only=False), False),
        (Focus(DOCUMENT, has_text=True, has_value=True, read_only=True), False),  # página
        (Focus(DOCUMENT, has_text=True, has_value=True, read_only=False), True),
        (Focus(DOCUMENT, has_text=True), None),  # Word: decide pelo cursor de texto
        (Focus(COMBOBOX, has_text=True, has_value=True, read_only=False), True),
        (Focus(COMBOBOX, has_value=True, read_only=False), False),
        (Focus(50000), None),
    ],
)
def test_is_editable(focus, expected):
    assert is_editable(focus) is expected


class FakeProbe:
    def __init__(self):
        self.window: Front | None = Front(1, "zen.exe")
        self.typing = self.secret = False
        self.kind = 0
        self.gate = threading.Event()
        self.gate.set()
        self.broken = self.closed = False

    def front(self):
        if self.broken:
            raise OSError("falhou")
        return self.window

    def editing(self, hwnd):
        self.gate.wait(2)
        return self.typing

    def close(self):
        self.closed = True


def until(condition):
    deadline = time.monotonic() + 2
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.002)
    return condition()


@pytest.fixture
def probe():
    return FakeProbe()


@pytest.fixture
def watcher(probe):
    watcher = ContextWatcher(lambda: probe, every=0.005)
    yield watcher
    watcher.close()
    assert probe.closed


def test_watcher_follows_the_front_window(watcher, probe):
    assert until(lambda: watcher.latest() == Context(Scene.BROWSER))
    probe.typing = True
    assert until(lambda: watcher.latest() == Context(Scene.BROWSER, True))
    probe.window = Front(2, "vlc.exe", fullscreen=True)
    assert until(lambda: watcher.latest().scene is Scene.VIDEO)


@pytest.mark.parametrize("window", [Front(9, own=True), None])
def test_own_or_missing_window_keeps_the_context(watcher, probe, window):
    assert until(lambda: watcher.latest() == Context(Scene.BROWSER))
    probe.window, probe.typing = window, True
    time.sleep(0.05)
    assert watcher.latest() == Context(Scene.BROWSER)


def test_scene_does_not_wait_for_the_focus(watcher, probe):
    probe.typing = True
    assert until(lambda: watcher.latest().editing)
    probe.gate.clear()
    probe.window = Front(2, "notepad.exe")
    # O foco da janela anterior não vale para a nova
    assert until(lambda: watcher.latest() == Context())
    probe.gate.set()


def test_failure_falls_back_to_general_and_recovers(watcher, probe):
    probe.broken = True
    assert until(lambda: watcher.latest() == Context())
    probe.broken = False
    assert until(lambda: watcher.latest().scene is Scene.BROWSER)


def test_probe_that_cannot_start():
    def fail():
        raise OSError("sem Win32")

    watcher = ContextWatcher(fail)
    watcher.close()
    assert watcher.latest() == Context()


@pytest.mark.skipif(sys.platform == "win32", reason="fora do Windows")
def test_absent_outside_windows():
    assert create_context_watcher() is None
