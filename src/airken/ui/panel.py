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

from airken.config import (
    AssistConfig,
    BigConfig,
    Config,
    GestureConfig,
    PresenceConfig,
    StageConfig,
    VoiceConfig,
)
from airken.types import CaptureStatus, EngineState, HandFrame, Mode, PipelineStats

from . import theme
from .live import LivePage
from .screens import ordered_screens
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

TIP = (
    "Apoie o cotovelo na mesa ou na cadeira e deixe a mão baixa: cansa bem menos. "
    "O cursor é relativo, como num touchpad, então a mão vale em qualquer lugar."
)

GUIDE = (
    (
        "Cursor",
        (
            ("Palma aberta por 0,5 s", "Ativa o controle"),
            ("Mão relaxada em movimento", "Empurra o cursor, como o dedo num touchpad"),
            (
                "Pinça polegar + indicador",
                "Clica, arrasta e redimensiona pela borda. Após o treino, não precisa ser perfeita",
            ),
            ("Polegar na lateral do indicador", "Mira fina: cursor lento, com lupa"),
            ("Movimento rápido e curto", "Pula para o botão seguinte daquele lado"),
            ("Toque de polegar no médio, dedos esticados", "Botão direito"),
            (
                "Dois dedos juntos",
                "Rola com embalo, como no celular. Separe os dedos para voltar a apontar",
            ),
            ("Baixar a mão para fora da imagem", "Desativa; o cursor fica onde estava"),
        ),
    ),
    (
        "Anel: segure polegar e médio",
        (
            ("Vá na direção e solte", "Abre o app ou faz a ação daquele lado"),
            ("Para cima e solte logo", "Volta para a janela anterior"),
            ("Para cima e espere", "Mostra as janelas abertas"),
            ("Para baixo", "Ações: copiar, colar, botões numerados, arranjos, volume"),
            ("Para a esquerda", "Falar um comando, com a voz ligada em Recursos"),
            ("Solte no meio", "O anel fica aberto para escolher com calma"),
            ("Gire a mão, como num botão", "Volume. Leve a mão ao lado: brilho, zoom, tempo"),
            ("Fechar a mão ou puxá-la para si", "Cancela"),
            ("Pinça segurada numa pergunta", "Aprova enviar, apagar ou comprar"),
        ),
    ),
    (
        "Duas mãos: uma segura, a outra age",
        (
            ("Apoio aberto + pinça da outra", "Move a janela, de qualquer ponto dela"),
            ("Apoio aberto que se fecha", "A outra mão seleciona texto, sem pinçar"),
            ("Apoio com dois dedos", "Subir e descer a outra mão dá zoom"),
        ),
    ),
    (
        "Junto do teclado",
        (
            ("Dois toques do polegar num dedo", "Um atalho por dedo, sem erguer a palma"),
            ("Virar o rosto para outra janela", "O teclado passa para ela"),
        ),
    ),
    (
        "Assistente",
        (
            ("Só o mínimo esticado", "Painel rápido: hora, música, bateria e timers"),
            ("“Timer de dez minutos”", "Conta o tempo e avisa"),
            ("“Me lembra às 15h30 de ligar para a Ana”", "Guarda um lembrete"),
            ("“Ensina a rotina estudo”… “pronto”", "Guarda programas, janelas e som de agora"),
            ("“Modo estudo”", "Deixa tudo como naquela hora"),
        ),
    ),
    (
        "Objetos",
        (
            ("Três dedos, sem o mínimo", "Pega o que está selecionado; de novo, solta ali"),
            ("Com algo na mão: peteleco para o lado", "Joga na janela ou no monitor de lá"),
            ("Com algo na mão: peteleco para cima", "Manda para o celular; para baixo, guarda"),
            ("Indicador e mínimo", "Desenha na tela: a pinça risca, a mão fechada apaga"),
            ("Anel: Ações, depois Objetos", "Bandeja, mostrar um papel à câmera, celular"),
        ),
    ),
    (
        "Conforme o app",
        (
            ("Vídeo em tela cheia: dois dedos para cima / baixo", "Volume"),
            ("Vídeo em tela cheia: dois dedos para os lados", "Avança ou volta"),
            ("Navegador: peteleco de dois dedos para os lados", "Página anterior ou seguinte"),
            ("Apresentação: peteleco de dois dedos para os lados", "Troca de slide"),
            ("Campo de texto: palma parada por 1 s", "Ditado por voz do Windows"),
        ),
    ),
    (
        "Janelas",
        (
            ("Fechar a mão de uma vez", "Agarra a janela"),
            ("Levar até a borda ou o canto e soltar", "Encaixa onde a prévia mostra"),
            ("Lançar para cima / baixo", "Maximiza / minimiza"),
            ("Lançar para os lados", "Encaixa à esquerda ou direita"),
            ("Segurar no canto superior direito", "Fecha a janela (cerca de 1 s)"),
        ),
    ),
    (
        "Comandos grandes",
        (
            ("Palma aberta varrendo para os lados", "Troca de janela"),
            ("Palma aberta varrendo para cima", "Mostra todas as janelas"),
            ("Palma aberta varrendo para baixo", "Vai para a área de trabalho"),
            ("Palma parada por 1 s", "Toca ou pausa a mídia"),
            ("Olhar para fora da tela", "Pausa o controle"),
            ("Extra: dois punhos afastando / aproximando", "Redimensiona a janela"),
            ("Extra: duas pinças afastando / aproximando", "Zoom"),
            ("Extra: braços cruzados", "Pausa ou retoma"),
            ("Extra: braço erguido", "Mostra todas as janelas"),
            ("Extra: inclinar-se para a frente ou para trás", "Zoom"),
        ),
    ),
)

