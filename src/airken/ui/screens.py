"""Numeração de monitores igual à de ``desktop.list_monitors``."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication, QScreen


def ordered_screens() -> list[QScreen]:
    """Principal primeiro; os demais por posição.

    A ordem de enumeração do Qt e a do Win32 podem divergir, mas o canto superior esquerdo
    de cada monitor é o mesmo nos dois, com qualquer escala.
    """
    primary = QGuiApplication.primaryScreen()
    others = [screen for screen in QGuiApplication.screens() if screen is not primary]
    others.sort(key=lambda screen: (screen.geometry().x(), screen.geometry().y()))
    return [primary, *others]


def controlled_screen(index: int) -> QScreen:
    screens = ordered_screens()
    return screens[index] if 0 <= index < len(screens) else screens[0]
