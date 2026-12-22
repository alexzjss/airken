"""Janela principal: conexão do celular, prévia, chave de controle e ajustes.

A janela não conhece outros módulos: recebe dados pelos métodos ``set_*`` e avisa o
integrador pelos sinais.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSlider,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from airken.config import Config
from airken.types import CaptureStatus, EngineState, HandFrame, Mode, PipelineStats

from . import theme
from .screens import ordered_screens
from .widgets import PreviewView, QrView, Switch

# Passos que encerram a calibração; qualquer outro nome mantém o aviso aberto.
CALIBRATION_END = {"", "idle", "done", "cancelled", "error", "failed"}

MODE_NAMES = {
    Mode.IDLE: "Em espera",
    Mode.ARMING: "Ativando…",
    Mode.POINTING: "Apontando",
    Mode.PINCHING: "Pinçando",
    Mode.SCROLLING: "Rolando",
    Mode.GRABBING: "Janela agarrada",
    Mode.CLOSING: "Fechando…",
}

GESTURES = (
    ("Palma aberta por 0,5 s", "Ativa o controle"),
    ("Mão relaxada", "Move o cursor"),
    ("Pinça polegar + indicador", "Clica e arrasta; na borda, redimensiona"),
    ("Pinça polegar + médio", "Botão direito"),
    ("Dois dedos", "Rola a página"),
    ("Punho fechado", "Agarra a janela"),
    ("Lançar para cima / baixo", "Maximiza / minimiza"),
    ("Lançar para os lados", "Encaixa à esquerda ou direita"),
    ("Segurar no canto superior direito", "Fecha a janela (cerca de 1 s)"),
    ("Baixar a mão", "Desativa"),
)

STEPS = (
    "Deixe o celular e este PC na <b>mesma rede Wi-Fi</b>.",
    "Aponte a câmera do celular para o QR code e abra o link.",
    "O navegador vai avisar sobre o certificado (ele é criado aqui no seu PC).<br>"
    "<b>Safari:</b> “Mostrar detalhes” → “visitar este site”.<br>"
    "<b>Chrome:</b> “Avançado” → continuar.",
    "Permita a câmera e apoie o celular de frente para você.",
)


def _label(text: str = "", role: str = "", wrap: bool = False) -> QLabel:
    label = QLabel(text)
    if role:
        label.setProperty("role", role)
    label.setWordWrap(wrap)
    return label


def _tone(label: QLabel, tone: str) -> None:
    if label.property("tone") != tone:
        label.setProperty("tone", tone)
        label.style().unpolish(label)
        label.style().polish(label)


def _frame(role: str) -> QFrame:
    frame = QFrame()
    frame.setProperty("role", role)
    return frame


class ControlPanel(QMainWindow):
    control_toggled = Signal(bool)
    calibrate_requested = Signal()
    calibration_cancelled = Signal()
    latency_test_requested = Signal()
    config_changed = Signal()
    closing = Signal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self._phase = "starting"
        self._busy = False
        self._calibrating = False
        self._mode = Mode.IDLE

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.config_changed)
        self._calibration_done = QTimer(self)
        self._calibration_done.setSingleShot(True)
        self._calibration_done.setInterval(2500)
        self._calibration_done.timeout.connect(lambda: self.calibration_box.hide())

        self.setWindowTitle("airken")
        self.setFont(theme.font(13))
        self.setStyleSheet(theme.STYLE)
        self.setMinimumSize(900, 620)
        self.resize(1080, 720)

        root = QWidget()
        root.setObjectName("root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(self._build_header())
        body = QHBoxLayout()
        body.setSpacing(12)
        body.addLayout(self._build_main(), 1)
        body.addWidget(self._build_sidebar())
        layout.addLayout(body, 1)
        self.setCentralWidget(root)

        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.activated.connect(self._cancel_calibration)
        self.set_capture_status(CaptureStatus())

    # --- montagem ---

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(_label("airken", "brand"))
        self.status_chip = _label("", "chip")
        self.status_chip.setAccessibleName("Estado da conexão")
        header.addWidget(self.status_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)

        self.emergency_box = QWidget()
        box = QHBoxLayout(self.emergency_box)
        box.setContentsMargins(0, 0, 0, 0)
        self.emergency_label = _label("", "muted")
        self.emergency_key = _label("", "key")
        box.addWidget(self.emergency_label, 0, Qt.AlignmentFlag.AlignVCenter)
        box.addWidget(self.emergency_key, 0, Qt.AlignmentFlag.AlignVCenter)
        self.emergency_box.hide()
        header.addWidget(self.emergency_box)

        self.switch = Switch()
        # clicked (e não toggled): mudanças feitas pelo programa não voltam como sinal
        self.switch.clicked.connect(self._on_switch)
        header.addWidget(self.switch)
        return header

    def _build_main(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(10)

        self.error_box = _frame("banner")
        row = QHBoxLayout(self.error_box)
        row.setContentsMargins(12, 8, 8, 8)
        self.error_label = _label(wrap=True)
        self.error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.error_label, 1)
        dismiss = QPushButton("Dispensar")
        dismiss.clicked.connect(self.error_box.hide)
        row.addWidget(dismiss)
        self.error_box.hide()
        column.addWidget(self.error_box)

        self.busy_box = _frame("card")
        busy = QVBoxLayout(self.busy_box)
        busy.setContentsMargins(12, 8, 12, 10)
        self.busy_label = _label(wrap=True)
        self.busy_bar = QProgressBar()
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setRange(0, 0)
        busy.addWidget(self.busy_label)
        busy.addWidget(self.busy_bar)
        self.busy_box.hide()
        column.addWidget(self.busy_box)

        self.calibration_box = _frame("calib")
        calib = QHBoxLayout(self.calibration_box)
        calib.setContentsMargins(14, 10, 10, 10)
        text = QVBoxLayout()
        self.calibration_label = _label(wrap=True)
        self.calibration_label.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.calibration_bar = QProgressBar()
        self.calibration_bar.setTextVisible(False)
        self.calibration_bar.setRange(0, 1000)
        self.calibration_bar.setAccessibleName("Progresso da calibração")
        text.addWidget(self.calibration_label)
        text.addWidget(self.calibration_bar)
        calib.addLayout(text, 1)
        self.cancel_button = QPushButton("Cancelar (Esc)")
        self.cancel_button.clicked.connect(self._cancel_calibration)
        calib.addWidget(self.cancel_button)
        self.calibration_box.hide()
        column.addWidget(self.calibration_box)

        self.stack = QStackedWidget()
        self.connect_page = self._build_connect()
        self.preview = PreviewView(self.config.gestures)
        self.stack.addWidget(self.connect_page)
        self.stack.addWidget(self.preview)
        column.addWidget(self.stack, 1)
        self.footer = self._build_footer()
        column.addWidget(self.footer)
        return column

    def _build_connect(self) -> QWidget:
        page = _frame("card")
        row = QHBoxLayout(page)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(20)

        left = QVBoxLayout()
        self.qr = QrView()
        left.addWidget(self.qr, 1)
        self.url_label = _label("", "muted", wrap=True)
        self.url_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.url_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.url_label.setStyleSheet("font-size: 11px;")
        self.url_label.setAccessibleName("Endereço para abrir no celular")
        left.addWidget(self.url_label)
        self.copy_button = QPushButton("Copiar endereço")
        self.copy_button.clicked.connect(lambda: QGuiApplication.clipboard().setText(self.qr.data))
        left.addWidget(self.copy_button, 0, Qt.AlignmentFlag.AlignHCenter)
        row.addLayout(left, 1)

        steps = QVBoxLayout()
        steps.setSpacing(10)
        steps.addStretch(1)
        steps.addWidget(_label("Conecte o celular", "title"))
        self.connect_message = _label("", "muted", wrap=True)
        steps.addWidget(self.connect_message)
        for number, text in enumerate(STEPS, 1):
            line = QHBoxLayout()
            line.setSpacing(10)
            badge = _label(str(number), "step")
            badge.setFixedSize(24, 24)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            line.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            body = _label(text, wrap=True)
            line.addWidget(body, 1)
            steps.addLayout(line)
        hint = _label(
            "Não abre? Permita o airken no Firewall do Windows (redes privadas).",
            "muted",
            wrap=True,
        )
        hint.setStyleSheet("font-size: 12px;")
        steps.addWidget(hint)
        steps.addStretch(1)
        row.addLayout(steps, 1)
        return page

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        column = QVBoxLayout(footer)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.stat_values: dict[str, QLabel] = {}
        for key, title in (
            ("fps", "QUADROS/S"),
            ("inference", "INFERÊNCIA"),
            ("pipeline", "ATRASO NO PC"),
            ("delegate", "PROCESSADOR"),
        ):
            tile = QVBoxLayout()
            tile.setSpacing(0)
            tile.addWidget(_label(title, "section"))
            value = _label("—", "value")
            value.setAccessibleName(title.capitalize())
            tile.addWidget(value)
            self.stat_values[key] = value
            row.addLayout(tile, 1)
        column.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.calibrate_button = QPushButton("&Calibrar zona")
        self.calibrate_button.clicked.connect(self.calibrate_requested)
        self.latency_button = QPushButton("Testar &latência")
        self.latency_button.clicked.connect(self.latency_test_requested)
        row.addWidget(self.calibrate_button, 1)
        row.addWidget(self.latency_button, 1)
        column.addLayout(row)
        self.latency_label = _label("", "muted", wrap=True)
        self.latency_label.hide()
        column.addWidget(self.latency_label)
        return footer

    def _build_sidebar(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.setFixedWidth(300)
        tabs.setAccessibleName("Guia de gestos e ajustes")
        tabs.addTab(self._scroll(self._build_guide()), "&Gestos")
        tabs.addTab(self._scroll(self._build_settings()), "&Ajustes")
        self.tabs = tabs
        return tabs

    @staticmethod
    def _scroll(content: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(content)
        return area

    def _build_guide(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(14, 12, 14, 12)
        column.setSpacing(0)
        for gesture, action in GESTURES:
            name = _label(gesture, wrap=True)
            name.setStyleSheet("font-weight: 600;")
            effect = _label(action, "muted", wrap=True)
            effect.setStyleSheet("font-size: 12px; padding-bottom: 8px;")
            column.addWidget(name)
            column.addWidget(effect)
        column.addStretch(1)
        return page

    def _build_settings(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(14, 14, 14, 14)
        column.setSpacing(4)

        def combo(title: str, items) -> QComboBox:
            box = QComboBox()
            for text, data in items:
                box.addItem(text, data)
            box.setAccessibleName(title)
            column.addWidget(_label(title))
            column.addWidget(box)
            column.addSpacing(10)
            return box

        def slider(title: str, low: str, high: str) -> QSlider:
            control = QSlider(Qt.Orientation.Horizontal)
            control.setRange(0, 100)
            control.setPageStep(10)
            control.setAccessibleName(title)
            column.addWidget(_label(title))
            column.addWidget(control)
            ends = QHBoxLayout()
            for text, side in ((low, Qt.AlignmentFlag.AlignLeft), (high, None)):
                end = _label(text, "muted")
                end.setStyleSheet("font-size: 11px;")
                if side is None:
                    ends.addStretch(1)
                ends.addWidget(end)
            column.addLayout(ends)
            column.addSpacing(10)
            return control

        self.hand_combo = combo(
            "Mão de controle",
            (("Qualquer uma", "any"), ("Direita", "right"), ("Esquerda", "left")),
        )
        self.monitor_combo = combo("Monitor controlado", self._monitors())
        self.sensitivity_slider = slider("Sensibilidade", "mais movimento", "menos movimento")
        self.smoothing_slider = slider("Suavização", "mais ágil", "mais estável")
        self.speed_slider = slider("Velocidade de rolagem", "lenta", "rápida")
        column.addStretch(1)
        self.reload_config()

        app = QGuiApplication.instance()
        app.screenAdded.connect(self._refresh_monitors)
        app.screenRemoved.connect(self._refresh_monitors)
        self.hand_combo.currentIndexChanged.connect(self._on_hand)
        self.monitor_combo.currentIndexChanged.connect(self._on_monitor)
        self.sensitivity_slider.valueChanged.connect(self._on_sensitivity)
        self.smoothing_slider.valueChanged.connect(self._on_smoothing)
        self.speed_slider.valueChanged.connect(self._on_speed)
        return page

    def _monitors(self) -> list[tuple[str, int]]:
        items = []
        for index, screen in enumerate(ordered_screens()):
            size = screen.geometry().size() * screen.devicePixelRatio()
            name = "Principal" if index == 0 else f"Monitor {index + 1}"
            items.append((f"{name} — {size.width()} × {size.height()}", index))
        # Monitor salvo mas desconectado: mostra, em vez de trocar em silêncio.
        saved = self.config.desktop.monitor
        if saved >= len(items):
            items.append((f"Monitor {saved + 1} (desconectado)", saved))
        return items

    # --- ajustes ---

    def _refresh_monitors(self, *_args) -> None:
        self.monitor_combo.blockSignals(True)
        self.monitor_combo.clear()
        for text, data in self._monitors():
            self.monitor_combo.addItem(text, data)
        self.monitor_combo.blockSignals(False)
        self.reload_config()

    def reload_config(self) -> None:
        """Relê o Config nos controles (por exemplo, depois de calibrar)."""
        gestures = self.config.gestures
        values = (
            (self.hand_combo, max(self.hand_combo.findData(gestures.control_side), 0)),
            (self.monitor_combo, max(self.monitor_combo.findData(self.config.desktop.monitor), 0)),
        )
        for box, index in values:
            box.blockSignals(True)
            box.setCurrentIndex(index)
            box.blockSignals(False)
        width = gestures.zone_x1 - gestures.zone_x0
        for control, position in (
            (self.sensitivity_slider, (0.8 - width) / 0.6),
            # escala logarítmica: 3 Hz (ágil) até 0,3 Hz (estável)
            (self.smoothing_slider, math.log10(3.0 / max(gestures.filter_min_cutoff, 1e-3))),
            (self.speed_slider, (gestures.scroll_speed - 0.25) / 2.75),
        ):
            control.blockSignals(True)
            control.setValue(round(min(max(position, 0.0), 1.0) * 100))
            control.blockSignals(False)
        if hasattr(self, "preview"):
            self.preview.update()

    def _changed(self) -> None:
        self.preview.update()
        self._debounce.start()

    def _on_hand(self) -> None:
        self.config.gestures.control_side = self.hand_combo.currentData()
        self._changed()

    def _on_monitor(self) -> None:
        self.config.desktop.monitor = self.monitor_combo.currentData()
        self._changed()

    def _on_sensitivity(self, value: int) -> None:
        g = self.config.gestures
        width = max(g.zone_x1 - g.zone_x0, 0.01)
        height = max(g.zone_y1 - g.zone_y0, 0.01)
        new_width = 0.8 - 0.6 * value / 100
        new_height = min(height * new_width / width, 0.95)
        for axis, size, center in (
            ("x", new_width, (g.zone_x0 + g.zone_x1) / 2),
            ("y", new_height, (g.zone_y0 + g.zone_y1) / 2),
        ):
            start = min(max(center - size / 2, 0.0), 1.0 - size)
            setattr(g, f"zone_{axis}0", start)
            setattr(g, f"zone_{axis}1", start + size)
        self._changed()

    def _on_smoothing(self, value: int) -> None:
        self.config.gestures.filter_min_cutoff = round(3.0 * 10 ** (-value / 100), 3)
        self._changed()

    def _on_speed(self, value: int) -> None:
        self.config.gestures.scroll_speed = round(0.25 + 2.75 * value / 100, 2)
        self._changed()

    # --- controle e calibração ---

    def _on_switch(self, checked: bool) -> None:
        self._update_enabled()
        self.control_toggled.emit(checked)

    def set_control_enabled(self, enabled: bool) -> None:
        self.switch.setChecked(enabled)
        self._update_enabled()

    def _update_enabled(self) -> None:
        streaming = self._phase == "streaming"
        ready = streaming and not self._busy
        # Desligar é sempre permitido; ligar exige câmera.
        self.switch.setEnabled(ready or self.switch.isChecked())
        self.switch.setToolTip("" if ready else "Conecte o celular para ligar o controle")
        self.calibrate_button.setEnabled(ready and not self._calibrating)
        self.latency_button.setEnabled(ready and not self._calibrating)
        self._update_badge()

    def set_calibration(self, step: str, progress: float, message: str) -> None:
        self._calibrating = step not in CALIBRATION_END
        self.calibration_label.setText(message)
        self.calibration_bar.setValue(round(min(max(progress, 0.0), 1.0) * 1000))
        self.calibration_bar.setVisible(self._calibrating)
        self.cancel_button.setVisible(self._calibrating)
        self._calibration_done.stop()
        self.calibration_box.setVisible(self._calibrating or bool(message))
        if not self._calibrating:
            self._calibration_done.start()
            self.reload_config()
        self._update_enabled()

    def _cancel_calibration(self) -> None:
        if not self._calibrating:
            return
        self.set_calibration("cancelled", 0.0, "")
        self.calibration_cancelled.emit()

    # --- dados do pipeline ---

    def set_capture_status(self, status: CaptureStatus) -> None:
        previous, self._phase = self._phase, status.phase
        chips = {
            "starting": ("Iniciando…", ""),
            "waiting": ("Aguardando o celular", ""),
            "connecting": ("Conectando…", "ok"),
            "streaming": ("Celular conectado", "ok"),
            "error": ("Falha na conexão", "warn"),
        }
        text, tone = chips[status.phase]
        if status.phase == "streaming" and status.width:
            text += f" · {status.width}×{status.height} · {status.fps:.0f} fps"
        self.status_chip.setText(text)
        _tone(self.status_chip, tone)

        if status.url or status.phase != "streaming":
            self.qr.set_data(status.url)
            self.url_label.setText(status.url)
            self.copy_button.setEnabled(bool(status.url))

        messages = {
            "starting": "Iniciando o servidor local…",
            "waiting": "Leva menos de um minuto e não precisa instalar nada no celular.",
            "connecting": "Celular encontrado. Estabelecendo o vídeo…",
            "streaming": "",
            "error": "Não foi possível receber o vídeo.",
        }
        self.connect_message.setText(status.message or messages[status.phase])
        self.connect_message.setStyleSheet(
            f"color: {theme.WARN};" if status.phase == "error" else ""
        )

        # Números e calibração só fazem sentido com vídeo; antes, o QR code usa o espaço.
        self.footer.setVisible(status.phase == "streaming")
        if status.phase == "streaming":
            self.stack.setCurrentWidget(self.preview)
        else:
            self.stack.setCurrentWidget(self.connect_page)
            if previous == "streaming":
                self.preview.clear()
                self.set_stats(PipelineStats())
        self._update_enabled()

    def set_preview(self, image: np.ndarray, hand_frame: HandFrame | None) -> None:
        # Sem janela visível não há por que copiar e espelhar quadros.
        if self._phase != "streaming" or not self.isVisible() or self.isMinimized():
            return
        self.preview.set_frame(image, hand_frame)

    def set_stats(self, stats: PipelineStats) -> None:
        values = {
            "fps": f"{stats.fps:.0f}" if stats.fps else "—",
            "inference": f"{stats.inference_ms:.0f} ms" if stats.inference_ms else "—",
            "pipeline": f"{stats.pipeline_ms:.0f} ms" if stats.pipeline_ms else "—",
            "delegate": stats.delegate or "—",
        }
        for key, text in values.items():
            self.stat_values[key].setText(text)

    def set_engine_state(self, state: EngineState) -> None:
        self._mode = state.mode
        self._update_badge()

    def _update_badge(self) -> None:
        badge = MODE_NAMES[self._mode] if self.switch.isChecked() else "Controle desligado"
        if badge != self.preview.badge:
            self.preview.badge = badge
            self.preview.update()

    def set_emergency_available(self, available: bool, key_name: str) -> None:
        self.emergency_label.setText(
            "Parada de emergência" if available else "Emergência indisponível"
        )
        self.emergency_label.setStyleSheet("" if available else f"color: {theme.WARN};")
        self.emergency_key.setText(key_name)
        self.emergency_key.setVisible(available)
        self.emergency_box.setToolTip(
            f"Pressione {key_name} para parar o controle na hora"
            if available
            else f"{key_name} não pôde ser registrado; desligue o controle pela chave"
        )
        self.emergency_box.show()

    def set_latency_result(self, text: str) -> None:
        self.latency_label.setText(text)
        self.latency_label.setVisible(bool(text))

    def show_error(self, text: str) -> None:
        self.error_label.setText(text)
        self.error_box.setVisible(bool(text))

    def set_busy(self, text: str | None) -> None:
        self._busy = text is not None
        self.busy_label.setText(text or "")
        self.busy_box.setVisible(self._busy)
        self._update_enabled()

    # --- janela ---

    def showEvent(self, event) -> None:
        super().showEvent(event)
        theme.dark_title_bar(int(self.winId()))

    def closeEvent(self, event) -> None:
        if self._debounce.isActive():
            self._debounce.stop()
            self.config_changed.emit()
        self.closing.emit()
        super().closeEvent(event)
