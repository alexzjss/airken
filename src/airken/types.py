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


@dataclass(frozen=True, slots=True, eq=False)
class BodyFrame:
    """Rosto e corpo, lidos poucas vezes por segundo em outra thread."""

    t: float  # t_recv do quadro de origem
    aspect: float
    face: Face | None = None
    # float32 (33, 3) do MediaPipe Pose: x, y espelhados e visibilidade. Os índices seguem o
    # corpo real do usuário (11 = ombro esquerdo dele).
    pose: np.ndarray | None = None


class Mode(Enum):
    IDLE = "idle"  # sem controle; esperando a palma aberta
    ARMING = "arming"  # palma aberta detectada, enchendo o progresso
    POINTING = "pointing"
    PINCHING = "pinching"  # botão esquerdo pressionado (clique ou arraste)
    SCROLLING = "scrolling"
    GRABBING = "grabbing"  # punho segurando uma janela
    CLOSING = "closing"  # janela no canto superior direito, enchendo o progresso


@dataclass(frozen=True, slots=True)
class EngineState:
    """Retrato para a interface desenhar."""

    mode: Mode = Mode.IDLE
    cursor: tuple[float, float] | None = None  # tela normalizada
    progress: float = 0.0  # 0..1, em ARMING e CLOSING
    pinch: float = 0.0  # 0 aberto .. 1 pinçado; antecipa o clique visualmente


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


@dataclass(frozen=True, slots=True)
class ButtonDown:
    x: float
    y: float
    button: Literal["left", "right"] = "left"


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


@dataclass(frozen=True, slots=True)
class CloseGrabbed:
    """Fecha a janela agarrada e encerra o agarre; nenhum GrabEnd vem depois."""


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


@dataclass(frozen=True, slots=True)
class Shortcut:
    """Ação única do sistema, disparada por um gesto grande."""

    action: Action


@dataclass(frozen=True, slots=True)
class Zoom:
    """Ctrl + roda no ponto atual do cursor; + aproxima. Em cliques, fracionário."""

    amount: float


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
    | Shortcut
    | Zoom
    | ResizeStart
    | Resize
    | ResizeEnd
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


@dataclass(frozen=True, slots=True)
class PipelineStats:
    fps: float = 0.0
    inference_ms: float = 0.0  # mediana
    pipeline_ms: float = 0.0  # mediana, de Frame.t_recv até o comando executado
    delegate: str = ""  # "GPU" ou "CPU"


class Scene(Enum):
    """O que está em primeiro plano; decide o que os mesmos poucos gestos fazem."""

    GENERAL = "general"
    BROWSER = "browser"
    VIDEO = "video"  # tela cheia com mídia
    SLIDES = "slides"


@dataclass(frozen=True, slots=True)
class Context:
    scene: Scene = Scene.GENERAL
    editing: bool = False  # o foco está em um campo de texto


@dataclass(frozen=True, slots=True)
class Target:
    """Elemento clicável na tela, em coordenadas normalizadas do monitor controlado."""

    x0: float
    y0: float
    x1: float
    y1: float
    kind: str = ""  # button, link, tab, edit, ...


@dataclass(frozen=True, slots=True)
class TargetSet:
    t: float = 0.0  # quando a leitura terminou
    targets: tuple[Target, ...] = ()


class TargetSource(Protocol):
    """Lê elementos clicáveis em segundo plano; nunca bloqueia quem chama."""

    def look_at(self, x: float, y: float, radius: float) -> None:
        """Pede os alvos em volta de um ponto (raio em alturas de tela). O último vence."""
        ...

    def latest(self) -> TargetSet: ...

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
