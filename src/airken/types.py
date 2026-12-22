"""Contratos entre os módulos. Nenhum módulo importa outro; todos importam daqui.

Convenções:
- Tempo: segundos de ``time.perf_counter()`` no PC.
- Imagem: coordenadas normalizadas 0..1, y para baixo, já ESPELHADAS (a mão que vai
  para a direita do usuário aumenta x). O espelhamento acontece só no tracker.
- Tela: coordenadas normalizadas 0..1 do monitor controlado; (0, 0) é o canto superior
  esquerdo. Só ``desktop`` converte para pixels físicos e só ``ui`` para pixels lógicos.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, Protocol

import numpy as np


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    image: np.ndarray  # RGB uint8 (h, w, 3), sem espelhar, já em pé
    seq: int
    t_recv: float  # quando o quadro decodificado ficou disponível no PC


@dataclass(frozen=True, slots=True, eq=False)
class Hand:
    side: Literal["left", "right"]  # mão real do usuário
    score: float
    points: np.ndarray  # float32 (21, 2), imagem normalizada e espelhada
    world: np.ndarray  # float32 (21, 3), metros, origem no centro da mão, x espelhado


@dataclass(frozen=True, slots=True, eq=False)
class HandFrame:
    seq: int
    t: float  # t_recv do quadro de origem; base de tempo dos gestos
    aspect: float  # largura / altura da imagem
    hands: tuple[Hand, ...] = ()
    t_done: float = 0.0  # fim da inferência


@dataclass(frozen=True, slots=True)
class Face:
    yaw: float  # graus; + = rosto virado para a direita do usuário
    pitch: float  # graus; + = para cima
    roll: float  # graus; + = cabeça inclinada para a direita do usuário
    x: float  # centro do rosto, imagem espelhada
    y: float
    size: float  # altura do rosto em alturas de imagem
    # 0..1, só lidos quando a cabeça move o cursor
    blink: float = 0.0  # os dois olhos fechados
    mouth: float = 0.0  # boca aberta
    # Olho direito e olho esquerdo: íris para a direita da pessoa, para baixo e abertura da
    # pálpebra, em larguras do olho
    eyes: tuple[float, ...] = ()


@dataclass(frozen=True, slots=True, eq=False)
class BodyFrame:
    """Rosto e corpo, lidos poucas vezes por segundo em outra thread."""

    t: float  # t_recv do quadro de origem
    aspect: float
    face: Face | None = None
    # float32 (33, 3) do MediaPipe Pose: x, y espelhados e visibilidade. Os índices seguem o
    # corpo real do usuário (11 = ombro esquerdo dele).
    pose: np.ndarray | None = None
    people: tuple[np.ndarray, ...] = ()  # todos os corpos à vista, quando se pediu mais de um


class Mode(Enum):
    IDLE = "idle"  # sem controle; esperando a palma aberta
    ARMING = "arming"  # palma aberta detectada, enchendo o progresso
    POINTING = "pointing"
    PINCHING = "pinching"  # botão esquerdo pressionado (clique ou arraste)
    SCROLLING = "scrolling"
    GRABBING = "grabbing"  # punho segurando uma janela
    CLOSING = "closing"  # janela no canto superior direito, enchendo o progresso
    CHOOSING = "choosing"  # polegar no médio: toque é botão direito, segurar abre o anel


@dataclass(frozen=True, slots=True)
class EngineState:
    """Retrato para a interface desenhar."""

    mode: Mode = Mode.IDLE
    cursor: tuple[float, float] | None = None  # tela normalizada
    progress: float = 0.0  # 0..1, em ARMING, CLOSING e CHOOSING
    pinch: float = 0.0  # 0 aberto .. 1 pinçado; antecipa o clique visualmente
    fine: bool = False  # mira fina: o cursor anda bem mais devagar
    step: bool = False  # sem cursor: o foco salta de elemento em elemento


class Direction(Enum):
    UP = "up"  # maximizar
    DOWN = "down"  # minimizar
    LEFT = "left"  # encaixar à esquerda
    RIGHT = "right"  # encaixar à direita


# --- Comandos: gestos -> desktop. O motor não sabe nada sobre janelas. ---


@dataclass(frozen=True, slots=True)
class MoveTo:
    x: float
    y: float
    exact: bool = False  # salto: o cursor vai exatamente ali, sem curva nem correção de mira


@dataclass(frozen=True, slots=True)
class ButtonDown:
    x: float
    y: float
    button: Literal["left", "right"] = "left"
    plain: bool = False  # exatamente ali, sem ímã: o começo de uma seleção de texto


@dataclass(frozen=True, slots=True)
class ButtonUp:
    x: float
    y: float
    button: Literal["left", "right"] = "left"


@dataclass(frozen=True, slots=True)
class Scroll:
    dx: float  # em "cliques" de roda, fracionário; + rola o conteúdo para a direita
    dy: float  # + rola para cima (mesmo sinal da roda do Windows)


@dataclass(frozen=True, slots=True)
class ScrollStart:
    """Dedos tocaram a página: para o embalo anterior."""


@dataclass(frozen=True, slots=True)
class ScrollEnd:
    """Dedos soltaram a página; a velocidade (cliques/s, sinais de Scroll) vira embalo."""

    vx: float = 0.0
    vy: float = 0.0


@dataclass(frozen=True, slots=True)
class GrabStart:
    x: float
    y: float
    front: bool = False  # sem mirar: a janela ativa, onde quer que ela esteja


@dataclass(frozen=True, slots=True)
class GrabMove:
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class GrabEnd:
    """Solta a janela. ``throw`` preenchido quando a mão soltou com velocidade."""

    x: float
    y: float
    throw: Direction | None = None
    zone: str = ""  # encaixe pedido; veja ``airken.zones``


@dataclass(frozen=True, slots=True)
class CloseGrabbed:
    """Fecha a janela agarrada e encerra o agarre; nenhum GrabEnd vem depois."""


@dataclass(frozen=True, slots=True)
class Flick:
    """Peteleco: a mão correu alguns centímetros e parou. Leva o cursor a um elemento."""

    x: float  # onde o cursor estava, e ficou, durante o movimento
    y: float
    dx: float  # percurso da mão, em metros
    dy: float
    end_x: float  # onde o mesmo movimento deixaria um cursor comum
    end_y: float


@dataclass(frozen=True, slots=True)
class RingStart:
    """O polegar segurou o médio: abre o anel em volta deste ponto."""

    x: float
    y: float


@dataclass(frozen=True, slots=True)
class RingMove:
    """Quanto a mão andou desde o RingStart, em metros; o cursor fica parado."""

    dx: float
    dy: float
    turn: float = 0.0  # graus que a mão girou, + no sentido horário


@dataclass(frozen=True, slots=True)
class RingEnd:
    """Soltou: vale a opção para onde a mão foi. ReleaseAll no lugar dele cancela."""

    dx: float
    dy: float


class Action(Enum):
    NEXT_WINDOW = "next_window"
    PREV_WINDOW = "prev_window"
    TASK_VIEW = "task_view"
    SHOW_DESKTOP = "show_desktop"
    PLAY_PAUSE = "play_pause"
    SEEK_BACK = "seek_back"  # seta esquerda
    SEEK_FORWARD = "seek_forward"  # seta direita
    VOLUME_UP = "volume_up"
    VOLUME_DOWN = "volume_down"
    BACK = "back"  # Alt + seta esquerda
    FORWARD = "forward"
    PREV_SLIDE = "prev_slide"  # Page Up
    NEXT_SLIDE = "next_slide"
    DICTATE = "dictate"  # Win + H, ditado do Windows
    NEXT_TAB = "next_tab"  # Ctrl + Tab
    PREV_TAB = "prev_tab"
    CLOSE_TAB = "close_tab"  # Ctrl + W
    REOPEN_TAB = "reopen_tab"  # Ctrl + Shift + T
    NEXT_TRACK = "next_track"  # teclas de mídia: valem com o player em qualquer lugar
    PREV_TRACK = "prev_track"
    ROTATE = "rotate"  # Ctrl + R, um quarto de volta
    NEXT_FIELD = "next_field"  # Tab
    PREV_FIELD = "prev_field"
    PRESS = "press"  # espaço: aperta o botão em foco
    CONFIRM = "confirm"  # Enter
    CANCEL = "cancel"  # Esc
    UNDO_WINDOW = "undo_window"  # a janela volta para onde estava antes de ser agarrada


@dataclass(frozen=True, slots=True)
class Shortcut:
    """Ação única do sistema, disparada por um gesto grande."""

    action: Action
    times: int = 1  # num vídeo, quantos passos a varredura vale


@dataclass(frozen=True, slots=True)
class Zoom:
    """Ctrl + roda no ponto atual do cursor; + aproxima. Em cliques, fracionário."""

    amount: float
    turn: float = 0.0  # graus que as duas mãos giraram desde o anterior, + no sentido horário


@dataclass(frozen=True, slots=True)
class ResizeStart:
    """Dois punhos seguram a janela sob o ponto."""

    x: float
    y: float


@dataclass(frozen=True, slots=True)
class Resize:
    """Tamanho relativo ao do ResizeStart e deslocamento do centro, em telas."""

    scale_x: float
    scale_y: float
    dx: float = 0.0
    dy: float = 0.0


@dataclass(frozen=True, slots=True)
class Split:
    """A janela da frente e a de trás lado a lado; ``share`` é a parte da esquerda."""

    share: float
    left: bool = True  # a da frente fica à esquerda
    done: bool = False


@dataclass(frozen=True, slots=True)
class ResizeEnd:
    pass


@dataclass(frozen=True, slots=True)
class ReleaseAll:
    """Solta botões e janela sem efeitos (mão perdida, pausa, emergência)."""


Command = (
    MoveTo
    | ButtonDown
    | ButtonUp
    | ScrollStart
    | Scroll
    | ScrollEnd
    | GrabStart
    | GrabMove
    | GrabEnd
    | CloseGrabbed
    | Flick
    | RingStart
    | RingMove
    | RingEnd
    | Shortcut
    | Zoom
    | ResizeStart
    | Resize
    | ResizeEnd
    | Split
    | ReleaseAll
)


@dataclass(frozen=True, slots=True)
class EngineOutput:
    state: EngineState
    commands: tuple[Command, ...] = ()


@dataclass(frozen=True, slots=True)
class CaptureStatus:
    phase: Literal["starting", "waiting", "connecting", "streaming", "error"] = "starting"
    url: str = ""  # URL com token, para o QR code
    message: str = ""  # em português, pronta para mostrar
    width: int = 0
    height: int = 0
    fps: float = 0.0
    resting: bool = False  # o próprio airken pediu menos quadros: não é falta de luz


@dataclass(frozen=True, slots=True)
class PipelineStats:
    fps: float = 0.0
    inference_ms: float = 0.0  # mediana
    pipeline_ms: float = 0.0  # mediana, de Frame.t_recv até o comando executado
    delegate: str = ""  # "GPU" ou "CPU"
    resting: bool = False  # sem mão há um tempo: olhando poucas vezes por segundo


class Scene(Enum):
    """O que está em primeiro plano; decide o que os mesmos poucos gestos fazem."""

    GENERAL = "general"
    BROWSER = "browser"
    VIDEO = "video"  # tela cheia com mídia
    SLIDES = "slides"
    PHOTOS = "photos"  # visualizador de fotos ou PDF em que as setas passam de item


@dataclass(frozen=True, slots=True)
class Context:
    scene: Scene = Scene.GENERAL
    editing: bool = False  # o foco está em um campo de texto
    secret: bool = False  # e é um campo de senha
    field: str = ""  # onde está o teclado: "edit" (uma linha), "button" ou nada disso
    dialog: bool = False  # uma caixa do Windows espera OK ou Cancelar


@dataclass(frozen=True, slots=True)
class Target:
    """Elemento clicável na tela, em coordenadas normalizadas do monitor controlado."""

    x0: float
    y0: float
    x1: float
    y1: float
    kind: str = ""  # button, link, tab, edit, ...

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0


@dataclass(frozen=True, slots=True)
class TargetSet:
    t: float = 0.0  # quando a leitura terminou
    targets: tuple[Target, ...] = ()


@dataclass(frozen=True, slots=True)
class Option:
    """Uma escolha dos menus. ``id`` diz o que fazer; veja ``airken.stage.menus``."""

    id: str
    label: str
    glyph: str = ""  # nome em ``airken.ui.icons``
    path: str = ""  # programa cujo ícone a representa
    window: int = 0  # janela cuja miniatura a representa
    menu: str = ""  # em vez de agir, abre outro menu
    repeat: float = 0.0  # s entre repetições enquanto a mão fica nela


@dataclass(frozen=True, slots=True)
class StageView:
    """O que a interface desenha por cima da tela. ``kind`` vazio = nada."""

    kind: Literal[
        "", "ring", "grid", "labels", "zone", "lens", "ask", "listen", "dial", "draw", "keys",
        "present", "space", "hub", "model", "help", "offer", "album", "place",
        "closer",
    ] = ""  # fmt: skip
    title: str = ""
    center: tuple[float, float] = (0.5, 0.5)  # tela normalizada
    options: tuple[Option, ...] = ()
    selected: int = -1
    hand: tuple[float, float] = (0.0, 0.0)  # para onde a mão foi, em raios do anel
    sticky: bool = False  # aberto sem ninguém segurar: escolhe-se clicando
    boxes: tuple[Target, ...] = ()  # cartões, etiquetas, encaixe ou recorte da lupa
    progress: float = 0.0
    reading: str = ""  # valor do botão giratório por extenso, ou a revisão do desenho
    # Segunda olhada: de onde na tela vem cada cartão, ou a região ampliada (x0, y0, x1, y1).
    # Espaço: (x, y, escala, graus) de cada janela. Visualizador: (volta, altura, tamanho, abertura)
    poses: tuple[tuple[float, float, float, float], ...] = ()


class TargetSource(Protocol):
    """Lê elementos clicáveis em segundo plano; nunca bloqueia quem chama."""

    def look_at(self, x: float, y: float, radius: float) -> None:
        """Pede os alvos em volta de um ponto (raio em alturas de tela). O último vence."""
        ...

    def latest(self) -> TargetSet: ...

    def look_everywhere(self) -> None:
        """Pede os alvos da tela inteira; bem mais lento, para usar de vez em quando."""
        ...

    def everywhere(self) -> TargetSet: ...

    def close(self) -> None: ...


class Desktop(Protocol):
    """Backend do sistema. Chamado só pela thread do pipeline, exceto release_all."""

    def execute(self, command: Command) -> None: ...

    def release_all(self) -> None:
        """Idempotente e seguro de qualquer thread."""
        ...

    def close(self) -> None: ...


@dataclass(slots=True)
class FrameSlot:
    """Guarda só o quadro mais recente: atraso nunca se acumula em fila."""

    _frame: Frame | None = None
    _cond: threading.Condition = field(default_factory=threading.Condition)

    def put(self, frame: Frame) -> None:
        with self._cond:
            self._frame = frame
            self._cond.notify()

    def take(self, timeout: float) -> Frame | None:
        with self._cond:
            if self._frame is None:
                self._cond.wait(timeout)
            frame, self._frame = self._frame, None
            return frame
