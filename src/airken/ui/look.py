"""Aparência: cor, tamanho, vidro e animação, com a prévia mudando junto."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QColorDialog,
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from airken.config import Config, LookConfig
from airken.stage import menus
from airken.types import Context, StageView

from . import holo, theme
from .gestures import label
from .ring import Ring, text_in

MOTIONS = (
    ("Completa: rastros, riscos e deslizes", "full"),
    ("Calma: sem rastros nem riscos", "calm"),
    ("Nenhuma: tudo aparece na hora", "none"),
)
SAMPLES = (0, 2, 5)  # opções que a prévia escolhe, uma por vez
SAMPLE_SECONDS = 1.6


class Swatch(QAbstractButton):
    def __init__(self, name: str, accent: str) -> None:
        super().__init__()
        self.accent = accent
        self.setCheckable(True)
        self.setFixedSize(38, 38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(name)
        self.setToolTip(name)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(self.rect().center()) + QPointF(0.5, 0.5)
        tone = theme.accent_of(self.accent)
        if self.isChecked() or self.hasFocus():
            painter.setPen(holo.pen(theme.TEXT, 2, 255 if self.isChecked() else 120))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, 17, 17)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tone))
        painter.drawEllipse(center, 12, 12)


class Preview(QWidget):
    """O anel e um aviso sobre um fundo qualquer, do jeito que aparecem na tela."""

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 300)
        self.setAccessibleName("Prévia da aparência")
        self._ring = Ring()
        self._options = menus.action_menu(Context())
        self._timer = QTimer(self)
        self._timer.setInterval(int(SAMPLE_SECONDS * 1000))
        self._timer.timeout.connect(self.update)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._timer.stop()

    def sizeHint(self) -> QSize:
        return QSize(460, 460)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect())
        back = QLinearGradient(area.topLeft(), area.bottomRight())
        back.setColorAt(0, QColor("#35586e"))
        back.setColorAt(1, QColor("#1b2b38"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(back)
        painter.drawRoundedRect(area, 12, 12)
        page = area.adjusted(area.width() * 0.10, area.height() * 0.16,
                             -area.width() * 0.10, -area.height() * 0.10)  # fmt: skip
        painter.setBrush(QColor("#e9edf0"))
        painter.drawRoundedRect(page, 8, 8)
        painter.setBrush(QColor("#c3cdd4"))
        for n in range(9):  # uma página clara: é onde a transparência mais aparece
            width = page.width() * (0.86 if n % 3 else 0.6)
            line = QRectF(page.left() + 24, page.top() + 24 + n * page.height() / 9.6, width, 8)
            painter.drawRoundedRect(line, 4, 4)
        # Na escala de uma tela em que este espaço mostrasse uns 60% da altura
        screen = min(area.height(), area.width()) / 0.62
        size = theme.SCALE
        chosen = SAMPLES[int(time.perf_counter() / SAMPLE_SECONDS) % len(SAMPLES)]
        view = StageView("ring", "Ações", (0.5, 0.5), self._options, chosen, sticky=True)
        center = area.center() + QPointF(0, area.height() * 0.05)
        self._ring.paint(painter, view, center, screen * size, 0.8 * size)
        pill = QRectF(0, 0, 176 * size, 30 * size)
        pill.moveCenter(QPointF(center.x(), 12 + 16 * size))
        holo.glass(painter, pill, radius=pill.height() / 2, alpha=234)
        text_in(painter, pill, "Copiado para a bandeja", 13 * size, theme.TEXT)


class LookPage(QWidget):
    changed = Signal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(24)
        side = QVBoxLayout()
        side.setSpacing(6)
        side.addWidget(self._heading("Cor de destaque"))
        colours = QHBoxLayout()
        colours.setSpacing(4)
        self.swatches = [Swatch(name, key) for key, (name, _) in theme.ACCENTS.items()]
        self.custom = Swatch("A sua cor", "")
        self.swatches.append(self.custom)
        for swatch in self.swatches:
            swatch.clicked.connect(lambda _, s=swatch: self._on_colour(s.accent))
            colours.addWidget(swatch)
        colours.addStretch(1)
        side.addLayout(colours)
        self.other = QPushButton("Outra cor…")
        self.other.clicked.connect(self._pick)
        side.addWidget(self.other, 0, Qt.AlignmentFlag.AlignLeft)
        side.addSpacing(16)
        self.size = self._slider(side, "Tamanho dos menus e avisos", (80, 150), "size")
        self.glass = self._slider(side, "Quanto o fundo cobre", (50, 100), "glass")
        side.addWidget(self._heading("Animação"))
        self.motion = QComboBox()
        self.motion.setAccessibleName("Animação")
        for text, value in MOTIONS:
            self.motion.addItem(text, value)
        self.motion.activated.connect(self._on_motion)
        side.addWidget(self.motion)
        side.addSpacing(16)
        self.reset = QPushButton("Voltar ao original")
        self.reset.clicked.connect(self._on_reset)
        side.addWidget(self.reset, 0, Qt.AlignmentFlag.AlignLeft)
        side.addStretch(1)
        holder = QWidget()
        holder.setLayout(side)
        holder.setFixedWidth(360)
        row.addWidget(holder)
        self.preview = Preview()
        row.addWidget(self.preview, 1)
        self.reload()

    @staticmethod
    def _heading(text: str):
        found = label(text)
        found.setFont(theme.font(13, QFont.Weight.DemiBold))
        found.setStyleSheet("font-weight: 600;")
        return found

    def _slider(self, column: QVBoxLayout, title: str, span: tuple[int, int], name: str):
        head = QHBoxLayout()
        head.addWidget(self._heading(title), 1)
        value = label("", "muted")
        head.addWidget(value)
        column.addLayout(head)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(*span)
        slider.setSingleStep(5)
        slider.setPageStep(10)
        slider.setAccessibleName(title)
        slider.valueChanged.connect(lambda at: value.setText(f"{at}%"))
        slider.valueChanged.connect(lambda at: self._set(name, at / 100))
        column.addWidget(slider)
        column.addSpacing(16)
        return slider

    def reload(self) -> None:
        look = self.config.look
        for control, value in ((self.size, look.size), (self.glass, look.glass)):
            self._loading = True
            control.setValue(round(value * 100))
            control.valueChanged.emit(control.value())
        self._loading = False
        self.motion.setCurrentIndex(max(self.motion.findData(look.motion), 0))
        own = look.accent not in theme.ACCENTS
        self.custom.setVisible(own)
        if own:
            self.custom.accent = look.accent
        for swatch in self.swatches:
            swatch.setChecked(swatch.accent == look.accent)
            swatch.update()

    def _set(self, name: str, value: object) -> None:
        if self._loading:
            return
        setattr(self.config.look, name, value)
        self.changed.emit()
        self.preview.update()

    _loading = True

    def _on_colour(self, accent: str) -> None:
        self._set("accent", accent)
        self.reload()

    def _pick(self) -> None:
        colour = QColorDialog.getColor(
            QColor(theme.ACCENT), self.window(), "Escolha a cor de destaque"
        )
        if colour.isValid():
            self._on_colour(colour.name())

    def _on_motion(self) -> None:
        self._set("motion", self.motion.currentData())

    def _on_reset(self) -> None:
        self.config.look = LookConfig()
        self.reload()
        self._set("motion", "full")
