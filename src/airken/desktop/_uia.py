"""Leitor da UI Automation via comtypes. Importável apenas no Windows.

Criar, usar e fechar sempre na mesma thread. Só pede retângulo, tipo e estado: as propriedades
de nome, valor e texto não aparecem aqui de propósito.
"""

from __future__ import annotations

import gc
import logging
import os
import sys
from ctypes import byref, create_unicode_buffer
from ctypes.wintypes import POINT as POINT_ARG
from functools import reduce
from typing import Any

from airken.desktop import win32 as win
from airken.desktop._structs import POINT, RECT
from airken.desktop.api import Rect
from airken.desktop.targets import AppTimeout, Found, Window

log = logging.getLogger(__name__)

RECT_ID = 30001
PROCESS_ID = 30002
TYPE_ID = 30003
FOCUSABLE_ID = 30009
ENABLED_ID = 30010
OFFSCREEN_ID = 30022
INVOKE_ID = 30031
SELECTABLE_ID = 30036

CLICKABLE = {
    50000: "button",
    50002: "checkbox",
    50003: "combobox",
    50004: "edit",
    50005: "link",
    50011: "menuitem",
    50013: "radio",
    50015: "slider",
    50016: "spinner",
    50019: "tab",
    50027: "thumb",
    50031: "splitbutton",
}
# Num navegador, qualquer <li> é ListItem: só vale se der para focar, selecionar ou acionar
IF_INTERACTIVE = {50007: "listitem", 50024: "treeitem", 50029: "dataitem", 50035: "header"}
IF_INVOKABLE = {50006: "image", 50025: "custom", 50026: "group"}
KINDS = CLICKABLE | IF_INTERACTIVE | IF_INVOKABLE

TIMEOUT_MS = 200
MAX_SCANNED = 800
MTA = 0  # COINIT_MULTITHREADED
FULL, CACHE_ONLY = 1, 0  # AutomationElementMode
ELEMENT, DESCENDANTS = 1, 4  # TreeScope
UIA_E_TIMEOUT = -2146233083  # 0x80131505
RPC_E_TIMEOUT = -2147417825  # 0x8001011F
UIA_E_ELEMENTNOTAVAILABLE = -2147220991  # 0x80040201


def _import_comtypes() -> Any:
    """O comtypes inicia a COM da thread que o importa, e o padrão dele é STA."""
    had = hasattr(sys, "coinit_flags")
    before = getattr(sys, "coinit_flags", None)
    sys.coinit_flags = MTA
    try:
        import comtypes
        import comtypes.client
    finally:
        if had:
            sys.coinit_flags = before
        else:
            del sys.coinit_flags
    return comtypes


