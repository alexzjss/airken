"""Exercita o Win32 de verdade, só sobre uma janela nativa criada aqui, em outro processo."""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

if sys.platform != "win32":
    pytest.skip("exige Windows", allow_module_level=True)

from airken.context import watcher as watching
from airken.context._win32 import Win32Probe, _exe, _fullscreen
from airken.desktop import set_dpi_awareness
from airken.desktop import win32 as win
from airken.types import Context, Scene

pytestmark = pytest.mark.windows

WS_POPUP, WS_VISIBLE, WS_CHILD = 0x80000000, 0x10000000, 0x40000000
WS_OVERLAPPEDWINDOW = 0x00CF0000


def run_window(kind: str) -> None:
    """Corpo do processo filho: moldura STATIC com um campo EDIT que recebe o foco."""
    set_dpi_awareness()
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
    set_focus = win._bind(win.user32, "SetFocus", win.HANDLE, win.HANDLE)
    dispatch = win._bind(win.user32, "DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(win.MSG))
    size = win.GetSystemMetrics(0), win.GetSystemMetrics(1)
    style, place = WS_OVERLAPPEDWINDOW, (100, 100, 400, 300)
    if kind == "full":
        style, place = WS_POPUP, (0, 0, *size)
    top = create(8, "STATIC", "", style | WS_VISIBLE, *place, None, None, None, None)
    edit = create(0, "EDIT", "", WS_CHILD | WS_VISIBLE, 20, 20, 200, 30, top, None, None, None)
    win.SetForegroundWindow(top)
    set_focus(edit)
    print(top, flush=True)
    message = win.MSG()
    while win.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        dispatch(ctypes.byref(message))


if __name__ == "__main__":
    run_window(sys.argv[1])
    sys.exit()


@pytest.fixture
def window(request):
    set_dpi_awareness()
    child = subprocess.Popen(
        [sys.executable, __file__, request.param], stdout=subprocess.PIPE, text=True
    )
    hwnd = int(child.stdout.readline())
    yield hwnd
    child.kill()
    child.wait(5)


@pytest.fixture
def probe():
    # Como no app: numa thread só dela. A principal pode já ter a COM em modo STA.
    with ThreadPoolExecutor(1) as thread:
        probe = Win32Probe()
        yield lambda name, *args: thread.submit(getattr(probe, name), *args).result(20)
        thread.submit(probe.close).result(20)


def test_own_process_name():
    assert _exe(os.getpid()).startswith("python")


@pytest.mark.parametrize(
    ("window", "expected"), [("normal", False), ("full", True)], indirect=["window"]
)
def test_fullscreen(window, expected):
    assert _fullscreen(window, "Static") is expected


@pytest.mark.parametrize("window", ["normal"], indirect=True)
def test_foreground_and_edit_field(window, probe):
    deadline = time.monotonic() + 5
    while win.GetForegroundWindow() != window:
        if time.monotonic() > deadline:
            pytest.skip("a sessão não deixou a janela vir para a frente")
        time.sleep(0.05)
    front = probe("front")
    assert front.hwnd == window and not front.own and not front.fullscreen
    assert front.exe.startswith("python") and front.class_name == "Static"
    assert probe("_caret", window)
    probe("_connect")  # um erro aqui aparece inteiro; em ``editing`` ele é engolido
    assert probe("_focus") is not None
    assert probe("editing", window)


def test_watcher_runs_and_closes():
    watcher = watching.create_context_watcher()
    assert watcher is not None
    time.sleep(0.6)
    context = watcher.latest()
    assert isinstance(context, Context) and isinstance(context.scene, Scene)
    watcher.close()
    assert not watcher._thread.is_alive()
