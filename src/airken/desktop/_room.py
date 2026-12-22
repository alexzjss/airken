"""Mídia, bateria e bloqueio. Importável apenas no Windows."""

from __future__ import annotations

import asyncio
import gc
from ctypes import POINTER, Structure, byref, c_byte, wintypes

from airken.desktop import win32 as win
from airken.desktop._uia import MTA, _import_comtypes
from airken.desktop.room import Track

ANSWER = 3.0  # s; um player travado não pode segurar os outros pedidos
DESKTOP_SWITCHDESKTOP = 0x0100


class SYSTEM_POWER_STATUS(Structure):
    _fields_ = (
        ("ACLineStatus", c_byte),
        ("BatteryFlag", c_byte),
        ("BatteryLifePercent", c_byte),
        ("SystemStatusFlag", c_byte),
        ("BatteryLifeTime", wintypes.DWORD),
        ("BatteryFullLifeTime", wintypes.DWORD),
    )


GetSystemPowerStatus = win._bind(
    win.kernel32, "GetSystemPowerStatus", win.BOOL, POINTER(SYSTEM_POWER_STATUS)
)
LockWorkStation = win._bind(win.user32, "LockWorkStation", win.BOOL)
OpenInputDesktop = win._bind(
    win.user32, "OpenInputDesktop", win.HANDLE, win.DWORD, win.BOOL, win.DWORD
)
CloseDesktop = win._bind(win.user32, "CloseDesktop", win.BOOL, win.HANDLE)


def battery() -> tuple[int, bool] | None:
    status = SYSTEM_POWER_STATUS()
    if not GetSystemPowerStatus(byref(status)):
        return None
    percent, flag = status.BatteryLifePercent & 0xFF, status.BatteryFlag & 0xFF
    if percent > 100 or flag & 128:  # 128 = sem bateria; 255 = desconhecido
        return None
    return percent, status.ACLineStatus == 1


def lock() -> bool:
    return bool(LockWorkStation())


def locked() -> bool:
    """Com a tela bloqueada, a área que recebe o teclado é outra e não se deixa abrir."""
    desktop = OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
    if not desktop:
        return True
    CloseDesktop(desktop)
    return False


class WindowsPlayer:
    """O mesmo controle de mídia que o Windows mostra no volume; vale para navegador e apps."""

    def __init__(self) -> None:
        self._comtypes = _import_comtypes()
        self._comtypes.CoInitializeEx(MTA)
        from winrt.windows.media import control

        self._control = control
        self._loop = asyncio.new_event_loop()
        self._manager = self._wait(
            control.GlobalSystemMediaTransportControlsSessionManager.request_async()
        )
        self._paused: list = []

    def _wait(self, operation):
        async def answer():
            return await asyncio.wait_for(_awaited(operation), ANSWER)

        return self._loop.run_until_complete(answer())

    def _plays(self, session) -> bool:
        info = session.get_playback_info()
        status = self._control.GlobalSystemMediaTransportControlsSessionPlaybackStatus
        return info is not None and info.playback_status == status.PLAYING

    def track(self) -> Track | None:
        session = self._manager.get_current_session()
        if session is None:
            return None
        details = self._wait(session.try_get_media_properties_async())
        if details is None or not details.title:
            return None
        return Track(details.title, details.artist or "", self._plays(session))

    def pause(self) -> int:
        found = [s for s in self._manager.get_sessions() if self._plays(s)]
        done = [s for s in found if self._wait(s.try_pause_async())]
        self._paused = done or self._paused
        return len(done)

    def resume(self) -> None:
        paused, self._paused = self._paused, []
        for session in paused:
            if not self._plays(session):
                self._wait(session.try_play_async())

    def close(self) -> None:
        self._paused, self._manager = [], None
        self._loop.close()
        gc.collect()
        self._comtypes.CoUninitialize()


async def _awaited(operation):
    return await operation
