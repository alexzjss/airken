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
PrintWindow = win._bind(win.user32, "PrintWindow", c_int, c_void_p, c_void_p, c_uint32)
PW_RENDERFULLCONTENT = 2  # sem isto, navegadores e apps com aceleração saem pretos


def cursor() -> tuple[int, int] | None:
    point = win.POINT()
    return (point.x, point.y) if win.GetCursorPos(byref(point)) else None


def capture(area: Rect) -> np.ndarray | None:
    """BGRA; ``None`` se o Windows negar (tela de bloqueio, UAC)."""

    def draw(memory, screen) -> int:
        return BitBlt(memory, 0, 0, *area.size, screen, area.left, area.top, SRCCOPY)

    return _drawn(*area.size, draw)


def capture_window(hwnd: int, width: int) -> np.ndarray | None:
    """A janela inteira, mesmo coberta por outras, reduzida a ``width`` pixels de largura."""
    import cv2

    rect = win.RECT()
    if not win.GetWindowRect(hwnd, byref(rect)):
        return None
    size = (rect.right - rect.left, rect.bottom - rect.top)
    full = _drawn(*size, lambda memory, _: PrintWindow(hwnd, memory, PW_RENDERFULLCONTENT))
    if full is None or not full[..., :3].any():
        return None  # janelas protegidas saem pretas: melhor mostrar o ícone
    scale = min(width / size[0], 1.0)
    small = (max(round(size[0] * scale), 1), max(round(size[1] * scale), 1))
    return cv2.resize(full, small, interpolation=cv2.INTER_AREA)


def _drawn(width: int, height: int, draw) -> np.ndarray | None:
    """Prepara um mapa de bits, deixa ``draw`` pintar nele e devolve os pixels."""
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
        copied = draw(memory, screen)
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
