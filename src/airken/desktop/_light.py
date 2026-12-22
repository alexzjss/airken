"""Brilho da tela. Importável apenas no Windows; use numa thread com COM iniciado.

Telas de notebook respondem pelo WMI; monitores externos, pelo cabo de vídeo (DDC/CI), se o
próprio monitor permitir no menu dele.
"""

from __future__ import annotations

import ctypes
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import POINTER, byref, wintypes

from airken.desktop import win32 as win
from airken.desktop.api import Rect

log = logging.getLogger(__name__)

dxva2 = ctypes.WinDLL("dxva2", use_last_error=True)
MONITOR_DEFAULTTONULL = 0


class PhysicalMonitor(ctypes.Structure):
    _pack_ = 1
    _layout_ = "ms"
    _fields_ = (("handle", wintypes.HANDLE), ("name", wintypes.WCHAR * 128))


_DW = POINTER(wintypes.DWORD)
MonitorFromPoint = win._bind(
    win.user32, "MonitorFromPoint", win.HANDLE, wintypes.POINT, wintypes.DWORD
)
CountMonitors = win._bind(
    dxva2, "GetNumberOfPhysicalMonitorsFromHMONITOR", win.BOOL, win.HANDLE, _DW
)
GetMonitors = win._bind(
    dxva2,
    "GetPhysicalMonitorsFromHMONITOR",
    win.BOOL,
    win.HANDLE,
    wintypes.DWORD,
    POINTER(PhysicalMonitor),
)
DestroyMonitors = win._bind(
    dxva2, "DestroyPhysicalMonitors", win.BOOL, wintypes.DWORD, POINTER(PhysicalMonitor)
)
GetBrightness = win._bind(dxva2, "GetMonitorBrightness", win.BOOL, win.HANDLE, _DW, _DW, _DW)
SetBrightness = win._bind(dxva2, "SetMonitorBrightness", win.BOOL, win.HANDLE, wintypes.DWORD)


@contextmanager
def _physical(area: Rect) -> Iterator[list[int]]:
    x, y = (area.left + area.right) // 2, (area.top + area.bottom) // 2
    monitor, count = MonitorFromPoint(wintypes.POINT(x, y), MONITOR_DEFAULTTONULL), wintypes.DWORD()
    if not monitor or not CountMonitors(monitor, byref(count)) or not count.value:
        yield []
        return
    found = (PhysicalMonitor * count.value)()
    if not GetMonitors(monitor, count, found):
        yield []
        return
    try:
        yield [item.handle for item in found]
    finally:
        DestroyMonitors(count, found)


def _limits(handle: int) -> tuple[int, int, int] | None:
    low, now, high = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
    if not GetBrightness(handle, byref(low), byref(now), byref(high)) or high.value <= low.value:
        return None
    return low.value, now.value, high.value


def _wmi(query: str) -> list:
    import comtypes.client

    service = comtypes.client.CoGetObject(r"winmgmts:\\.\root\wmi", dynamic=True)
    return list(service.ExecQuery(query))


def read(area: Rect) -> float | None:
    with _physical(area) as handles:
        for handle in handles:
            if limits := _limits(handle):
                low, now, high = limits
                return (now - low) / (high - low)
    try:
        for item in _wmi("SELECT CurrentBrightness FROM WmiMonitorBrightness"):
            return float(item.CurrentBrightness) / 100
    except Exception:
        log.debug("Sem brilho pelo WMI", exc_info=True)
    return None


def write(area: Rect, value: float) -> bool:
    value = min(max(value, 0.0), 1.0)
    with _physical(area) as handles:
        for handle in handles:
            if limits := _limits(handle):
                low, _, high = limits
                return bool(SetBrightness(handle, round(low + value * (high - low))))
    try:
        for item in _wmi("SELECT * FROM WmiMonitorBrightnessMethods"):
            item.WmiSetBrightness(0, round(value * 100))
            return True
    except Exception:
        log.debug("Sem brilho pelo WMI", exc_info=True)
    return False
