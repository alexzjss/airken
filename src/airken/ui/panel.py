"""Janela principal: conexão do celular, prévia, chave de controle e ajustes.

A janela não conhece outros módulos: recebe dados pelos métodos ``set_*`` e avisa o
integrador pelos sinais.
"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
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

from airken import __version__, profiles
from airken.catalog import GESTURES
from airken.config import (
    AssistConfig,
    Config,
    EyesConfig,
    GestureConfig,
    PresenceConfig,
    StageConfig,
    VisionConfig,
    VoiceConfig,
)
from airken.mine import Mine
from airken.types import CaptureStatus, EngineState, HandFrame, Mode, PipelineStats

from . import theme
from .custom import CustomPage
from .gestures import GesturesPage
from .learnt import LearntList
from .live import LivePage
from .screens import ordered_screens
from .setup import STEPS as SETUP_STEPS
from .setup import SetupView, Trail
from .update import UpdateBar
from .widgets import Emblem, OptionSwitch, QrView, Switch

MODE_NAMES = {
    Mode.IDLE: "Em espera",
    Mode.ARMING: "Ativando…",
    Mode.POINTING: "Apontando",
    Mode.PINCHING: "Pinçando",
    Mode.SCROLLING: "Rolando",
    Mode.GRABBING: "Janela agarrada",
    Mode.CLOSING: "Fechando…",
    Mode.CHOOSING: "Escolhendo",
}

# (campo, seção, título, explicação). Os gestos ficam em ``airken.catalog``.
LEARNING = (
    ("learn", "gestures", "Aprender com o uso", "Ajusta pinça e velocidade aos seus acertos"),
    ("usual", "assist", "Lugares de costume", "Prefere onde você já clica em cada programa"),
    ("glance", "stage", "Rosto leva o foco", "Vire o rosto para um lado da tela; a mão só ajusta"),
)
EYES = (
    ("closer", "eyes", "Olhar duas vezes", "Na dúvida, a região cresce e você olha de novo"),
    ("cards", "eyes", "Cartões", "Os botões mais prováveis aparecem grandes e separados"),
    ("numbers", "eyes", "Números", "Diga o número ou mostre de um a quatro dedos"),
    ("head", "eyes", "Ajuste com a cabeça", "Um giro pequeno do rosto empurra o ponto"),
    ("dwell", "eyes", "Olhar parado clica", "Só em botões; um anel vai fechando antes"),
    ("blink", "eyes", "Piscar demorado clica", "Olhos fechados por meio segundo"),
    ("tune", "eyes", "Três pontos ao ligar", "Cinco segundos corrigem o celular que mudou"),
    ("sharp", "eyes", "Câmera em 1080p", "Vale na próxima vez que o celular começar"),
)
LIGHT = (("economy", "vision", "Modo econômico", "Sem mão à vista, o celular e o PC descansam"),)

ASSISTANT = (
    ("pause", "presence", "Pausar ao sair", "Para a música ou o vídeo 10 s depois"),
    ("lock", "presence", "Bloquear ao sair", "Avisa 15 s antes; volta com a sua senha"),
    ("resume", "presence", "Retomar ao voltar", "Continua o que ele pausou e mostra o painel"),
    ("rest", "presence", "Lembrar de descansar", "Um aviso discreto, também sobre a postura"),
    ("answers", "stage", "Sim e não com gestos", "Polegar para cima ou para baixo, ou acenar"),
    ("offers", "stage", "Sugerir o próximo passo", "Um cartão discreto; varrer a mão dispensa"),
    ("routines", "stage", "Aprender sequências", "Propõe uma macro para o que você repete"),
    ("forms", "stage", "Formulários com o polegar", "Para cima, próximo campo; para baixo, volta"),
    ("places", "stage", "Mesa em volta da tela", "Vire o rosto: empurrar deixa ali, puxar traz"),
    ("talk", "stage", "Pausar em conversas", "Quando você gesticula sem parar"),
    ("speak", "voice", "Responder falando", "Voz do Windows, curta, para timers e respostas"),
)
LOCK_AFTER = (("1 minuto", 1.0), ("2 minutos", 2.0), ("5 minutos", 5.0), ("10 minutos", 10.0))

SCREEN = (
    ("beacon", "stage", "Sinal no alto", "Um ponto: vendo a mão, pausado ou ouvindo"),
    ("trail", "stage", "Rastro", "Uma linha curta segue os movimentos rápidos"),
    ("hand", "stage", "Mão luminosa", "Um contorno em volta do cursor reage à pinça e ao agarre"),
    ("hints", "stage", "Dicas", "Lembra um gesto até você já o usar"),
    ("help", "stage", "Cola na tela", "Segure o anel sem escolher e veja o que dá para fazer ali"),
    ("lens", "stage", "Lupa", "Amplia botões minúsculos quando a mão para neles"),
    ("sounds", "stage", "Sons", "Um toque curto ao escolher ou cancelar"),
)

SWITCHES = (*LEARNING, *ASSISTANT, *SCREEN, *EYES, *LIGHT)
CHOSEN = tuple(name for gesture in GESTURES for name, _ in gesture.actions)
# (campo de config.startup, título, explicação)
DAILY = (
    ("with_windows", "Iniciar com o Windows", "Abre escondido, perto do relógio"),
    ("control_on_connect", "Ligar ao conectar", "O controle liga quando o celular conecta"),
    ("updates", "Avisar de versão nova", "Pergunta ao GitHub duas vezes por dia"),
)

STATS = [
    ("fps", "QUADROS/S"),
    ("inference", "INFERÊNCIA"),
    ("pipeline", "ATRASO NO PC"),
    ("delegate", "PROCESSADOR"),
]
# Abaixo disso o cursor fica visivelmente aos saltos; a folga evita o aviso piscando.
SLOW_FPS, GOOD_FPS = 27, 28


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _percent(value: float) -> str:
    return f"{value:.0%}"


def _times(value: float) -> str:
    return f"{_decimal(value)}×" if value else "Desligado"


# (campo, seção, título, explicação, mínimo, máximo, passos por unidade, extremos, texto)
SLIDERS = (
    (
        "pointer_speed",
        "gestures",
        "Velocidade do cursor",
        "Quanto o cursor anda para cada movimento da mão.",
        (0.4, 2.5, 100),
        ("lenta", "rápida"),
        _times,
    ),
    (
        "dwell_seconds",
        "eyes",
        "Tempo de olhar parado",
        "Quanto olhar para um botão até ele clicar.",
        (0.5, 2.0, 10),
        ("rápido", "calmo"),
        lambda value: f"{_decimal(value)} s",
    ),
    (
        "smoothing",
        "gestures",
        "Estabilidade",
        "Filtra o tremor. Demais, o cursor parece atrasado.",
        (0.0, 1.0, 100),
        ("mais ágil", "mais firme"),
        _percent,
    ),
    (
        "magnet",
        "assist",
        "Ímã nos botões",
        "Puxa o cursor para botões e links próximos.",
        (0.0, 1.0, 100),
        ("desligado", "forte"),
        lambda v: _percent(v) if v else "Desligado",
    ),
    (
        "predict_ms",
        "assist",
        "Antecipação",
        "Compensa o atraso da câmera adivinhando o movimento.",
        (0.0, 60.0, 1),
        ("nenhuma", "mais"),
        lambda v: f"{v:.0f} ms" if v else "Desligada",
    ),
    (
        "scroll_speed",
        "gestures",
        "Velocidade de rolagem",
        "Quanto a página anda quando os dois dedos se movem.",
        (0.25, 3.0, 100),
        ("lenta", "rápida"),
        _times,
    ),
    (
        "scroll_inertia",
        "assist",
        "Embalo da rolagem",
        "Quanto a página continua rolando depois do peteleco.",
        (0.0, 2.0, 100),
        ("nenhum", "longo"),
        _times,
    ),
)

STEPS = (
    "Deixe o celular e este PC na <b>mesma rede Wi-Fi</b>.",
    "Aponte a câmera do celular para o QR code e abra o link.",
    "O navegador vai avisar sobre o certificado (ele é criado aqui no seu PC).<br>"
    "<b>Safari:</b> “Mostrar detalhes” → “visitar este site”.<br>"
    "<b>Chrome:</b> “Avançado” → continuar.",
    "Permita a câmera e apoie o celular de frente para você, em pé ou deitado.",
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
    training_requested = Signal()
    eyes_requested = Signal()  # medir o olhar
    comfort_requested = Signal()  # o teste rápido, na mesma tela do treino
    training_cancelled = Signal()
    record_toggled = Signal(bool)
    mark_requested = Signal()
    open_recordings_requested = Signal()
    latency_test_requested = Signal()
    startup_changed = Signal()
    voice_changed = Signal()
    forget_requested = Signal()
    learnt_undone = Signal(str)
    learn_again_requested = Signal()
    update_requested = Signal()
    update_check_requested = Signal()
    macro_requested = Signal(str)
    macro_record_toggled = Signal(bool)
    look_changed = Signal()
    routine_requested = Signal(str, str)  # save, forget ou run; nome
    config_changed = Signal()
    closing = Signal()

    def __init__(self, config: Config, mine: Mine | None = None, shell=None) -> None:
        super().__init__()
        self.config = config
        mine = mine or Mine()
        self._paired = False
        self._phase = "starting"
        self._busy = False
        self._training = False  # a tela de treino está aberta
        self._slow_camera = False
        self._mode = Mode.IDLE

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.config_changed)
        self.setWindowTitle("airken")
        self.setFont(theme.font(13))
        self.setStyleSheet(theme.style())
        self.setMinimumSize(900, 620)
        self.resize(1080, 720)

        root = QWidget()
        root.setObjectName("root")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(16, 12, 16, 16)
        layout.setSpacing(12)
        layout.addLayout(self._build_header())
        self.setup_bar = self._build_setup_bar()
        layout.addWidget(self.setup_bar)
        self.update_bar = UpdateBar()
        self.update_bar.accepted.connect(self.update_requested)
        layout.addWidget(self.update_bar)
        self.body = QWidget()
        body = QHBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        body.addLayout(self._build_main(), 1)
        body.addWidget(self._build_sidebar())
        self.gestures_page = GesturesPage(self.config, mine, shell)
        self.gestures_page.changed.connect(self._changed)
        self.gestures_page.closed.connect(lambda: self.show_gestures(False))
        self.gestures_page.practice_requested.connect(self._practise)
        self.gestures_page.teach_requested.connect(self._teach)
        self.custom_page = CustomPage(self.config, mine, shell)
        self.custom_page.closed.connect(lambda: self.show_custom(False))
        self.custom_page.look.changed.connect(self._on_look)
        self.custom_page.comfort.changed.connect(self._changed)
        self.custom_page.progress.changed.connect(self._changed)
        self.custom_page.comfort.test_requested.connect(lambda: self._start_training("comfort"))
        self.custom_page.macros.run_requested.connect(self.macro_requested)
        self.custom_page.macros.record_toggled.connect(self.macro_record_toggled)
        self.custom_page.macros.removed.connect(self._on_macro_removed)
        self.setup = SetupView(self.config)
        self.setup.step_changed.connect(self._on_setup_step)
        self.setup.profile_changed.connect(self._on_profile)
        self.setup.finished.connect(self._on_setup_finished)
        self.views = QStackedWidget()
        for view in (self.body, self.gestures_page, self.custom_page, self.setup):
            self.views.addWidget(view)
        self.train_button.clicked.connect(lambda: self._start_training("train"))
        self.latency_button.clicked.connect(self.latency_test_requested)
        record = self.dock.record
        record.record_toggled.connect(self.record_toggled)
        record.mark_requested.connect(self.mark_requested)
        record.open_requested.connect(self.open_recordings_requested)
        self.training.cancel_requested.connect(self._cancel_training)
        self.training.retry_requested.connect(lambda: self._start_training(self.training.course))
        self.training.closed.connect(self._close_training)
        layout.addWidget(self.views, 1)
        self.setCentralWidget(root)
        self._page_shown: QWidget = self.body

        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.activated.connect(self._escape)
        self.reload_config()
        self.set_capture_status(CaptureStatus())

    # --- montagem ---

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(12)
        header.addWidget(Emblem())
        header.addWidget(_label("airken", "brand"))
        self.status_chip = _label("", "chip")
        self.status_chip.setAccessibleName("Estado da conexão")
        header.addWidget(self.status_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        self.gestures_button = QPushButton("&Meus gestos")
        self.gestures_button.setCheckable(True)
        self.gestures_button.clicked.connect(self.show_gestures)
        header.addWidget(self.gestures_button)
        self.custom_button = QPushButton("Personali&zar")
        self.custom_button.setCheckable(True)
        self.custom_button.clicked.connect(self.show_custom)
        header.addWidget(self.custom_button)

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

    def _build_setup_bar(self) -> QWidget:
        bar = QWidget()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        self.trail = Trail()
        row.addWidget(self.trail, 1)
        self.setup_skip = QPushButton("Pular tudo")
        self.setup_skip.clicked.connect(lambda: self.setup.finish())
        row.addWidget(self.setup_skip)
        bar.hide()
        return bar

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

        # Se o celular cair durante uma gravação, o QR code toma a tela: parar segue ao alcance.
        self.recording_box = _frame("recording")
        row = QHBoxLayout(self.recording_box)
        row.setContentsMargins(12, 8, 8, 8)
        row.addWidget(_label("Gravação em andamento, sem vídeo do celular.", wrap=True), 1)
        self.banner_stop_button = QPushButton("Parar gravação")
        self.banner_stop_button.clicked.connect(lambda: self.record_toggled.emit(False))
        row.addWidget(self.banner_stop_button)
        self.recording_box.hide()
        column.addWidget(self.recording_box)

        self.stack = QStackedWidget()
        self.connect_page = self._build_connect()
        self.live_page = LivePage(STATS)
        self.preview = self.live_page.preview
        self.dock = self.live_page.dock
        self.training = self.live_page.training
        self.train_button = self.dock.train_button
        self.latency_button = self.dock.latency_button
        self.record_button = self.dock.record.start_button
        self.latency_label = self.dock.latency_label
        self.stat_values = self.dock.values
        self.stack.addWidget(self.connect_page)
        self.stack.addWidget(self.live_page)
        column.addWidget(self.stack, 1)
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
        self.connect_title = _label("Conecte o celular", "title")
        steps.addWidget(self.connect_title)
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

    def _build_sidebar(self) -> QTabWidget:
        tabs = QTabWidget()
        tabs.setFixedWidth(300)
        tabs.setAccessibleName("Recursos e ajustes")
        tabs.addTab(self._scroll(self._build_features()), "&Recursos")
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

    @staticmethod
    def _page() -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(14, 14, 14, 14)
        column.setSpacing(4)
        return page, column

    @staticmethod
    def _heading(column: QVBoxLayout, text: str) -> None:
        header = _label(text, "section")
        header.setProperty("tone", "ok")
        header.setStyleSheet("padding-bottom: 4px;")
        column.addWidget(header)

    @staticmethod
    def _combo(column: QVBoxLayout, title: str, items) -> QComboBox:
        box = QComboBox()
        for text, data in items:
            box.addItem(text, data)
        box.setAccessibleName(title)
        column.addWidget(_label(title))
        column.addWidget(box)
        column.addSpacing(10)
        return box

    def _add_switches(self, column: QVBoxLayout, heading: str, group, gap: int = 12) -> None:
        self._heading(column, heading)
        for name, section, title, help_text in group:
            switch = OptionSwitch(title, help_text)
            switch.clicked.connect(
                lambda checked, n=name, s=section: self._on_shortcut(s, n, checked)
            )
            column.addWidget(switch)
            self.shortcut_switches[name] = switch
        column.addSpacing(gap)

    def _build_features(self) -> QWidget:
        """O que o airken sabe fazer, para ligar e desligar."""
        page, column = self._page()
        self.shortcut_switches: dict[str, OptionSwitch] = {}
        self._add_switches(column, "ASSISTENTE", ASSISTANT)
        self.lock_combo = self._combo(column, "Bloquear depois de", LOCK_AFTER)
        self.lock_combo.currentIndexChanged.connect(self._on_lock_after)
        self._build_routines(column)

        self._heading(column, "VOZ")
        self.voice_switch = OptionSwitch("Comandos falados", "Usa o Flyboard e o microfone do PC")
        self.voice_switch.clicked.connect(self._on_voice)
        column.addWidget(self.voice_switch)
        self.voice_status = _label("", "muted", wrap=True)
        self.voice_status.setStyleSheet("font-size: 11px;")
        self.voice_status.hide()
        column.addWidget(self.voice_status)
        self.voice_folder = QPushButton("Escolher a pasta do Flyboard")
        self.voice_folder.clicked.connect(self._choose_flyboard)
        column.addWidget(self.voice_folder)
        column.addStretch(1)
        return page

    def _build_routines(self, column: QVBoxLayout) -> None:
        self._heading(column, "ROTINAS")
        note = "Deixe os programas, as janelas e o som como quer, dê um nome e guarde."
        help_text = _label(note, "muted", wrap=True)
        help_text.setStyleSheet("font-size: 11px;")
        column.addWidget(help_text)
        row = QHBoxLayout()
        self.routine_name = QLineEdit()
        self.routine_name.setPlaceholderText("Estudo")
        self.routine_name.setMaxLength(30)
        self.routine_name.setAccessibleName("Nome da rotina")
        self.routine_name.returnPressed.connect(self._save_routine)
        save = QPushButton("Guardar")
        save.clicked.connect(self._save_routine)
        row.addWidget(self.routine_name, 1)
        row.addWidget(save)
        column.addLayout(row)
        self.routine_list = QVBoxLayout()
        self.routine_list.setSpacing(4)
        column.addLayout(self.routine_list)
        column.addSpacing(12)
        self._routines: list[str] = []

    def _save_routine(self) -> None:
        if name := self.routine_name.text().strip():
            self.routine_name.clear()
            self.routine_requested.emit("save", name)

    def set_routines(self, names: list[str]) -> None:
        if names == self._routines:
            return
        self._routines = names
        while item := self.routine_list.takeAt(0):
            item.widget().deleteLater()
        for name in names:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            run, forget = QPushButton(name.replace("&", "&&")), QPushButton("×")
            run.setToolTip("Abrir agora")
            forget.setToolTip("Apagar")
            forget.setAccessibleName(f"Apagar {name}")
            forget.setFixedWidth(34)
            forget.setStyleSheet("padding: 0; font-size: 16px;")
            for button, what in ((run, "run"), (forget, "forget")):
                button.clicked.connect(lambda _, w=what, n=name: self.routine_requested.emit(w, n))
            row.addWidget(run, 1)
            row.addWidget(forget)
            self.routine_list.addWidget(line)

    def _on_lock_after(self) -> None:
        self.config.presence.lock_minutes = self.lock_combo.currentData()
        self._changed()

    def _build_settings(self) -> QWidget:
        page, column = self._page()
        self.sliders: dict[str, QSlider] = {}
        self.slider_values: dict[str, QLabel] = {}
        for spec in SLIDERS:
            self._add_slider(column, spec)

        self._add_switches(column, "PRECISÃO", LEARNING, 4)
        self.learnt = LearntList()
        self.learnt.undone.connect(self.learnt_undone)
        self.learnt.again.connect(self.learn_again_requested)
        column.addWidget(self.learnt)
        column.addSpacing(8)
        self._add_switches(column, "OLHAR", EYES)
        self._add_switches(column, "NA TELA", SCREEN)
        self._add_switches(column, "DESEMPENHO", LIGHT)

        self._heading(column, "NO DIA A DIA")
        self.daily_switches: dict[str, OptionSwitch] = {}
        for name, title, help_text in DAILY:
            switch = OptionSwitch(title, help_text)
            switch.clicked.connect(lambda checked, n=name: self._on_daily(n, checked))
            column.addWidget(switch)
            self.daily_switches[name] = switch
        self.setup_button = QPushButton("Refazer o passo a passo")
        self.setup_button.clicked.connect(self.start_setup)
        column.addWidget(self.setup_button)
        self.forget_button = QPushButton("Esquecer celulares")
        self.forget_button.setToolTip("Será preciso ler o QR code de novo")
        self.forget_button.setEnabled(False)
        self.forget_button.clicked.connect(self.forget_requested)
        column.addWidget(self.forget_button)
        column.addSpacing(12)

        self.move_combo = self._combo(
            column,
            "Mover-se pela tela",
            (
                ("A mão vale a tela inteira", "hand"),
                ("Só com os olhos", "eyes"),
                ("O foco salta de botão em botão", "focus"),
                ("Empurrar o cursor", "push"),
            ),
        )
        self.eyes_button = QPushButton("Calibrar o olhar")
        self.eyes_button.setToolTip("Um minuto seguindo um ponto na tela")
        self.eyes_button.clicked.connect(self.eyes_requested)
        column.addWidget(self.eyes_button)
        column.addSpacing(12)
        self.hand_combo = self._combo(
            column,
            "Mão de controle",
            (("Qualquer uma", "any"), ("Direita", "right"), ("Esquerda", "left")),
        )
        self.monitor_combo = self._combo(column, "Monitor controlado", self._monitors())
        self.defaults_button = QPushButton("Restaurar pa&drões")
        self.defaults_button.clicked.connect(self._restore_defaults)
        column.addWidget(self.defaults_button)
        note = _label("Volta os ajustes e os recursos. Seu treino é mantido.", "muted", wrap=True)
        note.setStyleSheet("font-size: 11px;")
        column.addWidget(note)
        column.addSpacing(12)
        self.version_label = _label(f"airken {__version__}", "muted")
        column.addWidget(self.version_label)
        self.check_button = QPushButton("Procurar versão nova")
        self.check_button.clicked.connect(self.update_check_requested)
        column.addWidget(self.check_button)
        column.addStretch(1)

        app = QGuiApplication.instance()
        app.screenAdded.connect(self._refresh_monitors)
        app.screenRemoved.connect(self._refresh_monitors)
        self.move_combo.currentIndexChanged.connect(self._on_move)
        self.hand_combo.currentIndexChanged.connect(self._on_hand)
        self.monitor_combo.currentIndexChanged.connect(self._on_monitor)
        return page

    def _add_slider(self, column: QVBoxLayout, spec) -> None:
        name, _, title, help_text, (low, high, scale), ends, _ = spec
        head = QHBoxLayout()
        label = _label(title)
        label.setStyleSheet("font-weight: 600;")
        head.addWidget(label)
        head.addStretch(1)
        value = _label("", "muted")
        head.addWidget(value)
        column.addLayout(head)
        explanation = _label(help_text, "muted", wrap=True)
        explanation.setStyleSheet("font-size: 11px;")
        column.addWidget(explanation)
        control = QSlider(Qt.Orientation.Horizontal)
        control.setRange(round(low * scale), round(high * scale))
        control.setPageStep(max(round((high - low) * scale / 10), 1))
        control.setAccessibleName(title)
        control.setAccessibleDescription(help_text)
        control.valueChanged.connect(lambda position, s=spec: self._on_slider(s, position))
        column.addWidget(control)
        row = QHBoxLayout()
        for index, text in enumerate(ends):
            end = _label(text, "faint")
            if index:
                row.addStretch(1)
            row.addWidget(end)
        column.addLayout(row)
        column.addSpacing(12)
        self.sliders[name] = control
        self.slider_values[name] = value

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
        """Relê o Config nos controles (por exemplo, depois do treino)."""
        gestures = self.config.gestures
        values = (
            (self.move_combo, max(self.move_combo.findData(gestures.move), 0)),
            (self.hand_combo, max(self.hand_combo.findData(gestures.control_side), 0)),
            (self.lock_combo, self._lock_index()),
            (self.monitor_combo, max(self.monitor_combo.findData(self.config.desktop.monitor), 0)),
        )
        for box, index in values:
            box.blockSignals(True)
            box.setCurrentIndex(index)
            box.blockSignals(False)
        for name, section, _, _, (_, _, scale), _, text in SLIDERS:
            control = self.sliders[name]
            control.blockSignals(True)
            control.setValue(round(getattr(getattr(self.config, section), name) * scale))
            control.blockSignals(False)
            self.slider_values[name].setText(text(control.value() / scale))
        self.gestures_page.reload()
        self.custom_page.comfort.reload()
        for name, section, *_ in SWITCHES:
            value = getattr(getattr(self.config, section), name)
            self.shortcut_switches[name].setChecked(value)
        self.voice_switch.setChecked(self.config.voice.enabled)
        for name, switch in self.daily_switches.items():
            switch.setChecked(getattr(self.config.startup, name))
        # O treino é o que mais muda a experiência: fica em destaque até ser feito.
        _tone(self.train_button, "" if gestures.trained else "primary")
        self.train_button.setToolTip(
            "Refazer o treino" if gestures.trained else "Leva um minuto e facilita muito o clique"
        )

    def _lock_index(self) -> int:
        minutes = self.config.presence.lock_minutes
        near = min(LOCK_AFTER, key=lambda item: abs(item[1] - minutes))
        return LOCK_AFTER.index(near)

    def _changed(self) -> None:
        self._debounce.start()

    def _on_move(self) -> None:
        if self.move_combo.currentData() == "eyes":
            self.eyes_requested.emit()  # quem liga é o fim da calibração
            return
        self.config.gestures.move = self.move_combo.currentData()
        self._changed()

    def _on_hand(self) -> None:
        self.config.gestures.control_side = self.hand_combo.currentData()
        self._changed()

    def _on_monitor(self) -> None:
        self.config.desktop.monitor = self.monitor_combo.currentData()
        self._changed()

    def _on_slider(self, spec, position: int) -> None:
        name, section, _, _, (_, _, scale), _, text = spec
        value = position / scale
        setattr(getattr(self.config, section), name, value)
        self.slider_values[name].setText(text(value))
        self._changed()

    def _on_shortcut(self, section: str, name: str, checked: bool) -> None:
        setattr(getattr(self.config, section), name, checked)
        self._changed()

    def _on_voice(self, checked: bool) -> None:
        self.config.voice.enabled = checked
        self.voice_changed.emit()

    def _choose_flyboard(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Pasta do Flyboard")
        if folder:
            self.config.voice.flyboard = folder
            self.config.voice.enabled = True
            self.voice_switch.setChecked(True)
            self.voice_changed.emit()

    def set_voice_status(self, text: str) -> None:
        self.voice_status.setText(text)
        self.voice_status.setVisible(bool(text))

    def set_learnt(self, changes: list[tuple[str, str]], fixed: bool) -> None:
        self.learnt.set_changes(changes if self.config.gestures.learn else [], fixed)

    def _on_daily(self, name: str, checked: bool) -> None:
        setattr(self.config.startup, name, checked)
        self.startup_changed.emit()

    def _restore_defaults(self) -> None:
        defaults = {"gestures": GestureConfig(), "assist": AssistConfig(), "eyes": EyesConfig()}
        for name, section, *_ in SLIDERS:
            setattr(getattr(self.config, section), name, getattr(defaults[section], name))
        # As ações que a pessoa escolheu para as poses ficam: são dela, não um ajuste
        chosen = {name: getattr(self.config.stage, name) for name in CHOSEN}
        profiles.apply(self.config, "full")
        for name, action in chosen.items():
            setattr(self.config.stage, name, action)
        defaults |= {"stage": StageConfig(), "presence": PresenceConfig(), "voice": VoiceConfig()}
        defaults["vision"] = VisionConfig()
        self.config.presence.lock_minutes = defaults["presence"].lock_minutes
        for name, section, *_ in SWITCHES:
            setattr(getattr(self.config, section), name, getattr(defaults[section], name))
        self.reload_config()
        self._changed()

    # --- meus gestos e passo a passo ---

    def show_gestures(self, shown: bool = True) -> None:
        self._show_page(self.gestures_page if shown else self.body)
        if shown:
            self.gestures_page.reload()  # uma macro pode ter mudado de nome

    def show_custom(self, shown: bool = True) -> None:
        self._show_page(self.custom_page if shown else self.body)

    def _show_page(self, page: QWidget) -> None:
        self._page_shown = page
        self.gestures_button.setChecked(page is self.gestures_page)
        self.custom_button.setChecked(page is self.custom_page)
        if not self.setup.step:
            self.views.setCurrentWidget(page)

    def _on_look(self) -> None:
        before = theme.ACCENT
        if theme.apply(self.config.look):
            if theme.ACCENT != before:
                self.setStyleSheet(theme.style())
                self.custom_page.restyle()
            self.look_changed.emit()
            self._changed()

    def _on_macro_removed(self, macro: str) -> None:
        """Os gestos que a chamavam ficam sem ação, em vez de rodar outra com o mesmo número."""
        for name in CHOSEN:
            if getattr(self.config.stage, name) == macro:
                setattr(self.config.stage, name, "")
        self.gestures_page.reload()
        self._changed()

    def start_setup(self) -> None:
        self.setup.go("profile")

    def _practise(self) -> None:
        if self._phase != "streaming":
            self.show_error("Conecte o celular para praticar.")
            return
        self.setup.alone = True
        self.setup.go("practice")

    def _teach(self) -> None:
        if self._phase != "streaming":
            self.show_error("Conecte o celular para ensinar um gesto.")
            return
        self.control_toggled.emit(False)  # a mão vai fazer poses, não mandar no Windows
        self.gestures_page.start_teaching()

    def _on_profile(self) -> None:
        self.reload_config()
        self._changed()

    def _on_setup_step(self, step: str) -> None:
        guided = step != "" and not self.setup.alone
        self.setup_bar.setVisible(guided)
        self.gestures_button.setVisible(not step)
        self.custom_button.setVisible(not step)
        if guided:
            self.trail.set_index(SETUP_STEPS.index(step))
        if step in ("connect", "train", ""):
            self.views.setCurrentWidget(self.body if step else self._page_shown)
        else:
            self.views.setCurrentWidget(self.setup)
        self.tabs.setVisible(step not in ("connect", "train") and not self._training)
        if step == "connect" and self._phase == "streaming":
            self.setup.go("place")
        elif step == "train":
            self._start_training("train")

    def _on_setup_finished(self) -> None:
        if self._training:
            self._cancel_training()
        self.config.setup.done = True
        self._changed()

    # --- controle, treino e gravação ---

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
        self.train_button.setEnabled(ready)
        self.custom_page.comfort.set_ready(ready)
        self.custom_page.progress.set_ready(ready)
        self.latency_button.setEnabled(ready)
        self.record_button.setEnabled(ready)
        self.recording_box.setVisible(self.dock.record.active and not streaming)
        self._update_badge()

    def _start_training(self, course: str) -> None:
        self.training.set_course(course)
        if course == "comfort":
            self.custom_page.comfort.remember()
            if not self.setup.step:
                self.views.setCurrentWidget(self.body)
            self.comfort_requested.emit()
        else:
            self.training_requested.emit()

    def set_training(self, step: str, progress: float, message: str) -> None:
        if not step:
            self._close_training()
            return
        self.training.set_training(step, progress, message)
        if not self._training:
            self._show_training(True)
            self.training.cancel_button.setFocus()
        if step == "done":
            self.reload_config()

    def _show_training(self, shown: bool) -> None:
        self._training = shown
        # O espaço vai para o texto grande
        self.tabs.setVisible(not shown and self.setup.step not in ("connect", "train"))
        self.live_page.show_training(shown)

    def _close_training(self) -> None:
        if not self._training:
            return
        self.training.reset()
        self._show_training(False)
        self.reload_config()
        if not self.setup.step:
            self.views.setCurrentWidget(self._page_shown)  # o teste de conforto veio de lá
        if self.setup.step == "train" and self._phase == "streaming":
            self.setup.go("practice")

    def _cancel_training(self) -> None:
        self._close_training()
        self.training_cancelled.emit()

    def _escape(self) -> None:
        if self.setup.step == "practice":
            self.setup.leave_practice()
            return
        if self.views.currentWidget() is self.gestures_page:
            self.gestures_page.go_back()
            return
        if self.views.currentWidget() is self.custom_page:
            self.show_custom(False)
            return
        if not self._training:
            return
        if self.training.active:
            self._cancel_training()
        else:
            self._close_training()

    def set_recording(self, active: bool, seconds: float, frames: int, marks: int) -> None:
        changed = active != self.dock.record.active
        self.dock.record.set_recording(active, seconds, frames, marks)
        self._update_enabled()
        if changed:
            self.live_page.refresh()

    def set_recording_saved(self, path: str) -> None:
        self.dock.record.set_saved(path)
        self.live_page.refresh()

    def set_mark_hotkey(self, available: bool, key: str) -> None:
        self.dock.record.set_mark_hotkey(available, key)

    # --- dados do pipeline ---

    def set_paired(self, paired: bool) -> None:
        """Um celular já conhecido só precisa abrir a página, sem ler o QR de novo."""
        self._paired = paired
        self.connect_title.setText("Abra o airken no celular" if paired else "Conecte o celular")
        self.forget_button.setEnabled(paired)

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
            "waiting": "Toque no ícone do airken na tela inicial, ou reabra a página. "
            "O QR code só é preciso para outro celular ou se a rede mudou."
            if self._paired
            else "Leva menos de um minuto e não precisa instalar nada no celular.",
            "connecting": "Celular encontrado. Estabelecendo o vídeo…",
            "streaming": "",
            "error": "Não foi possível receber o vídeo.",
        }
        self.connect_message.setText(status.message or messages[status.phase])
        _tone(self.connect_message, "alert" if status.phase == "error" else "")

        limit = GOOD_FPS if self._slow_camera else SLOW_FPS
        self._slow_camera = status.phase == "streaming" and 0 < status.fps < limit
        self._slow_camera = self._slow_camera and not status.resting
        self.dock.hint.setText(
            f"Câmera a {status.fps:.0f} quadros/s: mais luz de frente deixa o cursor mais fluido"
            if self._slow_camera
            else ""
        )
        self.dock.hint.setVisible(self._slow_camera)

        if status.phase == "streaming":
            self.stack.setCurrentWidget(self.live_page)
            if self.setup.step == "connect":
                self.setup.go("place")
        else:
            if self._training and self.training.active:
                self._cancel_training()  # sem vídeo não há o que aprender
            else:
                self._close_training()
            self.stack.setCurrentWidget(self.connect_page)
            if self.setup.alone:
                self.setup.finish()
            elif self.setup.step in ("place", "train", "practice"):
                self.setup.go("connect")
            if previous == "streaming":
                self.preview.clear()
                self.set_stats(PipelineStats())
        self._update_enabled()

    def set_preview(self, image: np.ndarray, hand_frame: HandFrame | None) -> None:
        # Sem janela visível não há por que copiar e espelhar quadros.
        if self._phase != "streaming" or not self.isVisible() or self.isMinimized():
            return
        if self.views.currentWidget() is self.body:
            self.preview.set_frame(image, hand_frame)
        elif self.views.currentWidget() is self.gestures_page and hand_frame is not None:
            self.gestures_page.set_hands(hand_frame)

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
        _tone(self.emergency_label, "" if available else "alert")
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
