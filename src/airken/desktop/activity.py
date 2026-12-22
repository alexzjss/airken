"""Há quanto tempo alguém usou o teclado ou o mouse de verdade."""

from __future__ import annotations

import sys


def seconds_since_input() -> float:
    """Só o instante do último uso: não diz qual tecla foi, e o airken nunca pergunta.

    O Windows também conta os eventos que nós mesmos enviamos; por isso só vale consultar
    com o controle em repouso, quando nada está sendo enviado.
    """
    if sys.platform != "win32":
        return float("inf")
    import ctypes
    from ctypes import wintypes

    class LastInput(ctypes.Structure):
        _fields_ = (("size", wintypes.UINT), ("time", wintypes.DWORD))

    info = LastInput(ctypes.sizeof(LastInput))
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return float("inf")
    ticks = ctypes.windll.kernel32.GetTickCount()
    return ((ticks - info.time) & 0xFFFFFFFF) / 1000  # o contador de 32 bits dá a volta
