"""Ícone na bandeja: mostrar o painel, ligar/desligar e sair."""

from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QIcon, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import holo, theme


def make_icon(active: bool) -> QIcon:
    """O símbolo, desenhado em código; ligado acende e ganha o ponto central."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 256):
        icon.addPixmap(QPixmap.fromImage(tile(size, active)))
    return icon


def tile(size: int, on: bool = True, round_corners: bool = True) -> QImage:
    """O ícone em um azulejo escuro. Pequeno, perde as marcas para continuar legível."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    back = QLinearGradient(0, 0, 0, size)
    back.setColorAt(0, theme.color(theme.TOP))
    back.setColorAt(1, theme.color(theme.BG))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(back)
    corner = size * 0.23 if round_corners else 0
    painter.drawRoundedRect(QRectF(0, 0, size, size), corner, corner)
    small = size < 64
    center = QPointF(size / 2, size / 2)
    holo.symbol(painter, center, size * (0.44 if small else 0.37), on=on, plain=small)
    painter.end()
    return image


class Tray(QObject):
    show_requested = Signal()
    toggle_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.icon = QSystemTrayIcon(self)
        self.menu = QMenu()
        self.menu.setStyleSheet(
            f"QMenu {{ background: {theme.RAISED}; color: {theme.TEXT};"
            f" border: 1px solid {theme.BORDER}; padding: 4px; }}"
            f"QMenu::item {{ padding: 6px 22px; }}"
            f"QMenu::item:selected {{ background: {theme.BORDER}; }}"
        )
        self._on = False
        self.show_action = QAction("Mostrar painel", self.menu)
        self.toggle_action = QAction("Ligar controle", self.menu)
        self.quit_action = QAction("Sair", self.menu)
        self.show_action.triggered.connect(self.show_requested)
        self.toggle_action.triggered.connect(self.toggle_requested)
        self.quit_action.triggered.connect(self.quit_requested)
        self.menu.addActions([self.show_action, self.toggle_action])
        self.menu.addSeparator()
        self.menu.addAction(self.quit_action)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._activated)
        self.set_control_enabled(False)

    def restyle(self) -> None:
        self.set_control_enabled(self._on)

    def set_control_enabled(self, enabled: bool) -> None:
        self._on = enabled
        self.icon.setIcon(make_icon(enabled))
        self.icon.setToolTip(f"airken — controle {'ligado' if enabled else 'desligado'}")
        self.toggle_action.setText("Desligar controle" if enabled else "Ligar controle")

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()
