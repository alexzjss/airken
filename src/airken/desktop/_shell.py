"""Chamadas do Windows que os menus usam. Importável apenas no Windows, numa thread só."""

from __future__ import annotations

import ctypes
import gc
import json
import logging
import os
import subprocess
from collections.abc import Sequence
from ctypes import POINTER, byref, c_float, c_int, create_unicode_buffer
from pathlib import Path

import numpy as np

from airken.desktop import win32 as win
from airken.desktop._uia import MTA, _import_comtypes
from airken.desktop.api import (
    WS_CAPTION,
    WS_EX_APPWINDOW,
    WS_EX_TOOLWINDOW,
    KeyEvent,
    Monitor,
    MouseEvent,
    Rect,
    Show,
)
from airken.desktop.controller import SHELL_CLASSES
from airken.desktop.shell import App, AppWindow

log = logging.getLogger(__name__)

GetWindowTextLengthW = win._bind(win.user32, "GetWindowTextLengthW", c_int, win.HANDLE)
GetWindowTextW = win._bind(win.user32, "GetWindowTextW", c_int, win.HANDLE, ctypes.c_wchar_p, c_int)
GetWindow = win._bind(win.user32, "GetWindow", win.HANDLE, win.HANDLE, win.UINT)
ShowWindowAsync = win._bind(win.user32, "ShowWindowAsync", win.BOOL, win.HANDLE, c_int)
QueryFullProcessImageNameW = win._bind(
    win.kernel32,
    "QueryFullProcessImageNameW",
    win.BOOL,
    win.HANDLE,
    win.DWORD,
    ctypes.c_wchar_p,
    POINTER(win.DWORD),
)
GW_OWNER = 4
FRAME = "ApplicationFrameWindow"
PINNED = r"Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"
LIST_APPS = (
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
)
LIST_SECONDS = 30


