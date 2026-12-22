"""Backend do sistema: ponteiro, janelas e atalho de emergência."""

from __future__ import annotations

import logging
import sys

from airken.config import DesktopConfig
from airken.desktop.api import Monitor, Rect
from airken.desktop.hotkey import EmergencyHotkey
from airken.types import Command, Desktop, MoveTo

__all__ = [
    "EmergencyHotkey",
    "Monitor",
    "NullDesktop",
    "Rect",
    "create_desktop",
    "list_monitors",
    "set_dpi_awareness",
]

log = logging.getLogger(__name__)


class NullDesktop:
    """Só registra os comandos: permite rodar e depurar o resto fora do Windows."""

    def execute(self, command: Command) -> None:
        if not isinstance(command, MoveTo):  # 60 por segundo esconderiam o que interessa
            log.info("%s", command)

    def release_all(self) -> None:
        log.debug("release_all")

    def close(self) -> None:
        log.debug("close")


def create_desktop(config: DesktopConfig) -> Desktop:
    if sys.platform != "win32":
        return NullDesktop()
    from airken.desktop.controller import DesktopController
    from airken.desktop.win32 import CtypesApi

    return DesktopController(CtypesApi(), config)


def set_dpi_awareness() -> bool:
    """Pede pixels físicos por monitor (v2). Chamar antes de criar o QApplication.

    Devolve se o processo está de fato nesse modo, mesmo que outro código já o tenha definido.
    """
    if sys.platform != "win32":
        return False
    from airken.desktop import win32

    if win32.set_dpi_awareness():
        return True
    log.warning("DPI por monitor indisponível; o cursor pode errar em telas com escala")
    return False


def list_monitors() -> list[Monitor]:
    """Na ordem de ``DesktopConfig.monitor`` (0 = principal). Vazia fora do Windows."""
    if sys.platform != "win32":
        return []
    from airken.desktop.win32 import CtypesApi

    return CtypesApi().monitors()
