"""Conforto: ajustes para a mão de cada um, a cabeça como cursor, o celular e mais pessoas."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from airken.config import Config
from airken.gestures.comfort import describe

from .gestures import label
from .widgets import OptionSwitch

HEADS = (
    ("Desligada", "off", "O rosto não mexe no cursor."),
    (
        "Mover com a cabeça, clicar piscando",
        "blink",
        "Vire o rosto para mover. Feche os olhos por meio segundo para clicar e abra a boca por um "
        "instante para o botão direito. Olhos fechados por mais de um segundo param e retomam.",
    ),
    (
        "Mover com a cabeça, clicar com a mão",
        "hand",
        "Vire o rosto para mover. Mostre a palma e use os mesmos gestos de sempre para clicar, "
        "rolar e abrir o anel. Olhos fechados por mais de um segundo param e retomam.",
    ),
)
HAND = ("reach", "steady", "ease", "control_side")


class ComfortPage(QWidget):
    changed = Signal()
    test_requested = Signal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self._before: dict[str, object] | None = None
        self._loading = True
        inside = QWidget()
        scroll = QScrollArea()  # em janela pequena a página rola em vez de cortar o texto
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        row = QHBoxLayout(inside)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(36)
        row.addLayout(self._build_hand(), 1)
        row.addLayout(self._build_other(), 1)
        self.reload()

    def _build_hand(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(6)
        column.addWidget(label("A SUA MÃO", "section"))
        text = "Em 15 segundos o airken mede a sua mão e escolhe os três ajustes abaixo."
        column.addWidget(label(text, "muted", wrap=True))
        buttons = QHBoxLayout()
        self.test_button = QPushButton("Fazer o &teste rápido")
        self.test_button.setProperty("tone", "primary")
        self.test_button.clicked.connect(self.test_requested)
        self.undo_button = QPushButton("&Desfazer")
        self.undo_button.clicked.connect(self._undo)
        self.undo_button.hide()
        buttons.addWidget(self.test_button)
        buttons.addWidget(self.undo_button)
        buttons.addStretch(1)
        column.addLayout(buttons)
        self.result = label("", wrap=True)
        self.result.hide()
        column.addWidget(self.result)
        column.addSpacing(12)
        self.reach = self._slider(
            column, "Tamanho do movimento", (35, 100), "gestures", "reach",
            "Menos: a mão anda pouco e o cursor vai longe. Bom para sentar longe.",
        )  # fmt: skip
        self.steady = self._slider(
            column, "Firmeza contra tremor", (0, 100), "gestures", "steady",
            "Mais: a mão treme e o cursor não. O movimento fica um pouco mais pesado.",
        )  # fmt: skip
        self.ease = self._slider(
            column, "Toque leve", (0, 100), "gestures", "ease",
            "Mais: meia pinça já clica e o pulso pode descansar.",
        )  # fmt: skip
        column.addStretch(1)
        return column

    def _build_other(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(6)
        column.addWidget(label("CABEÇA COMO CURSOR", "section"))
        self.head = QComboBox()
        self.head.setAccessibleName("Cabeça como cursor")
        for text, value, _ in HEADS:
            self.head.addItem(text, value)
        self.head.activated.connect(self._on_head)
        column.addWidget(self.head)
        self.head_help = label("", "muted", wrap=True)
        column.addWidget(self.head_help)
        self.head_box = QWidget()
        inner = QVBoxLayout(self.head_box)
        inner.setContentsMargins(0, 6, 0, 0)
        inner.setSpacing(6)
        self.head_speed = self._slider(
            inner, "Velocidade da cabeça", (40, 200), "comfort", "head_speed", ""
        )
        column.addWidget(self.head_box)
        column.addSpacing(16)
        column.addWidget(label("OUTRAS PESSOAS E O CELULAR", "section"))
        self.owner = OptionSwitch(
            "Seguir só quem ligou o controle",
            "Ignora as mãos dos outros. Para passar a vez, os dois mostram a palma por um segundo. "
            "Usa mais o processador.",
        )
        self.phone = OptionSwitch(
            "Celular como controle",
            "A página do celular vira mouse, teclado e controle de mídia. Vale para os celulares "
            "pareados; F8 interrompe.",
        )
        for switch, name in ((self.owner, "owner"), (self.phone, "phone")):
            switch.toggled.connect(lambda on, n=name: self._set("comfort", n, on))
            column.addWidget(switch)
        column.addStretch(1)
        return column

    def _slider(
        self, column: QVBoxLayout, title: str, span: tuple[int, int], section: str, name: str,
        help_text: str,
    ) -> QSlider:  # fmt: skip
        head = QHBoxLayout()
        text = label(title)
        text.setStyleSheet("font-weight: 600;")
        head.addWidget(text, 1)
        value = label("", "muted")
        head.addWidget(value)
        column.addLayout(head)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(*span)
        slider.setSingleStep(5)
        slider.setPageStep(10)
        slider.setAccessibleName(title)
        slider.setAccessibleDescription(help_text)
        slider.valueChanged.connect(lambda at: value.setText(f"{at}%"))
        slider.valueChanged.connect(lambda at: self._set(section, name, at / 100))
        column.addWidget(slider)
        if help_text:
            column.addWidget(label(help_text, "muted", wrap=True))
        column.addSpacing(8)
        return slider

    def reload(self) -> None:
        gestures, comfort = self.config.gestures, self.config.comfort
        self._loading = True
        for slider, value in (
            (self.reach, gestures.reach), (self.steady, gestures.steady),
            (self.ease, gestures.ease), (self.head_speed, comfort.head_speed),
        ):  # fmt: skip
            slider.setValue(round(value * 100))
            slider.valueChanged.emit(slider.value())
        self.head.setCurrentIndex(max(self.head.findData(comfort.head), 0))
        self.owner.setChecked(comfort.owner)
        self.phone.setChecked(comfort.phone)
        self._loading = False
        self._show_head()

    def _show_head(self) -> None:
        self.head_help.setText(HEADS[self.head.currentIndex()][2])
        self.head_box.setVisible(self.head.currentData() != "off")

    def _set(self, section: str, name: str, value: object) -> None:
        if not self._loading:
            setattr(getattr(self.config, section), name, value)
            self.changed.emit()

    def _on_head(self) -> None:
        self._show_head()
        self._set("comfort", "head", self.head.currentData())

    # --- teste rápido ---

    def remember(self) -> None:
        """Antes do teste: é para cá que o Desfazer volta."""
        self._before = {name: getattr(self.config.gestures, name) for name in HAND}

    def set_result(self, profile: dict[str, object]) -> None:
        self.result.setText(" ".join(describe(profile)))
        self.result.show()
        self.undo_button.setVisible(self._before is not None)
        self.reload()

    def _undo(self) -> None:
        for name, value in (self._before or {}).items():
            setattr(self.config.gestures, name, value)
        self._before = None
        self.undo_button.hide()
        self.result.hide()
        self.reload()
        self.changed.emit()

    def set_ready(self, ready: bool) -> None:
        self.test_button.setEnabled(ready)
        self.test_button.setToolTip("" if ready else "Conecte o celular primeiro")