# (campo de config.big, título, explicação)
BIG = (
    ("context", "Gestos conforme o app", "No vídeo, dois dedos mudam volume e tempo"),
    ("palm", "Mão inteira", "Varrer ou segurar a palma aberta"),
    ("head", "Cabeça", "Olhar para fora da tela pausa o controle"),
    ("two_hands", "Duas mãos", "Redimensionar e dar zoom"),
    ("body", "Braços e corpo", "Braços cruzados, braço erguido, inclinar-se"),
)

# (campo, seção, título, explicação)
SHORTCUTS = (
    ("ring", "stage", "Anel de atalhos", "Segurar polegar e médio abre apps e ações"),
    ("flick", "gestures", "Petelecos", "Um movimento rápido pula de botão em botão"),
    ("fine", "gestures", "Mira fina", "Polegar na lateral do indicador deixa o cursor lento"),
    ("learn", "gestures", "Aprender com o uso", "Ajusta pinça e velocidade aos seus acertos"),
    ("usual", "assist", "Lugares de costume", "Prefere onde você já clica em cada programa"),
    ("zones", "stage", "Encaixes", "Mostra onde a janela vai ficar ao arrastá-la"),
    ("glance", "stage", "Começar onde olho", "Teste: o cursor nasce do lado do rosto"),
)

LIMBS = (
    ("dial", "stage", "Botão giratório", "Com o anel aberto, gire a mão: volume, brilho, zoom"),
    ("support", "stage", "Mão de apoio", "A outra mão parada muda o que esta faz"),
    ("gaze", "stage", "Olhar escolhe a janela", "Virar o rosto leva o teclado para lá"),
    ("desk", "stage", "Atalhos na mesa", "Dois toques do polegar, com a mão apoiada"),
)

ASSISTANT = (
    ("pause", "presence", "Pausar ao sair", "Para a música ou o vídeo 10 s depois"),
    ("lock", "presence", "Bloquear ao sair", "Avisa 15 s antes; volta com a sua senha"),
    ("resume", "presence", "Retomar ao voltar", "Continua o que ele pausou e mostra o painel"),
    ("rest", "presence", "Lembrar de descansar", "Um aviso discreto, também sobre a postura"),
    ("speak", "voice", "Responder falando", "Voz do Windows, curta, para timers e respostas"),
)
LOCK_AFTER = (("1 minuto", 1.0), ("2 minutos", 2.0), ("5 minutos", 5.0), ("10 minutos", 10.0))

SCREEN = (
    ("beacon", "stage", "Sinal no alto", "Um ponto: vendo a mão, pausado ou ouvindo"),
    ("trail", "stage", "Rastro", "Uma linha curta segue os movimentos rápidos"),
    ("hints", "stage", "Dicas", "Lembra um gesto até você já o usar"),
    ("lens", "stage", "Lupa", "Amplia botões minúsculos quando a mão para neles"),
    ("sounds", "stage", "Sons", "Um toque curto ao escolher ou cancelar"),
)

