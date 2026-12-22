"""Faixa que avisa da versão nova, mostra o que mudou e instala."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

NOTES_HEIGHT = 220


class UpdateBar(QFrame):
    accepted = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "training")
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 8, 8, 8)
        row = QHBoxLayout()
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.notes_button = QPushButton("O que mudou")
        self.notes_button.setCheckable(True)
        self.accept_button = QPushButton("Atualizar")
        self.accept_button.setProperty("tone", "primary")
        self.later_button = QPushButton("Depois")
        row.addWidget(self.title, 1)
        for button in (self.notes_button, self.accept_button, self.later_button):
            row.addWidget(button)
        column.addLayout(row)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setTextFormat(Qt.TextFormat.MarkdownText)
        self.notes.setOpenExternalLinks(False)
        self.notes.setMaximumHeight(NOTES_HEIGHT)
        self.notes.hide()
        column.addWidget(self.notes)
        self.notes_button.toggled.connect(self.notes.setVisible)
        self.accept_button.clicked.connect(self._accept)
        self.later_button.clicked.connect(self.hide)
        self.hide()

    def show_release(self, version: str, notes: str) -> None:
        self.title.setText(f"O airken {version} está pronto. Leva um minuto e ele abre de novo.")
        self.notes.setText(notes)
        self.notes_button.setVisible(bool(notes))
        self._working(False)
        self.show()

    def set_status(self, text: str) -> None:
        self.title.setText(text)

    def fail(self, text: str) -> None:
        self.title.setText(text)
        self._working(False)

    def _accept(self) -> None:
        self._working(True)
        self.accepted.emit()

    def _working(self, on: bool) -> None:
        self.accept_button.setEnabled(not on)
        self.later_button.setEnabled(not on)