class UiaReader:
    def __init__(self) -> None:
        self._comtypes = comtypes = _import_comtypes()
        comtypes.CoInitializeEx(MTA)
        self._own_pid = os.getpid()
        self._known_errors = {UIA_E_ELEMENTNOTAVAILABLE}
        try:
            self._connect(comtypes)
        except BaseException:
            self.close()
            raise

    def _connect(self, comtypes: Any) -> None:
        path = os.path.join(
            os.environ.get("SystemRoot", r"C:\Windows"), "System32", "UIAutomationCore.dll"
        )
        module = comtypes.client.GetModule(path)
        # IUIAutomation2 (Windows 8+) é quem tem prazos; o padrão seria de 2 e 20 segundos
        uia = comtypes.client.CreateObject(module.CUIAutomation8, interface=module.IUIAutomation2)
        uia.ConnectionTimeout = TIMEOUT_MS
        uia.TransactionTimeout = TIMEOUT_MS
        uia.AutoSetFocus = False
        self._uia = uia

        def is_(prop: int, value: Any) -> Any:
            return uia.CreatePropertyCondition(prop, value)

        def any_of(conditions: list[Any]) -> Any:
            return reduce(uia.CreateOrCondition, conditions)

        invokable = is_(INVOKE_ID, True)
        interactive = any_of([is_(FOCUSABLE_ID, True), is_(SELECTABLE_ID, True), invokable])
        clickable = any_of(
            [
                *(is_(TYPE_ID, kind) for kind in CLICKABLE),
                uia.CreateAndCondition(
                    any_of([is_(TYPE_ID, kind) for kind in IF_INTERACTIVE]), interactive
                ),
                uia.CreateAndCondition(
                    any_of([is_(TYPE_ID, kind) for kind in IF_INVOKABLE]), invokable
                ),
            ]
        )
        clickable = uia.CreateAndCondition(is_(ENABLED_ID, True), clickable)
        self._in_window = uia.CreateAndCondition(is_(OFFSCREEN_ID, False), clickable)
        self._climber = uia.CreateTreeWalker(clickable)

        def request(mode: int, *props: int) -> Any:
            cache = uia.CreateCacheRequest()
            for prop in props:
                cache.AddProperty(prop)
            cache.TreeScope = ELEMENT
            cache.AutomationElementMode = mode
            return cache

        self._scan_request = request(CACHE_ONLY, RECT_ID, TYPE_ID)
        self._probe_request = request(FULL, RECT_ID, TYPE_ID, ENABLED_ID, PROCESS_ID)
        self._point = POINT_ARG

    def close(self) -> None:
        # Os ponteiros precisam morrer antes da COM desta thread
        for name in ("_climber", "_in_window", "_scan_request", "_probe_request", "_uia"):
            self.__dict__.pop(name, None)
        gc.collect()
        self._comtypes.CoUninitialize()

    # --- Janelas ---

    def hwnd_at(self, x: int, y: int) -> int:
        # Já ignora sobreposições que deixam o clique passar, como a nossa
        hwnd = win.WindowFromPoint(POINT(x, y))
        root = win.GetAncestor(hwnd, win.GA_ROOT) if hwnd else None
        if not root:
            return 0
        pid = win.DWORD()
        win.GetWindowThreadProcessId(root, byref(pid))
        return 0 if pid.value == self._own_pid or win.IsHungAppWindow(root) else root

    def window(self, hwnd: int) -> Window | None:
        rect = RECT()
        if not win.GetWindowRect(hwnd, byref(rect)):
            return None
        name = create_unicode_buffer(257)
        win.GetClassNameW(hwnd, name, len(name))
        box = Rect(rect.left, rect.top, rect.right, rect.bottom)
        return Window(hwnd, name.value, box, win.GetDpiForWindow(hwnd) or 96)

    # --- Elementos ---

    def scan(self, hwnd: int) -> list[Found]:
        def read() -> list[Found]:
            root = self._uia.ElementFromHandle(hwnd)
            found = root.FindAllBuildCache(DESCENDANTS, self._in_window, self._scan_request)
            if not found:
                return []
            count = min(found.Length, MAX_SCANNED)
            return [self._found(found.GetElement(index)) for index in range(count)]

        return self._guard(read) or []

    def probe(self, x: int, y: int) -> Found | None:
        def read() -> Found | None:
            request = self._probe_request
            element = self._uia.ElementFromPointBuildCache(self._point(x, y), request)
            if not element or element.CachedProcessId == self._own_pid:
                return None
            if element.CachedControlType not in CLICKABLE or not element.CachedIsEnabled:
                element = self._climber.NormalizeElementBuildCache(element, request)
            return self._found(element) if element else None

        return self._guard(read)

    def _guard(self, read: Any) -> Any:
        """Elementos somem o tempo todo; só a falta de resposta interessa a quem chama."""
        try:
            return read()
        except self._comtypes.COMError as error:
            if error.hresult in (UIA_E_TIMEOUT, RPC_E_TIMEOUT):
                raise AppTimeout from None
            if error.hresult not in self._known_errors:
                self._known_errors.add(error.hresult)
                log.info("A UIA recusou uma leitura (0x%08X)", error.hresult & 0xFFFFFFFF)
            return None
        except ValueError:  # ponteiro nulo: nenhum elemento atende
            return None

    @staticmethod
    def _found(element: Any) -> Found:
        rect = element.CachedBoundingRectangle
        kind = KINDS.get(element.CachedControlType, "")
        return Found(Rect(rect.left, rect.top, rect.right, rect.bottom), kind)