# (campo de config.stage, pose)
POSES = (
    ("horns", "Indicador e mínimo esticados"),
    ("three", "Três dedos, sem o mínimo"),
    ("pinky", "Só o mínimo esticado"),
)
# (campo de config.stage, dedo)
TAPS = (
    ("tap_index", "No indicador"),
    ("tap_middle", "No médio"),
    ("tap_ring", "No anelar"),
    ("tap_pinky", "No mínimo"),
)
POSE_ACTIONS = (
    ("Nada", ""),
    ("Falar", "do:listen"),
    ("Mostrar janelas", "do:windows"),
    ("Numerar botões", "do:labels"),
    ("Mostrar o painel rápido", "do:panel"),
    ("Pegar ou soltar", "obj:take"),
    ("Desenhar na tela", "do:draw"),
    ("Mostrar à câmera", "obj:scan"),
    ("Abrir a bandeja", "do:tray"),
    ("Mandar para o celular", "obj:phone"),
    ("Janela anterior", "do:last-window"),
    ("Tocar ou pausar", "act:play_pause"),
    ("Sem som", "key:mute"),
    ("Capturar a tela", "key:win+shift+s"),
    ("Copiar", "key:ctrl+c"),
    ("Colar", "key:ctrl+v"),
    ("Desfazer", "key:ctrl+z"),
    ("Tela cheia", "key:f11"),
    ("Enter", "key:enter"),
    ("Esc", "key:esc"),
)

