"""Ícone na bandeja: mostrar o painel, ligar/desligar e sair."""

from __future__ import annotations

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QAction, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import theme


def make_icon(active: bool) -> QIcon:
    """Retículo desenhado em código; ligado muda de cor e ganha o ponto central."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 32, size / 32)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.BG))
        painter.drawRoundedRect(QRectF(0, 0, 32, 32), 8, 8)
        pen = QPen(theme.color(theme.ACCENT if active else theme.MUTED), 3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        ring = QRectF(7, 7, 18, 18)
        for start in (15, 105, 195, 285):
            painter.drawArc(ring, start * 16, 60 * 16)
        if active:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawEllipse(QPointF(16, 16), 3.5, 3.5)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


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

    def set_control_enabled(self, enabled: bool) -> None:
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
