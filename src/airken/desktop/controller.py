"""Traduz comandos de gestos em ações sobre janelas. Independente de plataforma."""

from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass, field

from airken.config import DesktopConfig
from airken.desktop import api as w
from airken.desktop.api import KeyEvent, Monitor, MouseEvent, Rect, Show, Win32Api, WindowInfo
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Command,
    Direction,
    GrabEnd,
    GrabMove,
    GrabStart,
    MoveTo,
    ReleaseAll,
    Resize,
    ResizeEnd,
    ResizeStart,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
    Split,
    Zoom,
)
from airken.zones import SCREENS, ZONES, stretched

log = logging.getLogger(__name__)

# Desktop, barra de tarefas, Iniciar, Alt+Tab, bandeja, menus: tampam o que está atrás, mas
# nunca são agarrados.
SHELL_CLASSES = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow",
        "XamlExplorerHostIslandWindow",
        "MultitaskingViewFrame",
        "TaskSwitcherWnd",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
        "ControlCenterWindow",
        "#32768",
    }
)
# Quanto a mão anda (em px a 96 dpi) até desgrudar uma janela maximizada ou encaixada
UNDOCK_PX = 24
MONITOR_TTL = 1.0  # s; por tempo, porque o ritmo dos comandos varia de 30 a 120 Hz
# Uma janela lenta não recebe um novo tamanho antes de aplicar o anterior, até este prazo (s)
RESIZE_WAIT = 0.1
MIN_WINDOW_PX = (240, 120)  # a 96 dpi, para a janela continuar agarrável
RESIZE_DEADZONE = 0.02

_BUTTONS = {
    "left": (w.MOUSE_LEFTDOWN, w.MOUSE_LEFTUP),
    "right": (w.MOUSE_RIGHTDOWN, w.MOUSE_RIGHTUP),
}


_KEYS = {
    Action.TASK_VIEW: (w.VK_LWIN, w.VK_TAB),
    Action.SHOW_DESKTOP: (w.VK_LWIN, w.VK_D),
    Action.PLAY_PAUSE: (w.VK_MEDIA_PLAY_PAUSE,),
    Action.SEEK_BACK: (w.VK_LEFT,),
    Action.SEEK_FORWARD: (w.VK_RIGHT,),
    Action.VOLUME_UP: (w.VK_VOLUME_UP,),
    Action.VOLUME_DOWN: (w.VK_VOLUME_DOWN,),
    Action.BACK: (w.VK_MENU, w.VK_LEFT),
    Action.FORWARD: (w.VK_MENU, w.VK_RIGHT),
    Action.PREV_SLIDE: (w.VK_PRIOR,),
    Action.NEXT_SLIDE: (w.VK_NEXT,),
    Action.DICTATE: (w.VK_LWIN, w.VK_H),
    Action.NEXT_TRACK: (w.VK_MEDIA_NEXT,),
    Action.PREV_TRACK: (w.VK_MEDIA_PREV,),
    Action.ROTATE: (w.VK_CONTROL, w.VK_R),
    Action.NEXT_FIELD: (w.VK_TAB,),
    Action.PREV_FIELD: (w.VK_SHIFT, w.VK_TAB),
    Action.PRESS: (w.VK_SPACE,),
    Action.CONFIRM: (w.VK_RETURN,),
    Action.CANCEL: (w.VK_ESCAPE,),
    Action.NEXT_TAB: (w.VK_CONTROL, w.VK_TAB),
    Action.PREV_TAB: (w.VK_CONTROL, w.VK_SHIFT, w.VK_TAB),
    Action.CLOSE_TAB: (w.VK_CONTROL, w.VK_W),
    Action.REOPEN_TAB: (w.VK_CONTROL, w.VK_SHIFT, w.VK_T),
}


def to_pixel(monitor: Rect, x: float, y: float) -> tuple[int, int]:
    x, y = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
    return (
        monitor.left + round(x * (monitor.width - 1)),
        monitor.top + round(y * (monitor.height - 1)),
    )


def from_pixel(monitor: Rect, x: int, y: int) -> tuple[float, float] | None:
    """Inverso de ``to_pixel``; ``None`` fora do monitor."""
    if not monitor.contains(x, y):
        return None
    return (
        (x - monitor.left) / max(monitor.width - 1, 1),
        (y - monitor.top) / max(monitor.height - 1, 1),
    )


