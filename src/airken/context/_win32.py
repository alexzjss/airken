"""Leitura da janela em foco. Importável apenas no Windows; usar sempre na mesma thread.

Não há aqui nenhuma chamada que leia título, texto, valor ou endereço, de propósito.
"""

from __future__ import annotations

import gc
import logging
import os
import time
from ctypes import POINTER, Structure, byref, c_wchar_p, create_unicode_buffer, sizeof
from typing import Any

from airken.context.watcher import FRAME_CLASS, Focus, Front, is_editable
from airken.desktop import win32 as win
from airken.desktop._structs import MONITORINFOEXW, RECT
from airken.desktop._uia import MTA, TIMEOUT_MS, _import_comtypes
from airken.desktop.api import WS_CAPTION

log = logging.getLogger(__name__)

TYPE_ID = 30003
ENABLED_ID = 30010
PASSWORD_ID = 30019
HAS_TEXT_ID = 30040
HAS_VALUE_ID = 30043
READ_ONLY_ID = 30046

SLOW = 0.15  # s; leitura mais lenta que isto conta como falha
BACKOFF, BACKOFF_MAX = 1.0, 30.0


class GUITHREADINFO(Structure):
    _fields_ = [
        ("cbSize", win.DWORD),
        ("flags", win.DWORD),
        ("hwndActive", win.HANDLE),
        ("hwndFocus", win.HANDLE),
        ("hwndCapture", win.HANDLE),
        ("hwndMenuOwner", win.HANDLE),
        ("hwndMoveSize", win.HANDLE),
        ("hwndCaret", win.HANDLE),
        ("rcCaret", RECT),
    ]


GetGUIThreadInfo = win._bind(
    win.user32, "GetGUIThreadInfo", win.BOOL, win.DWORD, POINTER(GUITHREADINFO)
)
FindWindowExW = win._bind(
    win.user32, "FindWindowExW", win.HANDLE, win.HANDLE, win.HANDLE, c_wchar_p, c_wchar_p
)
MonitorFromWindow = win._bind(win.user32, "MonitorFromWindow", win.HANDLE, win.HANDLE, win.DWORD)
QueryFullProcessImageNameW = win._bind(
    win.kernel32,
    "QueryFullProcessImageNameW",
    win.BOOL,
    win.HANDLE,
    win.DWORD,
    c_wchar_p,
    POINTER(win.DWORD),
)


def _thread_and_pid(hwnd: int) -> tuple[int, int]:
    pid = win.DWORD()
    return win.GetWindowThreadProcessId(hwnd, byref(pid)), pid.value


