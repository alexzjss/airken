"""Camada Win32 em ctypes: só chamadas, sem decisões. Importável apenas no Windows."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from ctypes import POINTER, byref, c_int, c_size_t, c_ssize_t, c_uint8, c_uint32, c_void_p, sizeof
from ctypes import c_int32 as LONG
from typing import Any

from airken.desktop import api as w
from airken.desktop._structs import (
    INPUT,
    KBDLLHOOKSTRUCT,
    KEYBDINPUT,
    MINMAXINFO,
    MONITORINFOEXW,
    MOUSEINPUT,
    MSG,
    POINT,
    RECT,
    TOKEN_MANDATORY_LABEL,
    WINDOWPLACEMENT,
)
from airken.desktop.api import KeyEvent, Monitor, MouseEvent, Rect, Show, WindowInfo

if sys.platform != "win32":
    raise ImportError("airken.desktop.win32 só funciona no Windows")

log = logging.getLogger(__name__)

HANDLE = c_void_p  # 64 bits; o c_int implícito do ctypes truncaria
BOOL = c_int
UINT = DWORD = c_uint32

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)

WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, HANDLE, c_ssize_t)
MONITORENUMPROC = ctypes.WINFUNCTYPE(BOOL, HANDLE, HANDLE, POINTER(RECT), c_ssize_t)


def _bind(dll: ctypes.WinDLL, name: str, restype: Any, *argtypes: Any) -> Any:
    function = getattr(dll, name)
    function.restype = restype
    function.argtypes = argtypes
    return function


SendInput = _bind(user32, "SendInput", UINT, UINT, POINTER(INPUT), c_int)
GetCursorPos = _bind(user32, "GetCursorPos", BOOL, POINTER(POINT))
GetSystemMetrics = _bind(user32, "GetSystemMetrics", c_int, c_int)
EnumDisplayMonitors = _bind(
    user32, "EnumDisplayMonitors", BOOL, HANDLE, POINTER(RECT), MONITORENUMPROC, c_ssize_t
)
GetMonitorInfoW = _bind(user32, "GetMonitorInfoW", BOOL, HANDLE, POINTER(MONITORINFOEXW))
MonitorFromRect = _bind(user32, "MonitorFromRect", HANDLE, POINTER(RECT), DWORD)

EnumWindows = _bind(user32, "EnumWindows", BOOL, WNDENUMPROC, c_ssize_t)
IsWindow = _bind(user32, "IsWindow", BOOL, HANDLE)
IsWindowVisible = _bind(user32, "IsWindowVisible", BOOL, HANDLE)
IsWindowEnabled = _bind(user32, "IsWindowEnabled", BOOL, HANDLE)
IsIconic = _bind(user32, "IsIconic", BOOL, HANDLE)
IsZoomed = _bind(user32, "IsZoomed", BOOL, HANDLE)
IsHungAppWindow = _bind(user32, "IsHungAppWindow", BOOL, HANDLE)
GetWindowRect = _bind(user32, "GetWindowRect", BOOL, HANDLE, POINTER(RECT))
GetClassNameW = _bind(user32, "GetClassNameW", c_int, HANDLE, ctypes.c_wchar_p, c_int)
# Os estilos cabem em 32 bits; a variante *Ptr só é necessária para ponteiros
GetWindowLongW = _bind(user32, "GetWindowLongW", LONG, HANDLE, c_int)
GetWindowThreadProcessId = _bind(user32, "GetWindowThreadProcessId", DWORD, HANDLE, POINTER(DWORD))
GetDpiForWindow = _bind(user32, "GetDpiForWindow", UINT, HANDLE)
GetAncestor = _bind(user32, "GetAncestor", HANDLE, HANDLE, UINT)
WindowFromPoint = _bind(user32, "WindowFromPoint", HANDLE, POINT)
GetWindowPlacement = _bind(user32, "GetWindowPlacement", BOOL, HANDLE, POINTER(WINDOWPLACEMENT))
SetWindowPlacement = _bind(user32, "SetWindowPlacement", BOOL, HANDLE, POINTER(WINDOWPLACEMENT))
SetWindowPos = _bind(user32, "SetWindowPos", BOOL, HANDLE, HANDLE, c_int, c_int, c_int, c_int, UINT)
GetForegroundWindow = _bind(user32, "GetForegroundWindow", HANDLE)
SetForegroundWindow = _bind(user32, "SetForegroundWindow", BOOL, HANDLE)
SendMessageTimeoutW = _bind(
    user32,
    "SendMessageTimeoutW",
    c_ssize_t,
    HANDLE,
    UINT,
    c_size_t,
    c_ssize_t,
    UINT,
    UINT,
    POINTER(c_size_t),
)
PostMessageW = _bind(user32, "PostMessageW", BOOL, HANDLE, UINT, c_size_t, c_ssize_t)

RegisterHotKey = _bind(user32, "RegisterHotKey", BOOL, HANDLE, c_int, UINT, UINT)
UnregisterHotKey = _bind(user32, "UnregisterHotKey", BOOL, HANDLE, c_int)
GetMessageW = _bind(user32, "GetMessageW", c_int, POINTER(MSG), HANDLE, UINT, UINT)
PeekMessageW = _bind(user32, "PeekMessageW", BOOL, POINTER(MSG), HANDLE, UINT, UINT, UINT)
PostThreadMessageW = _bind(user32, "PostThreadMessageW", BOOL, DWORD, UINT, c_size_t, c_ssize_t)

HOOKPROC = ctypes.WINFUNCTYPE(c_ssize_t, c_int, c_size_t, c_ssize_t)
SetWindowsHookExW = _bind(user32, "SetWindowsHookExW", HANDLE, c_int, HOOKPROC, HANDLE, DWORD)
UnhookWindowsHookEx = _bind(user32, "UnhookWindowsHookEx", BOOL, HANDLE)
CallNextHookEx = _bind(user32, "CallNextHookEx", c_ssize_t, HANDLE, c_int, c_size_t, c_ssize_t)
GetKeyState = _bind(user32, "GetKeyState", ctypes.c_short, c_int)
GetKeyboardLayout = _bind(user32, "GetKeyboardLayout", HANDLE, DWORD)
ToUnicodeEx = _bind(
    user32, "ToUnicodeEx", c_int, UINT, UINT, POINTER(c_uint8), ctypes.c_wchar_p, c_int, UINT,
    HANDLE,
)  # fmt: skip

SetProcessDpiAwarenessContext = _bind(user32, "SetProcessDpiAwarenessContext", BOOL, HANDLE)
GetThreadDpiAwarenessContext = _bind(user32, "GetThreadDpiAwarenessContext", HANDLE)
AreDpiAwarenessContextsEqual = _bind(user32, "AreDpiAwarenessContextsEqual", BOOL, HANDLE, HANDLE)

DwmGetWindowAttribute = _bind(dwmapi, "DwmGetWindowAttribute", LONG, HANDLE, DWORD, c_void_p, DWORD)

GetCurrentThreadId = _bind(kernel32, "GetCurrentThreadId", DWORD)
GetCurrentProcess = _bind(kernel32, "GetCurrentProcess", HANDLE)
OpenProcess = _bind(kernel32, "OpenProcess", HANDLE, DWORD, BOOL, DWORD)
CloseHandle = _bind(kernel32, "CloseHandle", BOOL, HANDLE)
OpenProcessToken = _bind(advapi32, "OpenProcessToken", BOOL, HANDLE, DWORD, POINTER(HANDLE))
GetTokenInformation = _bind(
    advapi32, "GetTokenInformation", BOOL, HANDLE, c_int, c_void_p, DWORD, POINTER(DWORD)
)
GetSidSubAuthorityCount = _bind(advapi32, "GetSidSubAuthorityCount", POINTER(c_uint8), c_void_p)
GetSidSubAuthority = _bind(advapi32, "GetSidSubAuthority", POINTER(DWORD), c_void_p, DWORD)

try:  # sem documentação de link; falta em builds antigos do Windows 10
    IsWindowArranged = _bind(user32, "IsWindowArranged", BOOL, HANDLE)
except AttributeError:
    IsWindowArranged = None

GetModuleHandleW = _bind(kernel32, "GetModuleHandleW", HANDLE, ctypes.c_wchar_p)
WH_KEYBOARD_LL = 13
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
LLKHF_INJECTED = 0x10

DPI_PER_MONITOR_V2 = HANDLE(-4)

SM_SWAPBUTTON = 23
SM_CXMINTRACK, SM_CYMINTRACK = 34, 35
MONITORINFOF_PRIMARY = 1
MONITOR_DEFAULTTONEAREST = 2

GWL_STYLE = -16
GWL_EXSTYLE = -20
GA_ROOT = 2
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_ASYNCWINDOWPOS = 0x4000

WPF_RESTORETOMAXIMIZED = 0x0002
WPF_ASYNCWINDOWPLACEMENT = 0x0004

WM_QUIT = 0x0012
WM_GETMINMAXINFO = 0x0024
WM_NCHITTEST = 0x0084
WM_SYSCOMMAND = 0x0112
WM_HOTKEY = 0x0312
SC_CLOSE = 0xF060
HTTRANSPARENT = -1
SMTO_BLOCK = 0x0001
SMTO_ABORTIFHUNG = 0x0002
HIT_TEST_MS = 40

ERROR_ACCESS_DENIED = 5
ERROR_HOTKEY_ALREADY_REGISTERED = 1409
MOD_NOREPEAT = 0x4000
HOTKEY_ID = 1

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
# Sem a marca de estendida, setas e Page Up/Down seriam as do teclado numérico
EXTENDED_KEYS = frozenset(
    {
        w.VK_PRIOR,
        w.VK_NEXT,
        w.VK_LEFT,
        w.VK_RIGHT,
        w.VK_LWIN,
        0x23,  # End
        0x24,  # Home
        0x2D,  # Insert
        0x2E,  # Delete
        w.VK_VOLUME_DOWN,
        w.VK_VOLUME_UP,
        w.VK_MEDIA_PLAY_PAUSE,
        w.VK_MEDIA_NEXT,
        w.VK_MEDIA_PREV,
    }
)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_INTEGRITY_LEVEL = 25

_SWAPPED = {
    w.MOUSE_LEFTDOWN: w.MOUSE_RIGHTDOWN,
    w.MOUSE_LEFTUP: w.MOUSE_RIGHTUP,
    w.MOUSE_RIGHTDOWN: w.MOUSE_LEFTDOWN,
    w.MOUSE_RIGHTUP: w.MOUSE_LEFTUP,
}


def set_dpi_awareness() -> bool:
    if SetProcessDpiAwarenessContext(DPI_PER_MONITOR_V2):
        return True
    # Falha quando já foi definido (manifesto ou outra biblioteca); o que importa é o resultado
    return bool(AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(), DPI_PER_MONITOR_V2))


def current_thread_id() -> int:
    return GetCurrentThreadId()


def register_hotkey(key: int) -> int:
    """Registra para a thread atual. Devolve 0 ou o código de erro."""
    # Cria a fila de mensagens da thread: sem ela, um quit_thread() logo em seguida se perderia
    PeekMessageW(byref(MSG()), None, 0, 0, 0)
    if RegisterHotKey(None, HOTKEY_ID, MOD_NOREPEAT, key):
        return 0
    return ctypes.get_last_error() or -1


def unregister_hotkey() -> None:
    UnregisterHotKey(None, HOTKEY_ID)


def wait_hotkey() -> bool:
    """Bloqueia até a tecla ser apertada; ``False`` quando a thread deve terminar."""
    message = MSG()
    while GetMessageW(byref(message), None, 0, 0) > 0:  # 0 = WM_QUIT, -1 = erro
        if message.message == WM_HOTKEY and message.wParam == HOTKEY_ID:
            return True
    return False


def pump() -> None:
    """Atende os ganchos desta thread até ``quit_thread``."""
    message = MSG()
    while GetMessageW(byref(message), None, 0, 0) > 0:
        pass


@contextmanager
def keyboard_hook(on_key: Callable[[int, int, bool, bool], None]) -> Iterator[bool]:
    """Vê cada tecla sem segurá-la: código, posição, apertada, simulada por programa."""

    def seen(code: int, message: int, data: int) -> int:
        if code == 0:
            key = ctypes.cast(data, POINTER(KBDLLHOOKSTRUCT)).contents
            down = message in (WM_KEYDOWN, WM_SYSKEYDOWN)
            try:
                on_key(key.vkCode, key.scanCode, down, bool(key.flags & LLKHF_INJECTED))
            except Exception:
                log.exception("Falha ao ler uma tecla")
        return CallNextHookEx(None, code, message, data)

    PeekMessageW(byref(MSG()), None, 0, 0, 0)  # cria a fila, como em ``register_hotkey``
    callback = HOOKPROC(seen)
    hook = SetWindowsHookExW(WH_KEYBOARD_LL, callback, GetModuleHandleW(None), 0)
    if not hook:
        log.warning("O Windows não deixou ouvir o teclado (erro %d)", ctypes.get_last_error())
    try:
        yield bool(hook)
    finally:
        if hook:
            UnhookWindowsHookEx(hook)


def key_text(key: int, scan: int, held: frozenset[str]) -> tuple[str, bool]:
    """O que a tecla escreve no teclado do programa em foco, e se é um acento à espera."""
    state = (c_uint8 * 256)()
    for name, codes in (("shift", (0x10,)), ("ctrl", (0x11,)), ("alt", (0x12,))):
        for code in codes:
            state[code] = 0x80 if name in held else 0
    state[0x14] = GetKeyState(0x14) & 1  # Caps Lock
    if ("ctrl" in held) != ("alt" in held):  # um atalho, não um texto
        return "", False
    layout = GetKeyboardLayout(GetWindowThreadProcessId(GetForegroundWindow(), None))
    buffer = ctypes.create_unicode_buffer(8)
    # 4 = não mexer no estado do teclado: um acento pela metade continua com a pessoa
    count = ToUnicodeEx(key, scan, state, buffer, len(buffer), 4, layout)
    if count < 0:
        return buffer.value[:1], True
    return "".join(c for c in buffer.value[:count] if c.isprintable()), False


def quit_thread(thread_id: int) -> None:
    PostThreadMessageW(thread_id, WM_QUIT, 0, 0)


def _to_rect(rect: RECT) -> Rect:
    return Rect(rect.left, rect.top, rect.right, rect.bottom)


def _monitor_info(handle: int | None) -> Monitor | None:
    info = MONITORINFOEXW(cbSize=sizeof(MONITORINFOEXW))
    if not handle or not GetMonitorInfoW(handle, byref(info)):
        return None
    name = "".join(map(chr, info.szDevice)).split("\0", 1)[0]
    primary = bool(info.dwFlags & MONITORINFOF_PRIMARY)
    return Monitor(name, _to_rect(info.rcMonitor), _to_rect(info.rcWork), primary)


def _workspace_offset(hwnd: int, rect: Rect) -> tuple[int, int]:
    """WINDOWPLACEMENT conta a partir da área de trabalho, não da tela.

    Só faz diferença com a barra de tarefas em cima ou à esquerda. Janelas de ferramenta usam
    coordenadas de tela.
    """
    if GetWindowLongW(hwnd, GWL_EXSTYLE) & w.WS_EX_TOOLWINDOW:
        return 0, 0
    monitor = _monitor_info(MonitorFromRect(byref(RECT(*rect)), MONITOR_DEFAULTTONEAREST))
    if monitor is None:
        return 0, 0
    return monitor.work.left - monitor.rect.left, monitor.work.top - monitor.rect.top


def _process_integrity(process: int) -> int | None:
    """RID do nível de integridade; ``None`` se o acesso ao token foi negado."""
    token = HANDLE()
    if not OpenProcessToken(process, TOKEN_QUERY, byref(token)):
        return None
    try:
        needed = DWORD()
        GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, None, 0, byref(needed))
        if needed.value < sizeof(TOKEN_MANDATORY_LABEL):
            return None
        # Alinhado a 8 bytes porque começa com um ponteiro
        buffer = (c_size_t * (needed.value // sizeof(c_size_t) + 1))()
        if not GetTokenInformation(token, TOKEN_INTEGRITY_LEVEL, buffer, needed, byref(needed)):
            return None
        sid = ctypes.cast(buffer, POINTER(TOKEN_MANDATORY_LABEL)).contents.Label.Sid
        count = GetSidSubAuthorityCount(sid)[0]
        return GetSidSubAuthority(sid, count - 1)[0]
    finally:
        CloseHandle(token)


class CtypesApi:
    """Implementa ``Win32Api``."""

    def __init__(self) -> None:
        self.own_pid = os.getpid()
        self._own_integrity = _process_integrity(GetCurrentProcess())

    # --- Tela e mouse ---

    def monitors(self) -> list[Monitor]:
        found: list[Monitor] = []

        def visit(handle: int | None, _dc: object, _rect: object, _param: int) -> bool:
            if monitor := _monitor_info(handle):
                found.append(monitor)
            return True

        callback = MONITORENUMPROC(visit)
        EnumDisplayMonitors(None, None, callback, 0)
        return sorted(found, key=lambda m: (not m.primary, m.rect.left, m.rect.top))

    def cursor(self) -> tuple[int, int] | None:
        point = POINT()
        return (point.x, point.y) if GetCursorPos(byref(point)) else None

    def send_input(self, events: Sequence[MouseEvent | KeyEvent]) -> bool:
        # SendInput fala do botão físico; com os botões trocados, "esquerdo" seria o de menu
        swapped = bool(GetSystemMetrics(SM_SWAPBUTTON))
        inputs = (INPUT * len(events))()
        for target, event in zip(inputs, events, strict=True):
            if isinstance(event, KeyEvent):
                flags = 0 if event.down else KEYEVENTF_KEYUP
                if event.char:
                    target.type = INPUT_KEYBOARD
                    target.ki = KEYBDINPUT(0, event.key, flags | KEYEVENTF_UNICODE, 0, 0)
                    continue
                if event.key in EXTENDED_KEYS:
                    flags |= KEYEVENTF_EXTENDEDKEY
                target.type = INPUT_KEYBOARD
                target.ki = KEYBDINPUT(event.key, 0, flags, 0, 0)
                continue
            flags = _SWAPPED.get(event.flags, event.flags) if swapped else event.flags
            target.type = INPUT_MOUSE
            target.mi = MOUSEINPUT(event.dx, event.dy, event.data & 0xFFFFFFFF, flags, 0, 0)
        return SendInput(len(events), inputs, sizeof(INPUT)) == len(events)

    # --- Consulta de janelas ---

    def windows_near(self, x: int, y: int, margin: int) -> list[WindowInfo]:
        found: list[WindowInfo] = []

        def visit(hwnd: int | None, _param: int) -> bool:
            # Uma exceção aqui seria engolida pelo ctypes e interromperia a enumeração
            if hwnd and IsWindowVisible(hwnd) and not IsIconic(hwnd):
                rect = RECT()
                if (
                    GetWindowRect(hwnd, byref(rect))
                    and _to_rect(rect).inflated(margin).contains(x, y)
                    and not self._cloaked(hwnd)
                    and (info := self.window(hwnd))
                ):
                    found.append(info)
            return True

        callback = WNDENUMPROC(visit)
        EnumWindows(callback, 0)
        return found

    def _cloaked(self, hwnd: int) -> bool:
        """Visível para o Win32, mas escondida: outra área de trabalho, app UWP suspenso."""
        value = DWORD()
        result = DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, byref(value), sizeof(value))
        return result == 0 and value.value != 0

    def window(self, hwnd: int) -> WindowInfo | None:
        rect, frame, pid = RECT(), RECT(), DWORD()
        if not IsWindow(hwnd) or not GetWindowRect(hwnd, byref(rect)):
            return None
        GetWindowThreadProcessId(hwnd, byref(pid))
        name = ctypes.create_unicode_buffer(257)
        GetClassNameW(hwnd, name, len(name))
        result = DwmGetWindowAttribute(
            hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, byref(frame), sizeof(frame)
        )
        has_frame = result == 0 and frame.right > frame.left and frame.bottom > frame.top

        placement = WINDOWPLACEMENT(length=sizeof(WINDOWPLACEMENT))
        normal = None
        if GetWindowPlacement(hwnd, byref(placement)):
            normal = _to_rect(placement.rcNormalPosition)
            normal = normal.moved(*_workspace_offset(hwnd, normal))
        return WindowInfo(
            hwnd=hwnd,
            pid=pid.value,
            class_name=name.value,
            rect=_to_rect(rect),
            frame=_to_rect(frame if has_frame else rect),
            style=GetWindowLongW(hwnd, GWL_STYLE) & 0xFFFFFFFF,
            ex_style=GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF,
            enabled=bool(IsWindowEnabled(hwnd)),
            maximized=bool(IsZoomed(hwnd)),
            minimized=bool(IsIconic(hwnd)),
            arranged=bool(IsWindowArranged and IsWindowArranged(hwnd)),
            normal=normal,
            dpi=GetDpiForWindow(hwnd) or 96,
        )

    def hit_test(self, hwnd: int, x: int, y: int) -> int | None:
        target = WindowFromPoint(POINT(x, y))
        if not target or GetAncestor(target, GA_ROOT) != hwnd:
            return None
        hit = self._ask_hit(target, x, y)
        if hit == HTTRANSPARENT and target != hwnd:
            hit = self._ask_hit(hwnd, x, y)
        return hit

    def _ask_hit(self, hwnd: int, x: int, y: int) -> int | None:
        lparam = (y & 0xFFFF) << 16 | (x & 0xFFFF)
        result = c_size_t()
        flags = SMTO_ABORTIFHUNG | SMTO_BLOCK
        if not SendMessageTimeoutW(
            hwnd, WM_NCHITTEST, 0, lparam, flags, HIT_TEST_MS, byref(result)
        ):
            return None
        return c_ssize_t(result.value).value

    def is_hung(self, hwnd: int) -> bool:
        return bool(IsHungAppWindow(hwnd))

    def is_above_us(self, pid: int) -> bool:
        if self._own_integrity is None:
            return False
        process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        try:
            ctypes.set_last_error(0)
            integrity = _process_integrity(process)
            if integrity is None:
                # O token de um processo elevado costuma negar leitura a quem não é
                return ctypes.get_last_error() == ERROR_ACCESS_DENIED
            return integrity > self._own_integrity
        finally:
            CloseHandle(process)

    def foreground(self) -> int:
        return GetForegroundWindow() or 0

    def min_size(self, hwnd: int) -> tuple[int, int]:
        info = MINMAXINFO()
        info.ptMinTrackSize = POINT(
            GetSystemMetrics(SM_CXMINTRACK), GetSystemMetrics(SM_CYMINTRACK)
        )
        info.ptMaxTrackSize = POINT(32767, 32767)
        address, result = ctypes.addressof(info), c_size_t()
        # O Windows copia a estrutura entre os processos, por ser uma mensagem do sistema
        flags = SMTO_ABORTIFHUNG | SMTO_BLOCK
        if not SendMessageTimeoutW(
            hwnd, WM_GETMINMAXINFO, 0, address, flags, HIT_TEST_MS, byref(result)
        ):
            return 0, 0
        return info.ptMinTrackSize.x, info.ptMinTrackSize.y

    # --- Ações sobre janelas ---

    def activate(self, hwnd: int) -> None:
        if GetForegroundWindow() == hwnd:
            return
        # O Windows só deixa trocar o foco quem gerou a última entrada; esta, vazia, basta
        self.send_input([MouseEvent(0)])
        if not SetForegroundWindow(hwnd):
            flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
            SetWindowPos(hwnd, None, 0, 0, 0, 0, flags)  # None = HWND_TOP

    def move_window(self, hwnd: int, x: int, y: int) -> bool:
        # Assíncrono: uma janela lenta não pode segurar a thread dos gestos
        flags = SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
        return bool(SetWindowPos(hwnd, None, x, y, 0, 0, flags))

    def resize_window(self, hwnd: int, rect: Rect) -> bool:
        flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS
        return bool(SetWindowPos(hwnd, None, rect.left, rect.top, rect.width, rect.height, flags))

    def set_placement(
        self, hwnd: int, show: Show, normal: Rect, *, restore_to_maximized: bool = False
    ) -> bool:
        placement = WINDOWPLACEMENT(length=sizeof(WINDOWPLACEMENT))
        if not GetWindowPlacement(hwnd, byref(placement)):
            return False
        dx, dy = _workspace_offset(hwnd, normal)
        placement.flags = WPF_ASYNCWINDOWPLACEMENT
        if restore_to_maximized:
            placement.flags |= WPF_RESTORETOMAXIMIZED
        placement.showCmd = show
        placement.rcNormalPosition = RECT(*normal.moved(-dx, -dy))
        return bool(SetWindowPlacement(hwnd, byref(placement)))

    def post_close(self, hwnd: int) -> bool:
        # O mesmo que o botão fechar: o programa ainda pode perguntar se quer salvar
        return bool(PostMessageW(hwnd, WM_SYSCOMMAND, SC_CLOSE, 0))