def to_absolute(virtual: Rect, x: int, y: int) -> tuple[int, int]:
    """Pixel -> 0..65535 do SendInput.

    O Windows volta para pixels com ``v * largura / 65536`` truncado. Mirar no centro do pixel
    evita cair no vizinho por arredondamento.
    """

    def axis(value: int, start: int, size: int) -> int:
        value = min(max(value - start, 0), size - 1)
        return min((value * 65536 + 32768) // size, 65535)

    return axis(x, virtual.left, virtual.width), axis(y, virtual.top, virtual.height)


def half_of(work: Rect, side: Direction) -> Rect:
    middle = work.left + work.width // 2
    if side is Direction.LEFT:
        return work._replace(right=middle)
    return work._replace(left=middle)


def part_of(work: Rect, part: tuple[float, float, float, float]) -> Rect:
    left, top, right, bottom = part
    return Rect(
        work.left + round(left * work.width),
        work.top + round(top * work.height),
        work.left + round(right * work.width),
        work.top + round(bottom * work.height),
    )


def with_borders(frame: Rect, info: WindowInfo, *, measured: bool) -> Rect:
    """Retângulo de janela cuja parte visível ocupa ``frame``.

    As bordas invisíveis só podem ser medidas com a janela em estado normal; fora dele valem
    as do Windows 10/11 (7 px a 96 dpi nos lados e embaixo).
    """
    if measured:
        # Só os tamanhos: numa janela em movimento, as posições vêm de instantes diferentes
        sides = info.rect.width - info.frame.width
        left, bottom = sides // 2, info.rect.height - info.frame.height
        right = sides - left
    else:
        left = right = bottom = round(7 * info.dpi / 96)
    return Rect(frame.left - left, frame.top, frame.right + right, frame.bottom + bottom)


def fit_into(rect: Rect, source: Rect, target: Rect) -> Rect:
    """Leva ``rect`` à mesma posição relativa em outra área de trabalho, sem transbordar."""
    width, height = min(rect.width, target.width), min(rect.height, target.height)
    left = min(max(target.left + rect.left - source.left, target.left), target.right - width)
    top = min(max(target.top + rect.top - source.top, target.top), target.bottom - height)
    return Rect(left, top, left + width, top + height)


def _overlap(a: Rect, b: Rect) -> int:
    width = min(a.right, b.right) - max(a.left, b.left)
    height = min(a.bottom, b.bottom) - max(a.top, b.top)
    return max(width, 0) * max(height, 0)


@dataclass(slots=True)
class _Grab:
    hwnd: int
    pid: int
    start: tuple[int, int]
    start_rect: Rect
    normal: Rect  # posição de restauração vigente quando a mão fechou
    # Ponto agarrado como fração da janela: sobrevive à restauração e à troca de DPI
    grip: tuple[float, float]
    maximized: bool
    docked: bool  # maximizada ou encaixada e ainda não desgrudada
    stale_size: tuple[int, int] | None = None  # tamanho antes de uma restauração em andamento
    corner: tuple[int, int] = (0, 0)  # último canto superior esquerdo pedido

    def rect_at(self, x: int, y: int, size: tuple[int, int]) -> Rect:
        left = x - round(self.grip[0] * size[0])
        top = y - round(self.grip[1] * size[1])
        return Rect(left, top, left + size[0], top + size[1])


@dataclass(slots=True)
class _Snap:
    """Encaixe feito por nós: o Windows não sabe dele, então guardamos o tamanho anterior."""

    pid: int
    rect: Rect
    normal: Rect


@dataclass(slots=True)
class _Resize:
    hwnd: int
    pid: int
    start: Rect  # parte visível
    work: Rect
    scalable: bool
    maximized: bool
    borders: Rect  # quanto a janela passa da parte visível, em cada lado
    minimum: tuple[int, int]  # da parte visível
    before: _Grab | None = None  # para desfazer
    scale: tuple[float, float] = (1.0, 1.0)  # o último pedido
    changed: bool = False
    asked: Rect | None = None
    asked_at: float = 0.0
    waiting: Rect | None = None  # tamanho mais novo, segurado porque a janela está atrasada

    def frame_for(self, command: Resize, screen: Rect) -> Rect:
        """Em volta do centro, sem passar da área de trabalho."""
        width, height = self.start.size
        if self.scalable:
            width = round(width * max(command.scale_x, 0.0))
            height = round(height * max(command.scale_y, 0.0))
            width = min(max(width, self.minimum[0]), self.work.width)
            height = min(max(height, self.minimum[1]), self.work.height)
        x = (self.start.left + self.start.right) / 2 + command.dx * screen.width
        y = (self.start.top + self.start.bottom) / 2 + command.dy * screen.height
        left, top = round(x - width / 2), round(y - height / 2)
        return fit_into(Rect(left, top, left + width, top + height), self.work, self.work)

    def rect_for(self, frame: Rect) -> Rect:
        return Rect(*(value + extra for value, extra in zip(frame, self.borders, strict=True)))


@dataclass(slots=True)
class _Once:
    """Avisos que se repetiriam 60 vezes por segundo saem uma vez só."""

    seen: set[object] = field(default_factory=set)

    def __call__(self, key: object) -> bool:
        if key in self.seen:
            return False
        self.seen.add(key)
        return True


class DesktopController:
    def __init__(self, api: Win32Api, config: DesktopConfig) -> None:
        self._api = api
        self._config = config
        self._lock = threading.RLock()
        self._closed = False
        self._monitors: list[Monitor] = []
        self._monitors_at = -math.inf
        self._monitor_index = config.monitor
        self._virtual = Rect(0, 0, 1, 1)
        self._sent_pixel: tuple[int, int] | None = None  # onde o último movimento parou
        self._pressed: set[str] = set()
        self._offset = (0, 0)  # deslocamento do ímã, constante durante o arraste
        self._wheel = [0.0, 0.0]  # frações de unidade ainda não enviadas (dx, dy)
        self._zoom = 0.0
        self._keys: set[int] = set()  # apertadas por nós e ainda sem soltura confirmada
        self._grab: _Grab | None = None
        self._dropped: tuple[_Grab, ...] = ()  # as últimas que mudaram, para desfazer
        self._sides: tuple[_Grab, ...] = ()  # as duas que dividem a tela agora
        self._resize: _Resize | None = None
        self._ring: list[int] = []  # ordem fixa das janelas, para ir e voltar entre elas
        self._snaps: dict[int, _Snap] = {}
        self._once = _Once()

    # --- Protocolo Desktop ---

    def execute(self, command: Command) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                self._dispatch(command)
            except Exception as error:
                if self._once((type(command), type(error))):
                    log.exception("Falha ao executar %s", command)

    def release_all(self) -> None:
        with self._lock:
            self._grab = None
            self._resize = None
            self._sides = ()
            self._offset = (0, 0)
            self._wheel = [0.0, 0.0]
            self._zoom = 0.0
            self._sent_pixel = None
            try:
                self._release_keys()
            except Exception:
                log.exception("Falha ao soltar as teclas")
            for button in tuple(self._pressed):
                try:
                    self._release(button)
                except Exception:
                    log.exception("Falha ao soltar o botão %s", button)

    def close(self) -> None:
        with self._lock:
            self.release_all()
            self._closed = True

    def _dispatch(self, command: Command) -> None:
        match command:
            case MoveTo(x, y):
                self._move_pointer(*self._pointer(x, y))
            case ButtonDown(x, y, button):
                self._button_down(x, y, button)
            case ButtonUp(x, y, button):
                self._button_up(x, y, button)
            case Scroll(dx, dy):
                self._scroll(dx, dy)
            case ScrollStart() | ScrollEnd():
                pass  # o embalo é de quem fica entre os gestos e este módulo
            case Zoom(amount):
                self._zoom_by(amount)
            case Shortcut(action):
                self._shortcut(action)
            case ResizeStart(x, y):
                self._resize_start(x, y)
            case Resize():
                self._resize_to(command)
            case ResizeEnd():
                self._resize_end()
            case Split(share, left, done):
                self._divide(share, left, done)
            case GrabStart(x, y, front):
                self._grab_start(x, y, front)
            case GrabMove(x, y):
                self._grab_move(*self._pixel(x, y))
            case GrabEnd(x, y, throw, zone):
                self._grab_end(*self._pixel(x, y), throw, zone)
            case CloseGrabbed():
                self._close_grabbed()
            case ReleaseAll():
                self.release_all()

    # --- Coordenadas ---

    def _refresh_monitors(self) -> None:
        # Com a sessão bloqueada a lista pode vir vazia; a anterior continua valendo
        monitors = self._api.monitors() or self._monitors
        self._monitors_at = time.monotonic()
        if not monitors:
            raise RuntimeError("nenhum monitor disponível")
        if monitors != self._monitors:
            self._monitors = list(monitors)
            rects = [monitor.rect for monitor in monitors]
            self._virtual = Rect(
                min(r.left for r in rects),
                min(r.top for r in rects),
                max(r.right for r in rects),
                max(r.bottom for r in rects),
            )
            self._sent_pixel = None

    def _monitor(self) -> Monitor:
        index = self._config.monitor  # a interface muda a configuração com o programa rodando
        if (
            not self._monitors
            or time.monotonic() - self._monitors_at > MONITOR_TTL
            or index != self._monitor_index
        ):
            self._monitor_index = index
            self._refresh_monitors()
        if 0 <= index < len(self._monitors):
            return self._monitors[index]
        if self._once(("monitor", index)):
            log.warning("Monitor %d não existe; usando o principal", index)
        return self._monitors[0]

    def _pixel(self, x: float, y: float) -> tuple[int, int]:
        return to_pixel(self._monitor().rect, x, y)

    def _pointer(self, x: float, y: float) -> tuple[int, int]:
        px, py = self._pixel(x, y)
        return px + self._offset[0], py + self._offset[1]

    def _on_screen(self, x: int, y: int) -> bool:
        return any(monitor.rect.contains(x, y) for monitor in self._monitors)

    # --- Mouse ---

    def _move(self, px: int, py: int) -> MouseEvent:
        flags = w.MOUSE_MOVE | w.MOUSE_ABSOLUTE | w.MOUSE_VIRTUALDESK
        return MouseEvent(flags, *to_absolute(self._virtual, px, py))

    def _move_pointer(self, px: int, py: int) -> None:
        # A 120 Hz a mão parada repetiria o mesmo pixel, impedindo até a tela de apagar
        if (px, py) != self._sent_pixel and self._send(self._move(px, py)):
            self._sent_pixel = px, py

    def _send(self, *events: MouseEvent | KeyEvent) -> bool:
        self._sent_pixel = None  # um clique pode vir depois de o mouse real ter andado
        sent = self._api.send_input(events)
        if not sent and self._once("send"):
            log.warning("O Windows recusou a entrada simulada (tela bloqueada ou UAC aberto?)")
        return sent

    def _release(self, button: str) -> None:
        # Se o envio falhar (tela de bloqueio), o botão segue marcado e a próxima chamada repete
        if self._send(MouseEvent(_BUTTONS[button][1])):
            self._pressed.discard(button)

    def _button_down(self, x: float, y: float, button: str) -> None:
        if button in self._pressed:
            self._release(button)
        px, py = self._pixel(x, y)
        magnet = self._config.edge_magnet_px if button == "left" else 0
        # Folga de 4x: o alcance de cada janela cresce com o dpi dela
        windows = self._api.windows_near(px, py, max(magnet, 0) * 4)
        under = self._topmost(windows, px, py)
        if under is not None:
            self._warn_if_above_us(under)
        if button == "left":
            self._offset = self._magnet(windows, px, py) if magnet > 0 else (0, 0)
        # Mover e apertar no mesmo bloco: a janela decide o que foi clicado já na borda
        move = self._move(px + self._offset[0], py + self._offset[1])
        if self._send(move, MouseEvent(_BUTTONS[button][0])):
            self._pressed.add(button)
        elif button == "left":
            self._offset = (0, 0)

    def _button_up(self, x: float, y: float, button: str) -> None:
        self._send(self._move(*self._pointer(x, y)))
        if button in self._pressed:
            self._release(button)
        if button == "left":
            self._offset = (0, 0)

    def _scroll(self, dx: float, dy: float) -> None:
        events = []
        for axis, amount, flag in ((0, dx, w.MOUSE_HWHEEL), (1, dy, w.MOUSE_WHEEL)):
            self._wheel[axis] += amount * w.WHEEL_DELTA
            units = math.trunc(self._wheel[axis])
            if units:
                self._wheel[axis] -= units
                events.append(MouseEvent(flag, data=units))
        if events:
            self._send(*events)

    # --- Teclas ---

    def _release_keys(self) -> None:
        for key in tuple(self._keys):
            if self._send(KeyEvent(key, False)):
                self._keys.discard(key)

    def _send_held(self, keys: tuple[int, ...], *inside: MouseEvent) -> None:
        """Aperta, envia ``inside`` e solta em ordem inversa, tudo num bloco só."""
        self._keys.update(keys)
        presses = [KeyEvent(key, True) for key in keys]
        releases = [KeyEvent(key, False) for key in reversed(keys)]
        try:
            if self._send(*presses, *inside, *releases):
                self._keys.difference_update(keys)
        finally:
            if self._keys:  # o bloco pode ter entrado pela metade
                self._release_keys()

    def _zoom_by(self, amount: float) -> None:
        self._zoom += amount * w.WHEEL_DELTA
        units = math.trunc(self._zoom)
        if units:
            self._zoom -= units
            self._send_held((w.VK_CONTROL,), MouseEvent(w.MOUSE_WHEEL, data=units))

    def _shortcut(self, action: Action) -> None:
        self.release_all()
        if action is Action.NEXT_WINDOW:
            self._switch(1)
        elif action is Action.PREV_WINDOW:
            self._switch(-1)
        elif action is Action.UNDO_WINDOW:
            self._undo_window()
        else:
            self._send_held(_KEYS[action])

    def _undo_window(self) -> None:
        """As janelas que mudaram por último voltam ao lugar, tamanho e encaixe de antes."""
        dropped, self._dropped = self._dropped, ()
        for grab in dropped:
            info = self._api.window(grab.hwnd)
            if info is None or info.pid != grab.pid or self._api.is_hung(grab.hwnd):
                continue
            self._snaps.pop(grab.hwnd, None)
            if grab.maximized:
                self._api.set_placement(grab.hwnd, Show.MAXIMIZE, grab.normal)
            elif self._api.set_placement(grab.hwnd, Show.RESTORE, grab.start_rect):
                if grab.normal != grab.start_rect:  # estava encaixada: lembra o tamanho solto
                    self._remember_snap(grab, grab.start_rect, grab.normal)

    def _divide(self, share: float, left: bool, done: bool) -> None:
        if not self._sides:
            self.release_all()
            self._sides = self._two_in_front()
        if self._sides:
            work = self._monitor().work
            parts = ((0.0, 0.0, share, 1.0), (share, 0.0, 1.0, 1.0))
            for grab, part in zip(self._sides, parts if left else parts[::-1], strict=True):
                info = self._api.window(grab.hwnd)
                if info is None or info.pid != grab.pid or self._api.is_hung(grab.hwnd):
                    self._sides = ()
                    break
                self._snap(grab, info, part_of(work, part))
        if done:
            self._dropped, self._sides = self._sides or self._dropped, ()

    def _two_in_front(self) -> tuple[_Grab, ...]:
        """A janela ativa e a que está logo atrás, se as duas aceitam mudar de tamanho."""
        self._refresh_monitors()
        front = self._api.foreground()
        everywhere = max(self._virtual.width, self._virtual.height) * 2
        found = [
            info
            for info in self._api.windows_near(*self._virtual[:2], everywhere)
            if self._is_switchable(info)
            and not info.minimized
            and info.style & w.WS_THICKFRAME
            and not self._api.is_hung(info.hwnd)
        ]
        found.sort(key=lambda info: info.hwnd != front)  # estável: o resto segue a pilha
        if len(found) < 2 or found[0].hwnd != front:
            return ()
        for info in found[1::-1]:  # a de trás também vem para a frente, sem tomar o lugar da ativa
            self._api.activate(info.hwnd)
        return tuple(self._lift(info, info.rect.left, info.rect.top) for info in found[:2])

    def _switch(self, step: int) -> None:
        """Vai à janela vizinha numa ordem fixa, para que "anterior" desfaça "próxima".

        Alt+Esc também ativaria as janelas do airken, e Alt+Tab rápido só alterna entre duas.
        """
        self._refresh_monitors()
        everywhere = max(self._virtual.width, self._virtual.height) * 2
        windows = [
            info.hwnd
            for info in self._api.windows_near(*self._virtual[:2], everywhere)
            if self._is_switchable(info) and not self._api.is_hung(info.hwnd)
        ]
        self._ring = [h for h in self._ring if h in windows]
        self._ring += [h for h in windows if h not in self._ring]
        if not self._ring:
            return
        current = self._api.foreground()
        if current in self._ring:
            target = self._ring[(self._ring.index(current) + step) % len(self._ring)]
        else:
            target = windows[0]  # a da frente, atrás do airken ou do desktop
        if target != current:
            self._api.activate(target)

    # --- Quem está sob o ponto ---

    def _see_through(self, info: WindowInfo) -> bool:
        """Sobreposições e janelas auxiliares: a mão mira no que está atrás."""
        if info.ex_style & w.WS_EX_TRANSPARENT:
            return True
        # A barra de tarefas também tem estilo de ferramenta, mas tapa de verdade
        return bool(info.ex_style & w.WS_EX_TOOLWINDOW) and info.class_name not in SHELL_CLASSES

    def _topmost(self, windows: list[WindowInfo], x: int, y: int) -> WindowInfo | None:
        for info in windows:
            if info.frame.contains(x, y) and not self._see_through(info):
                return info
        return None

    def _is_app_window(self, info: WindowInfo) -> bool:
        return (
            info.pid != self._api.own_pid
            and info.enabled
            and info.class_name not in SHELL_CLASSES
            and not self._see_through(info)
        )

    def _is_grabbable(self, info: WindowInfo) -> bool:
        if not (self._is_app_window(info) and self._has_frame(info)):
            return False
        # Tela cheia (vídeo, jogo, F11) não tem para onde ir
        has_caption = info.style & w.WS_CAPTION == w.WS_CAPTION
        return info.maximized or has_caption or not self._is_fullscreen(info)

    def _is_switchable(self, info: WindowInfo) -> bool:
        return self._is_app_window(info) and (self._has_frame(info) or self._is_fullscreen(info))

    def _has_frame(self, info: WindowInfo) -> bool:
        # Menus, dicas e listas suspensas são janelas de topo sem nenhum destes estilos
        frame_styles = w.WS_SYSMENU | w.WS_THICKFRAME | w.WS_MINIMIZEBOX
        return bool(
            info.style & frame_styles
            or info.style & w.WS_CAPTION == w.WS_CAPTION
            or info.ex_style & w.WS_EX_APPWINDOW
        )

    def _is_fullscreen(self, info: WindowInfo) -> bool:
        return any(info.rect.covers(monitor.rect) for monitor in self._monitors)

    def _warn_if_above_us(self, info: WindowInfo) -> bool:
        if info.pid == self._api.own_pid or not self._api.is_above_us(info.pid):
            return False
        if self._once("uipi"):
            log.warning(
                "A janela sob o cursor (%s) roda como administrador; o Windows ignora os gestos "
                "nela, a menos que o airken também rode como administrador",
                info.class_name,
            )
        return True

    # --- Ímã de borda ---

    def _magnet(self, windows: list[WindowInfo], x: int, y: int) -> tuple[int, int]:
        """Deslocamento do ponto até a área de redimensionar, ou (0, 0)."""
        for info in windows:
            if self._see_through(info):
                continue
            reach = self._config.edge_magnet_px * info.dpi // 96
            if (
                self._is_app_window(info)
                and info.style & w.WS_THICKFRAME
                and not info.maximized
                and info.frame.inflated(reach).contains(x, y)
                and (target := self._resize_point(info, x, y, reach))
            ):
                return target[0] - x, target[1] - y
            if info.rect.contains(x, y):
                break  # esta janela tampa as bordas das que estão atrás
        return 0, 0

    def _resize_point(self, info: WindowInfo, x: int, y: int, reach: int) -> tuple[int, int] | None:
        frame, rect = info.frame, info.rect
        # Por dentro o alcance é mínimo: ali moram barras de rolagem e o botão fechar
        inner = max(2, reach // 4)

        def edge(
            value: int, low: int, high: int, rect_low: int, rect_high: int
        ) -> list[int] | None:
            """Candidatos ao longo de um eixo, do meio da borda invisível para dentro."""
            before, after = low - value, value - (high - 1)
            if max(before, after) < -inner:
                return None
            sign, start, border = (
                (-1, low, low - rect_low) if before > after else (1, high - 1, rect_high - high)
            )
            depths = dict.fromkeys(d for d in (border // 2, 1, 0, -1, -2, -4) if d <= border)
            return [start + sign * depth for depth in depths]

        xs = edge(x, frame.left, frame.right, rect.left, rect.right)
        ys = edge(y, frame.top, frame.bottom, rect.top, rect.bottom)
        if xs is None and ys is None:
            return None

        if rect.contains(x, y):
            hit = self._api.hit_test(info.hwnd, x, y)
            if hit in w.RESIZE_HITS:
                return x, y
            if hit not in (w.HTCLIENT, w.HTCAPTION, w.HTBORDER):
                return None  # botões da barra de título, rolagem nativa ou ponto coberto

        # Alcançado por fora, mas perto do canto: o outro eixo entra no intervalo da janela
        xs = xs or [min(max(x, rect.left), rect.right - 1)]
        ys = ys or [min(max(y, rect.top), rect.bottom - 1)]
        for step in range(max(len(xs), len(ys))):
            point = xs[min(step, len(xs) - 1)], ys[min(step, len(ys) - 1)]
            if not self._on_screen(*point):
                continue
            hit = self._api.hit_test(info.hwnd, *point)
            if hit is None:
                return None  # coberta ou sem resposta: insistir só atrasaria o clique
            if hit in w.RESIZE_HITS:
                return point
        return None

    # --- Agarrar ---

    def _grab_start(self, x: float, y: float, front: bool = False) -> None:
        self.release_all()
        self._refresh_monitors()
        px, py = self._pixel(x, y)
        info = self._api.window(self._api.foreground()) if front else None
        if info is None or info.minimized or not self._is_grabbable(info):
            info = self._topmost(self._api.windows_near(px, py, 0), px, py)
        if info is None or not self._is_grabbable(info):
            return
        # Uma janela travada poderia prender esta thread, e com ela o botão de emergência
        if self._warn_if_above_us(info) or self._api.is_hung(info.hwnd):
            return

        self._grab = self._lift(info, px, py)
        self._api.activate(info.hwnd)
        self._move_pointer(px, py)

    def _lift(self, info: WindowInfo, px: int, py: int) -> _Grab:
        """O que é preciso lembrar da janela para movê-la e para devolvê-la ao lugar."""
        snap = self._snaps.get(info.hwnd)
        if snap and (snap.pid != info.pid or snap.rect != info.rect):
            del self._snaps[info.hwnd]
            snap = None  # o usuário já mexeu nela, ou o hwnd foi reciclado
        docked = info.maximized or info.arranged or snap is not None
        normal = info.rect
        if snap:
            normal = snap.normal
        elif docked and info.normal and info.normal.width > 0 and info.normal.height > 0:
            normal = info.normal
        rect = info.rect
        return _Grab(
            hwnd=info.hwnd,
            pid=info.pid,
            start=(px, py),
            start_rect=rect,
            normal=normal,
            grip=((px - rect.left) / rect.width, (py - rect.top) / rect.height),
            maximized=info.maximized,
            docked=docked,
            corner=(rect.left, rect.top),
        )

    def _held(self) -> tuple[_Grab, WindowInfo] | None:
        """O agarre e o estado atual da janela; desiste se ela sumiu ou foi minimizada."""
        grab = self._grab
        if grab is None:
            return None
        info = self._api.window(grab.hwnd)
        if info is None or info.pid != grab.pid or info.minimized:
            self._grab = None
            return None
        if grab.stale_size is not None and info.rect.size != grab.stale_size:
            grab.stale_size = None  # a restauração pedida já aconteceu
        if info.maximized and not grab.docked and grab.stale_size is None:
            self._grab = None  # maximizada por fora no meio do agarre
            return None
        return grab, info

    def _grab_move(self, px: int, py: int, *, final: bool = False) -> None:
        if (held := self._held()) is None:
            return
        grab, info = held
        self._move_pointer(px, py)  # como no arraste nativo, o ponteiro acompanha a janela
        if grab.docked:
            distance = math.hypot(px - grab.start[0], py - grab.start[1])
            if distance < UNDOCK_PX * info.dpi / 96:
                return
            rect = grab.rect_at(px, py, grab.normal.size)
            if self._api.set_placement(grab.hwnd, Show.RESTORE, rect):
                grab.docked = False
                grab.stale_size = info.rect.size
                grab.corner = (rect.left, rect.top)
                self._snaps.pop(grab.hwnd, None)
            else:
                self._grab = None
            return
        # A restauração é assíncrona: até ela valer, o tamanho lido ainda é o antigo
        size = grab.normal.size if grab.stale_size else info.rect.size
        rect = grab.rect_at(px, py, size)
        if final and (rect.left, rect.top) != grab.start_rect[:2]:
            # Como no arraste nativo, a barra de título não fica acima da tela
            work = self._monitor().work
            rect = rect.moved(0, max(0, work.top - rect.top))
        corner = (rect.left, rect.top)
        if corner != grab.corner and self._api.move_window(grab.hwnd, *corner):
            grab.corner = corner

    def _grab_end(self, px: int, py: int, throw: Direction | None, zone: str = "") -> None:
        held = self._held()
        if held is None:
            return
        grab, info = held
        self._move_pointer(px, py)
        needed = {
            None: 0,
            Direction.UP: w.WS_MAXIMIZEBOX,
            Direction.DOWN: w.WS_MINIMIZEBOX,
            Direction.LEFT: w.WS_THICKFRAME,
            Direction.RIGHT: w.WS_THICKFRAME,
        }[throw]
        if zone and throw is None and self._grab_zone(grab, info, zone):
            pass
        elif throw is None or not info.style & needed:
            self._grab_move(px, py, final=True)
        elif throw is Direction.UP:
            self._api.set_placement(grab.hwnd, Show.MAXIMIZE, self._normal_here(grab))
        elif throw is Direction.DOWN:
            self._minimize(grab)
        else:
            self._snap(grab, info, half_of(self._monitor().work, throw))
        self._grab, self._dropped = None, (grab,)

    def _grab_zone(self, grab: _Grab, info: WindowInfo, zone: str) -> bool:
        """Solta a janela no encaixe mostrado; falso se ela não aceita aquele tamanho."""
        if zone in SCREENS:
            here = self._monitor()
            side = SCREENS[zone]
            others = [m for m in self._monitors if (m.rect.left - here.rect.left) * side > 0]
            if not others:
                return False
            there = min(others, key=lambda m: abs(m.rect.left - here.rect.left))
            rect = fit_into(grab.normal, here.work, there.work)
            show = Show.MAXIMIZE if grab.maximized else Show.RESTORE
            return self._api.set_placement(grab.hwnd, show, rect)
        if zone not in ZONES:
            return False
        if zone == "full" and info.style & w.WS_MAXIMIZEBOX:
            return self._api.set_placement(grab.hwnd, Show.MAXIMIZE, self._normal_here(grab))
        if not info.style & w.WS_THICKFRAME:
            return False
        self._snap(grab, info, part_of(self._monitor().work, ZONES[zone]))
        return True

    def _normal_here(self, grab: _Grab) -> Rect:
        """Posição de restauração do início do agarre.

        O Windows maximiza no monitor da posição normal; se a janela foi levada para outro, a
        posição vai junto.
        """
        here = self._monitor()
        home = max(self._monitors, key=lambda monitor: _overlap(monitor.rect, grab.normal))
        if home.rect == here.rect:
            return grab.normal
        return fit_into(grab.normal, home.work, here.work)

    def _minimize(self, grab: _Grab) -> None:
        if grab.maximized:
            self._api.set_placement(
                grab.hwnd, Show.MINIMIZE, grab.normal, restore_to_maximized=True
            )
            return
        self._api.set_placement(grab.hwnd, Show.MINIMIZE, grab.start_rect)
        if grab.normal != grab.start_rect:  # volta encaixada, sem perder o tamanho anterior
            self._remember_snap(grab, grab.start_rect, grab.normal)

    def _snap(self, grab: _Grab, info: WindowInfo, place: Rect) -> None:
        measured = not info.maximized and grab.stale_size is None
        # A mão está sempre no monitor controlado; a janela pode sobrar para o vizinho
        rect = with_borders(place, info, measured=measured)
        if self._api.set_placement(grab.hwnd, Show.RESTORE, rect):
            self._remember_snap(grab, rect, self._normal_here(grab))

    def _remember_snap(self, grab: _Grab, rect: Rect, normal: Rect) -> None:
        self._snaps = {h: s for h, s in self._snaps.items() if self._api.window(h) is not None}
        self._snaps[grab.hwnd] = _Snap(grab.pid, rect, normal)

    def _close_grabbed(self) -> None:
        if (held := self._held()) is not None:
            self._api.post_close(held[0].hwnd)
        self._grab = None

    # --- Redimensionar com as duas mãos ---

    def _resize_start(self, x: float, y: float) -> None:
        self.release_all()
        self._refresh_monitors()
        px, py = self._pixel(x, y)
        info = self._topmost(self._api.windows_near(px, py, 0), px, py)
        if info is None or not self._is_grabbable(info):
            info = self._api.window(self._api.foreground())
            if info is None or info.minimized or not self._is_grabbable(info):
                return
        if self._warn_if_above_us(info) or self._api.is_hung(info.hwnd):
            return
        frame = info.frame
        outer = with_borders(frame, info, measured=not info.maximized)
        borders = Rect(*(a - b for a, b in zip(outer, frame, strict=True)))
        least = self._api.min_size(info.hwnd)
        home = max(self._monitors, key=lambda monitor: _overlap(monitor.rect, frame))
        self._resize = _Resize(
            hwnd=info.hwnd,
            pid=info.pid,
            start=frame,
            work=home.work,
            scalable=bool(info.style & w.WS_THICKFRAME),
            maximized=info.maximized,
            borders=borders,
            before=self._lift(info, frame.left, frame.top),
            minimum=(
                max(least[0] - borders.right + borders.left, MIN_WINDOW_PX[0] * info.dpi // 96),
                max(least[1] - borders.bottom + borders.top, MIN_WINDOW_PX[1] * info.dpi // 96),
            ),
        )
        self._api.activate(info.hwnd)

    def _resize_to(self, command: Resize) -> None:
        hold = self._resize
        if hold is None:
            return
        info = self._api.window(hold.hwnd)
        if info is None or info.pid != hold.pid or info.minimized:
            self._resize = None
            return
        moved = max(abs(command.dx), abs(command.dy))
        grown = max(abs(command.scale_x - 1), abs(command.scale_y - 1))
        if not hold.changed and max(moved, grown) < RESIZE_DEADZONE:
            return  # fechar os punhos não pode tirar a janela do lugar nem desmaximizá-la
        hold.scale = command.scale_x, command.scale_y
        frame = hold.frame_for(command, self._monitor().rect)
        if not hold.changed and hold.maximized and frame.covers(hold.work):
            return
        hold.changed = True
        late = info.rect != hold.asked and time.monotonic() - hold.asked_at < RESIZE_WAIT
        if hold.asked is not None and late:
            hold.waiting = hold.rect_for(frame)
        else:
            self._apply_size(hold, hold.rect_for(frame), info.maximized)

    def _apply_size(self, hold: _Resize, rect: Rect, maximized: bool) -> None:
        hold.waiting = None
        if rect == hold.asked:
            return
        if maximized:
            done = self._api.set_placement(hold.hwnd, Show.RESTORE, rect)
        else:
            done = self._api.resize_window(hold.hwnd, rect)
        if done:
            self._snaps.pop(hold.hwnd, None)
            hold.asked, hold.asked_at = rect, time.monotonic()

    def _resize_end(self) -> None:
        hold, self._resize = self._resize, None
        if hold is None or not hold.changed:
            return
        self._dropped = (hold.before,) if hold.before else ()
        info = self._api.window(hold.hwnd)
        fate = stretched(*hold.scale)
        if fate and info is not None and info.pid == hold.pid and not info.minimized:
            # O tamanho de antes fica guardado: é com ele que a janela volta
            self._snaps.pop(hold.hwnd, None)
            show = Show.MINIMIZE if fate == "minimize" else Show.MAXIMIZE
            self._api.set_placement(hold.hwnd, show, hold.before.normal)
            return
        if hold.waiting is None:
            return
        if info is not None and info.pid == hold.pid and not info.minimized:
            self._apply_size(hold, hold.waiting, info.maximized)
