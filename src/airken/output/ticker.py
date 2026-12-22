"""Espera curta e precisa que uma outra thread pode interromper."""

from __future__ import annotations

import logging
import sys
import threading

log = logging.getLogger(__name__)


class Waker:
    """Evento com tempo limite. No Linux e no macOS o próprio ``Event`` já é preciso."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    def wait(self, timeout: float | None) -> None:
        self._event.wait(timeout)
        self._event.clear()

    def close(self) -> None:
        pass


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateEventW.restype = wintypes.HANDLE
    _k32.CreateEventW.argtypes = (
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    )
    _k32.SetEvent.argtypes = (wintypes.HANDLE,)
    _k32.CreateWaitableTimerExW.restype = wintypes.HANDLE
    _k32.CreateWaitableTimerExW.argtypes = (
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
    )
    _k32.SetWaitableTimer.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(ctypes.c_longlong),
        wintypes.LONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
    )
    _k32.WaitForMultipleObjects.argtypes = (
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
        wintypes.BOOL,
        wintypes.DWORD,
    )
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)

    _HIGH_RESOLUTION, _ALL_ACCESS, _INFINITE = 0x2, 0x1F0003, 0xFFFFFFFF

    class HighResolutionWaker(Waker):
        """``Event.wait`` no Windows arredonda para 15,6 ms, o que daria 64 Hz irregulares.

        ``time.sleep`` é preciso, mas não acorda antes da hora, e um clique esperaria o passo
        seguinte. O temporizador de alta resolução junto com um evento resolve os dois.
        """

        def __init__(self) -> None:
            super().__init__()
            self._wake = _k32.CreateEventW(None, False, False, None)
            self._timer = _k32.CreateWaitableTimerExW(None, None, _HIGH_RESOLUTION, _ALL_ACCESS)
            if not self._wake or not self._timer:
                error = ctypes.WinError(ctypes.get_last_error())
                self.close()
                raise error
            self._both = (wintypes.HANDLE * 2)(self._wake, self._timer)

        def set(self) -> None:
            _k32.SetEvent(self._wake)

        def wait(self, timeout: float | None) -> None:
            count = 1
            if timeout is not None:
                # Negativo = relativo, em unidades de 100 ns
                due = ctypes.c_longlong(-max(int(timeout * 1e7), 1))
                if _k32.SetWaitableTimer(self._timer, ctypes.byref(due), 0, None, None, False):
                    count = 2
            limit = _INFINITE if timeout is None or count == 2 else int(timeout * 1000) + 1
            _k32.WaitForMultipleObjects(count, self._both, False, limit)

        def close(self) -> None:
            for handle in (self._wake, self._timer):
                if handle:
                    _k32.CloseHandle(handle)
            self._wake = self._timer = None


def create_waker() -> Waker:
    if sys.platform == "win32":
        try:
            return HighResolutionWaker()
        except OSError:  # Windows 10 anterior à versão 1803
            log.warning("Sem temporizador de alta resolução; o cursor ficará menos suave")
    return Waker()
