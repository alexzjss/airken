"""O que o airken mudou sozinho, em frases, com como desfazer."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class LearntList(QWidget):
    undone = Signal(str)
    again = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._shown: tuple = ()
        self.buttons: dict[str, QPushButton] = {}
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(0, 0, 0, 0)
        self._column.setSpacing(4)
        self._rows = QVBoxLayout()
        self._rows.setSpacing(4)
        self._column.addLayout(self._rows)
        self.again_button = QPushButton("Voltar a aprender o que desfiz")
        self.again_button.clicked.connect(self.again)
        self.again_button.hide()
        self._column.addWidget(self.again_button)
        self.hide()

    def set_changes(self, changes: list[tuple[str, str]], fixed: bool) -> None:
        if (shown := (tuple(changes), fixed)) == self._shown:
            return
        self._shown, self.buttons = shown, {}
        while item := self._rows.takeAt(0):
            item.widget().hide()
            item.widget().deleteLater()
        for part, text in changes:
            line = QFrame()
            line.setProperty("role", "tip")
            row = QHBoxLayout(line)
            row.setContentsMargins(10, 6, 6, 6)
            label = QLabel(text)
            label.setWordWrap(True)
            label.setStyleSheet("font-size: 12px;")
            row.addWidget(label, 1)
            button = QPushButton("Desfazer")
            button.setStyleSheet("padding: 3px 8px; font-size: 11px;")
            button.setAccessibleName(f"Desfazer: {text}")
            button.clicked.connect(lambda _, p=part: self.undone.emit(p))
            row.addWidget(button)
            self._rows.addWidget(line)
            self.buttons[part] = button
        self.again_button.setVisible(fixed)
        self.setVisible(bool(changes) or fixed)
