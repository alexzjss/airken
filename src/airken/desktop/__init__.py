"""Backend do sistema: ponteiro, janelas e atalho de emergência."""

from __future__ import annotations

import logging
import sys

from airken.config import DesktopConfig
from airken.desktop.api import Monitor, Rect
from airken.desktop.hotkey import EmergencyHotkey
from airken.types import Command, Desktop, GrabMove, MoveTo, Resize, Scroll, Zoom

__all__ = [
    "EmergencyHotkey",
    "Monitor",
    "NullDesktop",
    "Rect",
    "create_desktop",
    "cursor_position",
    "list_monitors",
    "set_dpi_awareness",
]

log = logging.getLogger(__name__)


class NullDesktop:
    """Só registra os comandos: permite rodar e depurar o resto fora do Windows."""

    def execute(self, command: Command) -> None:
        # Os contínuos, dezenas por segundo, esconderiam o que interessa
        if not isinstance(command, MoveTo | GrabMove | Scroll | Zoom | Resize):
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


def cursor_position(config: DesktopConfig) -> tuple[float, float] | None:
    """Onde está o ponteiro real, de 0 a 1 no monitor controlado.

    ``None`` se ele está em outro monitor, inacessível (tela de bloqueio, UAC) ou fora do Windows.
    """
    if sys.platform != "win32":
        return None
    try:
        from airken.desktop.controller import from_pixel
        from airken.desktop.win32 import CtypesApi

        api = CtypesApi()
        monitors, point = api.monitors(), api.cursor()
        if not monitors or point is None:
            return None
        index = config.monitor if 0 <= config.monitor < len(monitors) else 0
        return from_pixel(monitors[index].rect, *point)
    except Exception:
        log.warning("Não foi possível ler a posição do ponteiro", exc_info=True)
        return None
