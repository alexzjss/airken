"""Cópia de um pedaço da tela para a memória. Importável apenas no Windows."""

from __future__ import annotations

import ctypes
from ctypes import POINTER, Structure, byref, c_int, c_int32, c_uint16, c_uint32, c_void_p, sizeof

import numpy as np

from airken.desktop import win32 as win
from airken.desktop.api import Rect

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class BITMAPINFOHEADER(Structure):
    _fields_ = [
        ("biSize", c_uint32),
        ("biWidth", c_int32),
        ("biHeight", c_int32),
        ("biPlanes", c_uint16),
        ("biBitCount", c_uint16),
        ("biCompression", c_uint32),
        ("biSizeImage", c_uint32),
        ("biXPelsPerMeter", c_int32),
        ("biYPelsPerMeter", c_int32),
        ("biClrUsed", c_uint32),
        ("biClrImportant", c_uint32),
    ]


GetDC = win._bind(win.user32, "GetDC", c_void_p, c_void_p)
ReleaseDC = win._bind(win.user32, "ReleaseDC", c_int, c_void_p, c_void_p)
CreateCompatibleDC = win._bind(gdi32, "CreateCompatibleDC", c_void_p, c_void_p)
DeleteDC = win._bind(gdi32, "DeleteDC", c_int, c_void_p)
SelectObject = win._bind(gdi32, "SelectObject", c_void_p, c_void_p, c_void_p)
DeleteObject = win._bind(gdi32, "DeleteObject", c_int, c_void_p)
CreateDIBSection = win._bind(
    gdi32,
    "CreateDIBSection",
    c_void_p,
    c_void_p,
    POINTER(BITMAPINFOHEADER),
    c_uint32,
    POINTER(c_void_p),
    c_void_p,
    c_uint32,
)
BitBlt = win._bind(
    gdi32,
    "BitBlt",
    c_int,
    c_void_p,
    c_int,
    c_int,
    c_int,
    c_int,
    c_void_p,
    c_int,
    c_int,
    c_uint32,
)
SRCCOPY = 0x00CC0020


def cursor() -> tuple[int, int] | None:
    point = win.POINT()
    return (point.x, point.y) if win.GetCursorPos(byref(point)) else None


def capture(area: Rect) -> np.ndarray | None:
    """BGRA; ``None`` se o Windows negar (tela de bloqueio, UAC)."""
    width, height = area.size
    if width <= 0 or height <= 0:
        return None
    screen = GetDC(None)
    if not screen:
        return None
    memory = CreateCompatibleDC(screen)
    header = BITMAPINFOHEADER(
        biSize=sizeof(BITMAPINFOHEADER),
        biWidth=width,
        biHeight=-height,  # de cima para baixo
        biPlanes=1,
        biBitCount=32,
    )
    pixels = c_void_p()
    bitmap = CreateDIBSection(screen, byref(header), 0, byref(pixels), None, 0)
    try:
        if not memory or not bitmap or not pixels.value:
            return None
        previous = SelectObject(memory, bitmap)
        copied = BitBlt(memory, 0, 0, width, height, screen, area.left, area.top, SRCCOPY)
        SelectObject(memory, previous)
        if not copied:
            return None
        raw = ctypes.string_at(pixels.value, width * height * 4)
        return np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
    finally:
        if bitmap:
            DeleteObject(bitmap)
        if memory:
            DeleteDC(memory)
        ReleaseDC(None, screen)
