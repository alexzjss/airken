"""Ensinar um gesto: três vezes diante da câmera, um nome e o que ele faz."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRectF, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from airken.gestures.own import SHOTS, LessonState, Teacher
from airken.mine import MOST, Mine
from airken.types import HandFrame

from . import holo, icons, theme
from .actions import ActionBox
from .hands import SPAN, draw_points


class HandStage(QWidget):
    """A mão ao vivo dentro de um anel que se completa enquanto a pose fica parada."""

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(300, 300)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.points: np.ndarray | None = None
        self.state = LessonState()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        state, center = self.state, QRectF(self.rect()).center()
        radius = min(self.width(), self.height()) / 2 - 26
        tone = theme.WARN if state.clash else theme.ACCENT
        holo.ticks(painter, center, radius, 6, 72, theme.MUTED, 110)
        holo.ring(painter, center, radius - 12, theme.BORDER, 1.4)
        full = bool(state.shape or state.clash)
        if state.progress or full:
            sweep = 360 if full else 360 * state.progress
            holo.arc(painter, radius - 12, 90, -sweep, tone, 4, center=center)
        side = (radius - 24) * 1.5
        area = QRectF(center.x() - side / 2, center.y() - side / 2, side, side)
        points = np.array(state.points) if state.points else self.points
        if points is not None:
            draw_points(painter, points, area, span=SPAN, tone=tone)
        for index in range(SHOTS):
            x = center.x() + (index - (SHOTS - 1) / 2) * 34
            spot = QRectF(x - 11, self.height() - 26, 22, 22)
            done = index < state.shots
            painter.setPen(holo.pen(theme.ACCENT if done else theme.LINE, 1.6))
            painter.setBrush(theme.color(theme.ACCENT, 40 if done else 0))
            painter.drawEllipse(spot)
            if done:
                icons.paint(painter, "check", spot.adjusted(4, 4, -4, -4), theme.ACCENT)


class TeachView(QWidget):
    finished = Signal()

    def __init__(self, mine: Mine, shell=None) -> None:
        super().__init__()
        self.mine = mine
        self._teacher = Teacher()
        row = QHBoxLayout(self)
        row.setSpacing(28)
        self.stage = HandStage()
        row.addWidget(self.stage, 3)
        side = QVBoxLayout()
        side.setSpacing(12)
        side.addStretch(1)
        self.text = QLabel()
        self.text.setProperty("role", "title")
        self.text.setWordWrap(True)
        side.addWidget(self.text)
        self.help = QLabel()
        self.help.setProperty("role", "muted")
        self.help.setWordWrap(True)
        side.addWidget(self.help)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Nome do gesto")
        self.name.setMaxLength(40)
        self.name.returnPressed.connect(self._save)
        side.addWidget(self.name)
        self.action = ActionBox(mine, shell)
        self.action.setAccessibleName("O que o gesto faz")
        self.action.chosen.connect(lambda _: self._show())
        side.addWidget(self.action)
        buttons = QHBoxLayout()
        self.save_button = QPushButton("Guardar")
        self.save_button.setProperty("tone", "primary")
        self.save_button.clicked.connect(self._save)
        self.again_button = QPushButton("Mostrar de novo")
        self.again_button.clicked.connect(self.start)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.again_button)
        buttons.addStretch(1)
        side.addLayout(buttons)
        side.addStretch(1)
        row.addLayout(side, 2)
        self._show()

    def start(self) -> None:
        self._teacher = Teacher([(g.name, g.shape) for g in self.mine.gestures])
        self.name.clear()
        self.action.set_action("")
        self._show()

    def set_hands(self, frame: HandFrame) -> None:
        if len(self.mine.gestures) < MOST:
            self._teacher.update(frame)
        self.stage.points = None
        if len(frame.hands) == 1:
            flat = np.asarray(frame.hands[0].points, dtype=float)[:, :2] * (frame.aspect, 1.0)
            size = float(np.linalg.norm(flat[[5, 9, 17]] - flat[0], axis=1).mean())
            if size > 1e-3:
                flat = flat * (0.09 / size)  # palma de 9 cm, a qualquer distância
                self.stage.points = flat - (flat.min(axis=0) + flat.max(axis=0)) / 2
        self._show()

    def _show(self) -> None:
        state = self._teacher.state
        full = len(self.mine.gestures) >= MOST
        ready = bool(state.shape)
        self.stage.state = state
        self.stage.update()
        self.text.setText("Apague um gesto antes de ensinar outro" if full else state.text)
        if ready:
            text = "Dê um nome e escolha o que ele faz."
        elif state.clash:
            text = "O airken trocaria um pelo outro. Tente uma pose com os dedos bem diferentes."
        else:
            text = "São três vezes. Use uma pose que você não faça sem querer."
        self.help.setText(text)
        self.name.setVisible(ready)
        self.action.setVisible(ready)
        self.save_button.setVisible(ready)
        self.save_button.setEnabled(bool(self.action.action))
        self.again_button.setVisible(ready or bool(state.clash))

    def _save(self) -> None:
        state = self._teacher.state
        if state.shape and self.action.action:
            name = self.name.text() or f"Gesto {len(self.mine.gestures) + 1}"
            self.mine.add(name, state.shape, state.points, self.action.action)
            self.finished.emit()
