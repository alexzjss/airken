"""Vocabulário entre a lógica (``controller``) e a camada Win32 (``win32``).

Tudo em pixels físicos da área de trabalho virtual; retângulos excluem right/bottom, como no
Windows. Nada aqui depende do sistema operacional.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import NamedTuple, Protocol

# Estilos de janela usados nas decisões do controlador
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000

# Respostas de WM_NCHITTEST que redimensionam: HTLEFT..HTBOTTOMRIGHT
RESIZE_HITS = range(10, 18)
HTCLIENT = 1
HTCAPTION = 2
HTBORDER = 18

# MOUSEEVENTF_*
MOUSE_MOVE = 0x0001
MOUSE_LEFTDOWN = 0x0002
MOUSE_LEFTUP = 0x0004
MOUSE_RIGHTDOWN = 0x0008
MOUSE_RIGHTUP = 0x0010
MOUSE_WHEEL = 0x0800
MOUSE_HWHEEL = 0x1000
MOUSE_VIRTUALDESK = 0x4000
MOUSE_ABSOLUTE = 0x8000

WHEEL_DELTA = 120

# Códigos virtuais de tecla
VK_TAB = 0x09
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12  # Alt
VK_ESCAPE = 0x1B
VK_PRIOR = 0x21  # Page Up
VK_NEXT = 0x22  # Page Down
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_SPACE = 0x20
VK_D = 0x44
VK_H = 0x48
VK_R = 0x52
VK_T = 0x54
VK_W = 0x57
VK_LWIN = 0x5B
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT, VK_MEDIA_PREV = 0xB0, 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3


class Rect(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def size(self) -> tuple[int, int]:
        return self.width, self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def covers(self, other: Rect) -> bool:
        return (
            self.left <= other.left
            and self.top <= other.top
            and self.right >= other.right
            and self.bottom >= other.bottom
        )

    def moved(self, dx: int, dy: int) -> Rect:
        return Rect(self.left + dx, self.top + dy, self.right + dx, self.bottom + dy)

    def inflated(self, margin: int) -> Rect:
        return Rect(
            self.left - margin, self.top - margin, self.right + margin, self.bottom + margin
        )


@dataclass(frozen=True, slots=True)
class Monitor:
    name: str  # ``\\.\DISPLAY1``
    rect: Rect
    work: Rect  # sem a barra de tarefas
    primary: bool


@dataclass(frozen=True, slots=True)
class WindowInfo:
    hwnd: int
    pid: int
    class_name: str
    rect: Rect  # inclui a borda invisível de redimensionamento
    frame: Rect  # o que se vê na tela
    style: int
    ex_style: int
    enabled: bool = True
    maximized: bool = False
    minimized: bool = False
    arranged: bool = False  # encaixada pelo próprio Windows (Snap)
    normal: Rect | None = None  # para onde "restaurar" leva
    dpi: int = 96


class Show(IntEnum):
    """Valores de ``showCmd`` em WINDOWPLACEMENT."""

    MAXIMIZE = 3
    MINIMIZE = 6  # ativa a próxima janela, como o botão minimizar
    RESTORE = 9


class MouseEvent(NamedTuple):
    flags: int
    dx: int = 0
    dy: int = 0
    data: int = 0


class KeyEvent(NamedTuple):
    key: int
    down: bool
    char: bool = False  # ``key`` é uma unidade UTF-16 a digitar, não uma tecla


class Win32Api(Protocol):
    """Operações finas e sem decisões. Falhas viram ``False``/``None``, nunca exceções."""

    own_pid: int

    def monitors(self) -> list[Monitor]:
        """O principal primeiro; os demais por (left, top). A interface conta com essa ordem."""
        ...

    def cursor(self) -> tuple[int, int] | None:
        """``None`` quando não há acesso ao cursor (tela de bloqueio, UAC)."""
        ...

    def send_input(self, events: Sequence[MouseEvent | KeyEvent]) -> bool:
        """Entrega os eventos em bloco, sem outra entrada no meio."""
        ...

    def windows_near(self, x: int, y: int, margin: int) -> list[WindowInfo]:
        """Janelas de topo visíveis a até ``margin`` do ponto, da frente para o fundo."""
        ...

    def window(self, hwnd: int) -> WindowInfo | None:
        """``None`` se a janela não existe mais."""
        ...

    def hit_test(self, hwnd: int, x: int, y: int) -> int | None:
        """WM_NCHITTEST com prazo; ``None`` se outra janela cobre o ponto ou ela não responde."""
        ...

    def is_hung(self, hwnd: int) -> bool: ...

    def is_above_us(self, pid: int) -> bool:
        """O processo tem integridade maior, então o UIPI descarta o que enviarmos."""
        ...

    def foreground(self) -> int: ...

    def min_size(self, hwnd: int) -> tuple[int, int]:
        """Menor tamanho que a janela aceita; (0, 0) se ela não responde."""
        ...

    def activate(self, hwnd: int) -> None: ...

    def move_window(self, hwnd: int, x: int, y: int) -> bool: ...

    def resize_window(self, hwnd: int, rect: Rect) -> bool: ...

    def set_placement(
        self, hwnd: int, show: Show, normal: Rect, *, restore_to_maximized: bool = False
    ) -> bool:
        """Muda o estado e a posição de restauração. Pode valer só depois de retornar."""
        ...

    def post_close(self, hwnd: int) -> bool: ...