class WindowsSystem:
    def __init__(self) -> None:
        self._api = win.CtypesApi()
        self._paths: dict[int, str] = {}
        self._comtypes = _import_comtypes()
        self._comtypes.CoInitializeEx(MTA)

    def close(self) -> None:
        gc.collect()
        self._comtypes.CoUninitialize()

    # --- janelas ---

    def windows(self) -> list[AppWindow]:
        handles: list[int] = []

        def visit(hwnd: int | None, _param: int) -> bool:
            if hwnd and win.IsWindowVisible(hwnd):
                handles.append(hwnd)
            return True

        callback = win.WNDENUMPROC(visit)
        win.EnumWindows(callback, 0)
        found = [window for hwnd in handles if (window := self._window(hwnd))]
        alive = {window.info.pid for window in found}
        self._paths = {pid: path for pid, path in self._paths.items() if pid in alive}
        return found

    def _window(self, hwnd: int) -> AppWindow | None:
        size = GetWindowTextLengthW(hwnd)
        if not size or self._api._cloaked(hwnd):
            return None
        info = self._api.window(hwnd)
        if info is None or info.pid == self._api.own_pid or info.class_name in SHELL_CLASSES:
            return None
        listed = bool(info.ex_style & WS_EX_APPWINDOW)
        owned = bool(GetWindow(hwnd, GW_OWNER))
        if not listed and (owned or info.ex_style & WS_EX_TOOLWINDOW):
            return None
        if not listed and not info.style & WS_CAPTION and not info.maximized:
            if info.rect.width < 200 or info.rect.height < 120:
                return None  # sobreposições sem moldura
        text = create_unicode_buffer(size + 1)
        # Não manda mensagem à janela: lê o título guardado pelo sistema, e nunca trava
        GetWindowTextW(hwnd, text, len(text))
        return AppWindow(info, text.value, self._path(hwnd, info.pid, info.class_name))

    def _path(self, hwnd: int, pid: int, class_name: str) -> str:
        if class_name == FRAME:
            return ""  # a moldura é do Windows; o programa da loja mora dentro dela
        if pid not in self._paths:
            process = win.OpenProcess(win.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            path = ""
            if process:
                try:
                    buffer, size = create_unicode_buffer(32768), win.DWORD(32768)
                    if QueryFullProcessImageNameW(process, 0, buffer, byref(size)):
                        path = buffer.value
                finally:
                    win.CloseHandle(process)
            self._paths[pid] = path
        return self._paths[pid]

    def monitors(self) -> list[Monitor]:
        return self._api.monitors()

    def foreground(self) -> int:
        return self._api.foreground()

    def under_cursor(self) -> int:
        point = self._api.cursor()
        found = win.WindowFromPoint(win.POINT(*point)) if point else None
        return (win.GetAncestor(found, win.GA_ROOT) if found else 0) or 0

    def activate(self, hwnd: int, minimized: bool) -> None:
        if win.IsHungAppWindow(hwnd):
            return
        if minimized:
            ShowWindowAsync(hwnd, int(Show.RESTORE))
        self._api.activate(hwnd)

    def place(self, hwnd: int, show: Show, rect: Rect) -> bool:
        return not win.IsHungAppWindow(hwnd) and self._api.set_placement(hwnd, show, rect)

    def picture(self, hwnd: int, width: int) -> np.ndarray | None:
        from airken.desktop._screen import capture_window

        if win.IsIconic(hwnd) or win.IsHungAppWindow(hwnd):
            return None
        return capture_window(hwnd, width)

    def close_window(self, hwnd: int) -> None:
        self._api.post_close(hwnd)

    def keys(self, events: Sequence[KeyEvent]) -> None:
        self._api.send_input([*events])

    # --- programas ---

    def pinned(self) -> list[App]:
        folder = Path(os.environ.get("APPDATA", "")) / PINNED
        links = sorted(folder.glob("*.lnk"), key=lambda p: p.stat().st_mtime)
        if not links:
            return []
        import comtypes.client

        host = comtypes.client.CreateObject("WScript.Shell", dynamic=True)
        apps = []
        for link in links:
            try:
                path = str(host.CreateShortcut(str(link)).TargetPath)
            except Exception:
                log.debug("Atalho ilegível", exc_info=True)
                continue
            apps.append(App(link.stem, str(link), path))
        return apps

    def installed(self) -> list[App]:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", LIST_APPS],
            capture_output=True,
            timeout=LIST_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        data = json.loads(result.stdout.decode("utf-8", "replace") or "[]")
        data = data if isinstance(data, list) else [data]
        return [
            App(item["Name"], "shell:AppsFolder\\" + item["AppID"])
            for item in data
            if item.get("Name") and item.get("AppID")
        ]

    def launch(self, target: str) -> None:
        self._api.send_input([MouseEvent(0)])  # quem gera entrada pode trazer janela à frente
        if target.startswith("shell:"):
            subprocess.Popen(["explorer.exe", target])
        else:
            os.startfile(target)

    def folder(self) -> str:
        import comtypes.client

        front = self._api.foreground()
        shell = comtypes.client.CreateObject("Shell.Application", dynamic=True)
        title = create_unicode_buffer(512)
        GetWindowTextW(front, title, len(title))
        found = ""
        windows = shell.Windows()
        for index in range(windows.Count):
            try:
                window = windows.Item(index)
                if window is None or window.HWND != front:
                    continue
                path, name = window.Document.Folder.Self.Path, window.LocationName
            except Exception:  # abas de outros tipos não têm pasta
                continue
            if os.path.isdir(path):
                # Cada aba aparece com a mesma janela; o título é o da que está à vista
                if name and title.value.startswith(name):
                    return path
                found = found or path
        return found

    # --- som ---

    def set_volume(self, percent: int) -> bool:
        try:
            endpoint = _endpoint_volume(self._comtypes)
            endpoint.SetMasterVolumeLevelScalar(c_float(min(max(percent, 0), 100) / 100), None)
            return True
        except Exception:
            log.warning("Volume indisponível", exc_info=True)
            return False

    def volume(self) -> float | None:
        try:
            return float(_endpoint_volume(self._comtypes).GetMasterVolumeLevelScalar())
        except Exception:
            log.debug("Volume indisponível", exc_info=True)
            return None

    # --- Não perturbe ---

    def quiet(self) -> bool | None:
        from airken.desktop import _quiet

        return _quiet.read()

    def set_quiet(self, on: bool) -> bool:
        from airken.desktop import _quiet

        return _quiet.write(on)

    # --- brilho ---

    def brightness(self, area: Rect) -> float | None:
        from airken.desktop import _light

        return _light.read(area)

    def set_brightness(self, area: Rect, value: float) -> bool:
        from airken.desktop import _light

        return _light.write(area, value)


def _endpoint_volume(comtypes):
    """IAudioEndpointVolume da saída padrão, sem depender de outra biblioteca."""
    from ctypes import HRESULT, c_void_p
    from ctypes.wintypes import DWORD

    from comtypes import COMMETHOD, GUID, IUnknown

    class Volume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "GetChannelCount", (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float), (["in"], c_void_p)),
            COMMETHOD(
                [], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float), (["in"], c_void_p)
            ),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float))),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float))),
        ]

    class Device(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD(
                [],
                HRESULT,
                "Activate",
                (["in"], POINTER(GUID)),
                (["in"], DWORD),
                (["in"], c_void_p),
                (["out"], POINTER(POINTER(IUnknown))),
            )
        ]

    class Enumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], DWORD), (["in"], DWORD),
                      (["in"], c_void_p)),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], DWORD), (["in"], DWORD),
                      (["out"], POINTER(POINTER(Device)))),
        ]  # fmt: skip

    enumerator = comtypes.CoCreateInstance(
        GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=Enumerator
    )
    device = enumerator.GetDefaultAudioEndpoint(0, 1)
    return device.Activate(byref(Volume._iid_), 23, None).QueryInterface(Volume)


class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = (
        ("hwnd", win.HANDLE),
        ("wFunc", win.UINT),
        ("pFrom", ctypes.c_wchar_p),
        ("pTo", ctypes.c_wchar_p),
        ("fFlags", ctypes.c_ushort),
        ("fAnyOperationsAborted", win.BOOL),
        ("hNameMappings", ctypes.c_void_p),
        ("lpszProgressTitle", ctypes.c_wchar_p),
    )


FO_DELETE = 3
# Sem perguntas, menos uma: onde não há Lixeira, o Windows avisa antes de apagar de vez
BIN_FLAGS = 0x0040 | 0x0010 | 0x0004 | 0x4000  # ALLOWUNDO, NOCONFIRMATION, SILENT, WANTNUKEWARNING


def recycle(paths: Sequence[str]) -> bool:
    """Manda para a Lixeira. Falso se algo falhou ou a pessoa cancelou."""
    joined = ctypes.create_unicode_buffer("\0".join(paths) + "\0")
    job = SHFILEOPSTRUCTW(wFunc=FO_DELETE, fFlags=BIN_FLAGS)
    job.pFrom = ctypes.cast(joined, ctypes.c_wchar_p)
    call = ctypes.windll.shell32.SHFileOperationW
    call.argtypes, call.restype = (POINTER(SHFILEOPSTRUCTW),), c_int
    return call(byref(job)) == 0 and not job.fAnyOperationsAborted
