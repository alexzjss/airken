"""Página com vídeo: a prévia e, conforme o formato do vídeo, o painel ao lado ou abaixo.

Celular em pé ou deitado valem igual, inclusive girando no meio do uso: empilhar tudo
embaixo de um vídeo alto o deixaria minúsculo, então ali os controles vão para o lado.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .training import TrainingView
from .widgets import PreviewView

GAP = 12
DOCK_MIN = 236
DOCK_MAX = 400
TRAINING_MIN = 500
TRAINING_MAX = 760
PRIVACY = "Guarda só os pontos do corpo, os gestos e onde clicou. Nenhuma imagem é gravada."


def _label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    label = QLabel(text)
    if role:
        label.setProperty("role", role)
    label.setWordWrap(wrap)
    return label


def _clock(seconds: float) -> str:
    minutes, secs = divmod(int(max(seconds, 0)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes:02}:{secs:02}"


def _count(value: int, one: str, many: str) -> str:
    return f"{value:,} {one if value == 1 else many}".replace(",", ".")


class Dot(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(14, 14)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.RECORD))
        painter.drawEllipse(QPointF(7, 7), 6, 6)


class RecordBox(QWidget):
    """Gravar sessão: parado, gravando ou recém-salvo."""

    record_toggled = Signal(bool)
    mark_requested = Signal()
    open_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.active = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        # Uma faixa só: o último arquivo salvo toma o lugar do aviso de privacidade, para o
        # bloco não crescer e espremer a prévia.
        self.idle = QWidget()
        self.idle_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.idle)
        self.idle_layout.setContentsMargins(0, 0, 0, 0)
        self.start_button = QPushButton("Gra&var sessão")
        self.start_button.setAccessibleDescription(PRIVACY)
        self.start_button.clicked.connect(lambda: self.record_toggled.emit(True))
        self.idle_layout.addWidget(self.start_button)
        self.note = _label(PRIVACY, "muted", wrap=True)
        self.note.setStyleSheet("font-size: 12px;")
        self.idle_layout.addWidget(self.note, 1)
        self.saved_label = _label()
        self.saved_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.saved_label.setStyleSheet("font-size: 12px;")
        self.idle_layout.addWidget(self.saved_label, 1)
        self.open_button = QPushButton("A&brir pasta")
        self.open_button.clicked.connect(self.open_requested)
        self.idle_layout.addWidget(self.open_button)
        self.saved_label.hide()
        self.open_button.hide()
        outer.addWidget(self.idle)

        self.running = QFrame()
        self.running.setProperty("role", "recording")
        self.running_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.running)
        self.running_layout.setContentsMargins(10, 8, 8, 8)
        self.running_layout.setSpacing(8)
        info = QHBoxLayout()
        info.setSpacing(8)
        info.addWidget(Dot(), 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.time_label = _label()
        self.time_label.setStyleSheet("font-size: 17px; font-weight: 700;")
        self.count_label = _label("", "muted")
        self.count_label.setStyleSheet("font-size: 12px;")
        text.addWidget(self.time_label)
        text.addWidget(self.count_label)
        info.addLayout(text, 1)
        self.running_layout.addLayout(info, 1)
        self.mark_button = QPushButton()
        self.mark_button.clicked.connect(self.mark_requested)
        self.stop_button = QPushButton("&Parar")
        self.stop_button.clicked.connect(lambda: self.record_toggled.emit(False))
        self.running_layout.addWidget(self.mark_button)
        self.running_layout.addWidget(self.stop_button)
        outer.addWidget(self.running)
        self.running.hide()
        self.set_mark_hotkey(False, "F9")

    def set_recording(self, active: bool, seconds: float, frames: int, marks: int) -> None:
        if active and not self.active:
            self.set_saved("")
        self.active = active
        self.running.setVisible(active)
        self.idle.setVisible(not active)
        self.time_label.setText(f"Gravando {_clock(seconds)}")
        counts = (_count(frames, "quadro", "quadros"), _count(marks, "marca", "marcas"))
        self.count_label.setText(" · ".join(counts))
        self.running.setAccessibleName(f"{self.time_label.text()}, {self.count_label.text()}")

    def set_saved(self, path: str) -> None:
        # Só o nome: o caminho inteiro do AppData não cabe e não diz nada a quem lê.
        name = Path(path.replace("\\", "/")).name
        self.saved_label.setText(f"Sessão salva:\n{name}" if path else "")
        self.saved_label.setToolTip(path)
        self.saved_label.setVisible(bool(path))
        self.open_button.setVisible(bool(path))
        self.note.setVisible(not path)

    def set_mark_hotkey(self, available: bool, key: str) -> None:
        self.mark_button.setText(f"&Marcar problema ({key})" if available else "&Marcar problema")
        self.mark_button.setToolTip(
            f"{key} funciona mesmo com outra janela na frente"
            if available
            else f"{key} não pôde ser registrado; use este botão"
        )

    def set_horizontal(self, horizontal: bool) -> None:
        direction = (
            QBoxLayout.Direction.LeftToRight if horizontal else QBoxLayout.Direction.TopToBottom
        )
        self.idle_layout.setDirection(direction)
        self.running_layout.setDirection(direction)
        self.idle_layout.setSpacing(12 if horizontal else 6)


class Dock(QWidget):
    """Treino, latência, gravação, aviso da câmera e números."""

    def __init__(self, stats: list[tuple[str, str]]) -> None:
        super().__init__()
        self.wide: bool | None = None
        self.column = QVBoxLayout(self)
        self.column.setContentsMargins(0, 0, 0, 0)
        self.column.setSpacing(8)

        self.buttons = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.buttons.setSpacing(8)
        self.train_button = QPushButton("&Treinar meus gestos")
        self.latency_button = QPushButton("Testar &latência")
        for button in (self.train_button, self.latency_button):
            button.setMinimumHeight(38)
            self.buttons.addWidget(button, 1)

        self.record = RecordBox()
        self.hint = _label("", "hint", wrap=True)
        self.hint.hide()
        self.latency_label = _label("", "muted", wrap=True)
        self.latency_label.hide()

        self.stats = QWidget()
        self.grid = QGridLayout(self.stats)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setVerticalSpacing(8)
        self.tiles: list[QWidget] = []
        self.values: dict[str, QLabel] = {}
        for key, title in stats:
            tile = QWidget()
            box = QVBoxLayout(tile)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(0)
            box.addWidget(_label(title, "section"))
            value = _label("—", "value")
            value.setAccessibleName(title.capitalize())
            box.addWidget(value)
            self.values[key] = value
            self.tiles.append(tile)
        self.set_wide(False)

    def set_wide(self, wide: bool) -> None:
        """Ao lado do vídeo: ações no alto, números no pé. Abaixo: tudo em faixas."""
        if wide == self.wide:
            return
        self.wide = wide
        while self.column.count():
            self.column.takeAt(0)
        while self.grid.count():
            self.grid.takeAt(0)
        columns = 4 if wide else 2
        for index, tile in enumerate(self.tiles):
            self.grid.addWidget(tile, index // columns, index % columns)
        direction = QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom
        self.buttons.setDirection(direction)
        self.record.set_horizontal(wide)
        if wide:
            self.column.addWidget(self.stats)
        self.column.addLayout(self.buttons)
        for widget in (self.record, self.hint, self.latency_label):
            self.column.addWidget(widget)
        if not wide:
            self.column.addStretch(1)
            self.column.addWidget(self.stats)


class LivePage(QWidget):
    def __init__(self, stats: list[tuple[str, str]]) -> None:
        super().__init__()
        self.preview = PreviewView()
        self.dock = Dock(stats)
        self.training = TrainingView()
        for child in (self.preview, self.dock, self.training):
            child.setParent(self)
        self.training.hide()
        self.training_shown = False
        self.preview.aspect_changed.connect(self.relayout)
        self.setMinimumSize(520, 380)

    def refresh(self) -> None:
        """Depois de mudar o conteúdo do painel: o Qt só avisaria num ciclo seguinte, e o
        quadro intermediário sairia com os blocos espremidos."""
        for widget in (self.dock.record, self.dock):
            widget.layout().invalidate()
            widget.layout().activate()
        self.relayout()
        self.dock.layout().activate()

    def show_training(self, shown: bool) -> None:
        self.training_shown = shown
        self.training.setVisible(shown)
        self.dock.setVisible(not shown)
        self.relayout()

    def relayout(self) -> None:
        """Posiciona na hora (antes da próxima pintura): girar o celular não pisca."""
        width, height = self.width(), self.height()
        aspect = self.preview.aspect
        if self.training_shown:
            # O treino manda: a prévia só precisa mostrar se a mão está sendo vista.
            limit = min(width - GAP - TRAINING_MIN, width * 0.45)
            preview_w = max(min(height * aspect, limit), 120)
            preview_h = min(preview_w / aspect, height)
            side = min(width - preview_w - GAP, TRAINING_MAX)
            left = (width - preview_w - GAP - side) / 2
            self._place(self.preview, left, (height - preview_h) / 2, preview_w, preview_h)
            self._place(self.training, left + preview_w + GAP, 0, side, height)
        elif aspect < 1:
            self.dock.set_wide(False)
            preview_w = min(height * aspect, width - GAP - DOCK_MIN)
            side = min(width - preview_w - GAP, DOCK_MAX)
            left = (width - preview_w - GAP - side) / 2
            self._place(self.preview, left, 0, preview_w, height)
            self._place(self.dock, left + preview_w + GAP, 0, side, height)
        else:
            self.dock.set_wide(True)
            layout = self.dock.layout()
            layout.activate()
            # O maior dos dois: o cálculo por largura pode ainda não ver um bloco recém-mostrado.
            dock_h = max(layout.totalHeightForWidth(width), layout.totalMinimumSize().height())
            preview_h = min(height - dock_h - GAP, width / aspect)
            top = max((height - preview_h - GAP - dock_h) / 2, 0)
            self._place(self.preview, 0, top, width, preview_h)
            self._place(self.dock, 0, top + preview_h + GAP, width, dock_h)

    @staticmethod
    def _place(widget: QWidget, x: float, y: float, w: float, h: float) -> None:
        widget.setGeometry(round(x), round(y), round(w), round(h))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.relayout()

    def event(self, event) -> bool:
        # O painel muda de altura (gravação, avisos): sem layout pai, somos nós que ouvimos.
        if event.type() == QEvent.Type.LayoutRequest:
            self.relayout()
        return super().event(event)
