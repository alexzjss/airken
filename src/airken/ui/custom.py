"""Personalizar: aparência, conforto, lugares do anel, macros, jogos e uso."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabWidget, QVBoxLayout, QWidget

from airken.config import Config
from airken.mine import Mine

from .comfort import ComfortPage
from .gestures import label
from .look import LookPage
from .macros import MacrosPage
from .progress import ProgressPage
from .ring_editor import RingPage


class CustomPage(QWidget):
    closed = Signal()

    def __init__(self, config: Config, mine: Mine, shell=None) -> None:
        super().__init__()
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        self.back_button = QPushButton("‹  Voltar")
        self.back_button.clicked.connect(self.closed)
        head.addWidget(self.back_button)
        head.addWidget(label("Personalizar", "title"))
        head.addStretch(1)
        column.addLayout(head)
        self.look = LookPage(config)
        self.comfort = ComfortPage(config)
        self.ring = RingPage(mine, shell)
        self.macros = MacrosPage(mine, shell)
        self.progress = ProgressPage(config)
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(lambda _: self._refresh())
        self.tabs.addTab(self.look, "&Aparência")
        self.tabs.addTab(self.comfort, "&Conforto")
        self.tabs.addTab(self.ring, "A&nel")
        self.tabs.addTab(self.macros, "&Macros")
        self.tabs.addTab(self.progress, "&Treino e uso")
        column.addWidget(self.tabs, 1)

    def _refresh(self) -> None:
        if self.tabs.currentWidget() is self.progress:
            self.progress.reload()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh()

    def restyle(self) -> None:
        self.macros.restyle()

    def reload(self) -> None:
        self.look.reload()
        self.comfort.reload()
        self.ring.reload()