def _exe(pid: int) -> str:
    process = win.OpenProcess(win.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return ""
    try:
        path = create_unicode_buffer(32768)
        size = win.DWORD(len(path))
        if not QueryFullProcessImageNameW(process, 0, path, byref(size)):
            return ""
        return path.value.rsplit("\\", 1)[-1].lower()
    finally:
        win.CloseHandle(process)


def _fullscreen(hwnd: int, class_name: str) -> bool:
    rect, info = RECT(), MONITORINFOEXW()
    info.cbSize = sizeof(info)
    monitor = MonitorFromWindow(hwnd, win.MONITOR_DEFAULTTONEAREST)
    if not win.GetWindowRect(hwnd, byref(rect)) or not win.GetMonitorInfoW(monitor, byref(info)):
        return False
    # Sem barra de tarefas no monitor, uma janela maximizada também o cobre; a barra de título
    # as distingue. Apps da loja a mantêm mesmo em tela cheia.
    style = win.GetWindowLongW(hwnd, win.GWL_STYLE)
    if class_name != FRAME_CLASS and win.IsZoomed(hwnd) and style & WS_CAPTION == WS_CAPTION:
        return False
    full = info.rcMonitor
    return (
        rect.left <= full.left
        and rect.top <= full.top
        and rect.right >= full.right
        and rect.bottom >= full.bottom
    )


class Win32Probe:
    def __init__(self) -> None:
        self._own_pid = os.getpid()
        self._exe_of = (0, "")  # o último processo; evita abri-lo a cada leitura
        self._comtypes: Any = None
        self._uia: Any = None
        self._request: Any = None
        self._retry_at = 0.0
        self._wait = BACKOFF
        self._hwnd = 0

    def front(self) -> Front | None:
        hwnd = win.GetForegroundWindow()
        if not hwnd:
            return None
        _, pid = _thread_and_pid(hwnd)
        if pid == self._own_pid:
            return Front(hwnd, own=True)
        name = create_unicode_buffer(257)
        win.GetClassNameW(hwnd, name, len(name))
        class_name = name.value
        if class_name == FRAME_CLASS:
            # A moldura é do Windows; o app da loja é dono da janela de dentro
            core = FindWindowExW(hwnd, None, "Windows.UI.Core.CoreWindow", None)
            pid = _thread_and_pid(core)[1] if core else pid
        if self._exe_of[0] != pid:
            self._exe_of = (pid, _exe(pid))
        return Front(hwnd, self._exe_of[1], class_name, _fullscreen(hwnd, class_name))

    def editing(self, hwnd: int) -> bool:
        self.secret, self.kind = False, 0
        if win.IsHungAppWindow(hwnd):
            return False
        if hwnd != self._hwnd:  # outro programa merece nova chance
            self._hwnd = hwnd
            if self._uia is not None:
                self._retry_at, self._wait = 0.0, BACKOFF
        focus = self._focus() if time.perf_counter() >= self._retry_at else None
        self.secret = focus is not None and focus.password
        self.kind = focus.kind if focus is not None else 0
        decided = is_editable(focus) if focus else None
        return self._caret(hwnd) if decided is None else decided

    @staticmethod
    def _caret(hwnd: int) -> bool:
        info = GUITHREADINFO(cbSize=sizeof(GUITHREADINFO))
        return bool(GetGUIThreadInfo(_thread_and_pid(hwnd)[0], byref(info)) and info.hwndCaret)

    def _focus(self) -> Focus | None:
        start = time.perf_counter()
        try:
            if self._uia is None:
                self._connect()
                start = time.perf_counter()  # a primeira conexão pode gerar módulos: não conta
            element = self._uia.GetFocusedElementBuildCache(self._request)
            read = element.GetCachedPropertyValue
            focus = Focus(
                kind=read(TYPE_ID),
                enabled=bool(read(ENABLED_ID)),
                password=bool(read(PASSWORD_ID)),
                has_text=bool(read(HAS_TEXT_ID)),
                has_value=bool(read(HAS_VALUE_ID)),
                read_only=bool(read(READ_ONLY_ID)),
            )
        except Exception as error:  # COMError, ponteiro nulo ou UIA ausente: resta o cursor
            log.debug("Sem o elemento em foco: %s", type(error).__name__)
            focus = None
        now = time.perf_counter()
        if self._uia is None or now - start > SLOW:
            self._retry_at = now + self._wait
            self._wait = min(self._wait * 2, BACKOFF_MAX)
        elif focus:
            self._wait = BACKOFF
        return focus

    def _connect(self) -> None:
        if self._comtypes is None:
            comtypes = _import_comtypes()
            comtypes.CoInitializeEx(MTA)
            self._comtypes = comtypes
        import comtypes.client

        path = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"), "System32", "UIAutomationCore.dll"
        )
        module = comtypes.client.GetModule(path)
        uia = comtypes.client.CreateObject(module.CUIAutomation8, interface=module.IUIAutomation2)
        uia.ConnectionTimeout = uia.TransactionTimeout = TIMEOUT_MS
        uia.AutoSetFocus = False
        request = uia.CreateCacheRequest()
        for prop in (TYPE_ID, ENABLED_ID, PASSWORD_ID, HAS_TEXT_ID, HAS_VALUE_ID, READ_ONLY_ID):
            request.AddProperty(prop)
        request.TreeScope = 1  # só o elemento
        request.AutomationElementMode = 0  # só o cache: nenhuma chamada a mais ao programa
        self._uia, self._request = uia, request

    def close(self) -> None:
        # Os ponteiros precisam morrer antes da COM desta thread
        self._uia = self._request = None
        if self._comtypes is not None:
            gc.collect()
            self._comtypes.CoUninitialize()
            self._comtypes = None
