"""Personalizar: aparência, conforto, lugares do anel e macros."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QTabWidget, QVBoxLayout, QWidget

from airken.config import Config
from airken.mine import Mine

from .comfort import ComfortPage
from .gestures import label
from .look import LookPage
from .macros import MacrosPage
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
        self.tabs = QTabWidget()
        self.tabs.addTab(self.look, "&Aparência")
        self.tabs.addTab(self.comfort, "&Conforto")
        self.tabs.addTab(self.ring, "A&nel")
        self.tabs.addTab(self.macros, "&Macros")
        column.addWidget(self.tabs, 1)

    def restyle(self) -> None:
        self.macros.restyle()

    def reload(self) -> None:
        self.look.reload()
        self.comfort.reload()
        self.ring.reload()