# (campo de config.startup, título, explicação)
DAILY = (
    ("with_windows", "Iniciar com o Windows", "Abre escondido, perto do relógio"),
    ("control_on_connect", "Ligar ao conectar", "O controle liga quando o celular conecta"),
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
    training_cancelled = Signal()
    record_toggled = Signal(bool)
    mark_requested = Signal()
    open_recordings_requested = Signal()
    latency_test_requested = Signal()
    startup_changed = Signal()
    voice_changed = Signal()
    forget_requested = Signal()
    routine_requested = Signal(str, str)  # save, forget ou run; nome
    config_changed = Signal()
    closing = Signal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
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
        self.train_button.clicked.connect(self.training_requested)
        self.latency_button.clicked.connect(self.latency_test_requested)
        record = self.dock.record
        record.record_toggled.connect(self.record_toggled)
        record.mark_requested.connect(self.mark_requested)
        record.open_requested.connect(self.open_recordings_requested)
        self.training.cancel_requested.connect(self._cancel_training)
        self.training.retry_requested.connect(self.training_requested)
        self.training.closed.connect(self._close_training)
        layout.addLayout(body, 1)
        self.setCentralWidget(root)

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
        tabs.setAccessibleName("Guia de gestos e ajustes")
        tabs.addTab(self._scroll(self._build_guide()), "&Gestos")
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

    def _build_guide(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(14, 12, 14, 12)
        column.setSpacing(0)
        tip = _frame("tip")
        box = QVBoxLayout(tip)
        box.setContentsMargins(10, 8, 10, 8)
        text = _label(TIP, wrap=True)
        text.setStyleSheet("font-size: 12px;")
        box.addWidget(text)
        column.addWidget(tip)
        for title, gestures in GUIDE:
            header = _label(title.upper(), "section")
            header.setStyleSheet(f"color: {theme.ACCENT}; padding: 14px 0 6px 0;")
            column.addWidget(header)
            for gesture, action in gestures:
                name = _label(gesture, wrap=True)
                name.setStyleSheet("font-weight: 600;")
                effect = _label(action, "muted", wrap=True)
                effect.setStyleSheet("font-size: 12px; padding-bottom: 8px;")
                column.addWidget(name)
                column.addWidget(effect)
        column.addStretch(1)
        return page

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
        header.setStyleSheet(f"color: {theme.ACCENT}; padding-bottom: 4px;")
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

    def _add_switches(self, column: QVBoxLayout, heading: str, group) -> None:
        self._heading(column, heading)
        for name, section, title, help_text in group:
            switch = OptionSwitch(title, help_text)
            switch.clicked.connect(
                lambda checked, n=name, s=section: self._on_shortcut(s, n, checked)
            )
            column.addWidget(switch)
            self.shortcut_switches[name] = switch
        column.addSpacing(12)

    def _build_features(self) -> QWidget:
        """O que o airken sabe fazer, para ligar e desligar."""
        page, column = self._page()
        self.shortcut_switches: dict[str, OptionSwitch] = {}
        self._add_switches(column, "ATALHOS", SHORTCUTS)
        self._add_switches(column, "CORPO", LIMBS)

        self._add_switches(column, "ASSISTENTE", ASSISTANT)
        self.lock_combo = self._combo(column, "Bloquear depois de", LOCK_AFTER)
        self.lock_combo.currentIndexChanged.connect(self._on_lock_after)
        self._build_routines(column)

        self._heading(column, "COMANDOS GRANDES")
        self.big_switches: dict[str, OptionSwitch] = {}
        for name, title, help_text in BIG:
            switch = OptionSwitch(title, help_text)
            switch.clicked.connect(lambda checked, n=name: self._on_big(n, checked))
            column.addWidget(switch)
            self.big_switches[name] = switch
        column.addSpacing(12)

        self.pose_combos: dict[str, QComboBox] = {}
        for heading, group in (("DOIS TOQUES DO POLEGAR", TAPS), ("SUAS POSES", POSES)):
            self._heading(column, heading)
            for name, title in group:
                box = self._combo(column, title, POSE_ACTIONS)
                box.currentIndexChanged.connect(lambda _, n=name: self._on_pose(n))
                self.pose_combos[name] = box
            column.addSpacing(2)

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

        self._add_switches(column, "NA TELA", SCREEN)

        self._heading(column, "NO DIA A DIA")
        self.daily_switches: dict[str, OptionSwitch] = {}
        for name, title, help_text in DAILY:
            switch = OptionSwitch(title, help_text)
            switch.clicked.connect(lambda checked, n=name: self._on_daily(n, checked))
            column.addWidget(switch)
            self.daily_switches[name] = switch
        self.forget_button = QPushButton("Esquecer celulares")
        self.forget_button.setToolTip("Será preciso ler o QR code de novo")
        self.forget_button.setEnabled(False)
        self.forget_button.clicked.connect(self.forget_requested)
        column.addWidget(self.forget_button)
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
        column.addStretch(1)

        app = QGuiApplication.instance()
        app.screenAdded.connect(self._refresh_monitors)
        app.screenRemoved.connect(self._refresh_monitors)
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
            end = _label(text, "muted")
            end.setStyleSheet(f"font-size: 11px; color: {theme.FAINT};")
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
            (self.hand_combo, max(self.hand_combo.findData(gestures.control_side), 0)),
            (self.lock_combo, self._lock_index()),
            (self.monitor_combo, max(self.monitor_combo.findData(self.config.desktop.monitor), 0)),
            *(
                (box, max(box.findData(getattr(self.config.stage, name)), 0))
                for name, box in self.pose_combos.items()
            ),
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
        for name, switch in self.big_switches.items():
            switch.setChecked(getattr(self.config.big, name))
        for name, section, *_ in (*SHORTCUTS, *LIMBS, *ASSISTANT, *SCREEN):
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

    def _on_big(self, name: str, checked: bool) -> None:
        setattr(self.config.big, name, checked)
        self._changed()

    def _on_shortcut(self, section: str, name: str, checked: bool) -> None:
        setattr(getattr(self.config, section), name, checked)
        self._changed()

    def _on_pose(self, name: str) -> None:
        setattr(self.config.stage, name, self.pose_combos[name].currentData())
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

    def _on_daily(self, name: str, checked: bool) -> None:
        setattr(self.config.startup, name, checked)
        self.startup_changed.emit()

    def _restore_defaults(self) -> None:
        defaults = {"gestures": GestureConfig(), "assist": AssistConfig()}
        for name, section, *_ in SLIDERS:
            setattr(getattr(self.config, section), name, getattr(defaults[section], name))
        for name, _, _ in BIG:
            setattr(self.config.big, name, getattr(BigConfig(), name))
        defaults |= {"stage": StageConfig(), "presence": PresenceConfig(), "voice": VoiceConfig()}
        self.config.presence.lock_minutes = defaults["presence"].lock_minutes
        for name, section, *_ in (*SHORTCUTS, *LIMBS, *ASSISTANT, *SCREEN):
            setattr(getattr(self.config, section), name, getattr(defaults[section], name))
        self.reload_config()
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
        self.latency_button.setEnabled(ready)
        self.record_button.setEnabled(ready)
        self.recording_box.setVisible(self.dock.record.active and not streaming)
        self._update_badge()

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
        self.tabs.setVisible(not shown)  # o espaço vai para o texto grande
        self.live_page.show_training(shown)

    def _close_training(self) -> None:
        if not self._training:
            return
        self.training.reset()
        self._show_training(False)
        self.reload_config()

    def _cancel_training(self) -> None:
        self._close_training()
        self.training_cancelled.emit()

    def _escape(self) -> None:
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
        self.connect_message.setStyleSheet(
            f"color: {theme.WARN};" if status.phase == "error" else ""
        )

        limit = GOOD_FPS if self._slow_camera else SLOW_FPS
        self._slow_camera = status.phase == "streaming" and 0 < status.fps < limit
        self.dock.hint.setText(
            f"Câmera a {status.fps:.0f} quadros/s: mais luz de frente deixa o cursor mais fluido"
            if self._slow_camera
            else ""
        )
        self.dock.hint.setVisible(self._slow_camera)

        if status.phase == "streaming":
            self.stack.setCurrentWidget(self.live_page)
        else:
            if self._training and self.training.active:
                self._cancel_training()  # sem vídeo não há o que aprender
            else:
                self._close_training()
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
