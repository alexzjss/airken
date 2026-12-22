"""Traduz comandos de gestos em ações sobre janelas. Independente de plataforma."""

from __future__ import annotations

import logging
import math
import threading
from dataclasses import dataclass, field

from airken.config import DesktopConfig
from airken.desktop import api as w
from airken.desktop.api import Monitor, MouseEvent, Rect, Show, Win32Api, WindowInfo
from airken.types import (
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
    Scroll,
)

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
MONITOR_TTL_MOVES = 60  # reconsulta os monitores a cada ~1 s de movimento

_BUTTONS = {
    "left": (w.MOUSE_LEFTDOWN, w.MOUSE_LEFTUP),
    "right": (w.MOUSE_RIGHTDOWN, w.MOUSE_RIGHTUP),
}


def to_pixel(monitor: Rect, x: float, y: float) -> tuple[int, int]:
    x, y = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
    return (
        monitor.left + round(x * (monitor.width - 1)),
        monitor.top + round(y * (monitor.height - 1)),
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


def with_borders(frame: Rect, info: WindowInfo, *, measured: bool) -> Rect:
    """Retângulo de janela cuja parte visível ocupa ``frame``.

    As bordas invisíveis só podem ser medidas com a janela em estado normal; fora dele valem
    as do Windows 10/11 (7 px a 96 dpi nos lados e embaixo).
    """
    if measured:
        left, top = info.frame.left - info.rect.left, info.frame.top - info.rect.top
        right, bottom = info.rect.right - info.frame.right, info.rect.bottom - info.frame.bottom
    else:
        left = right = bottom = round(7 * info.dpi / 96)
        top = 0
    return Rect(frame.left - left, frame.top - top, frame.right + right, frame.bottom + bottom)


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
        self._monitors_age = 0
        self._monitor_index = config.monitor
        self._pressed: set[str] = set()
        self._offset = (0, 0)  # deslocamento do ímã, constante durante o arraste
        self._wheel = [0.0, 0.0]  # frações de unidade ainda não enviadas (dx, dy)
        self._grab: _Grab | None = None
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
            self._offset = (0, 0)
            self._wheel = [0.0, 0.0]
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
                self._send(self._move(*self._pointer(x, y)))
            case ButtonDown(x, y, button):
                self._button_down(x, y, button)
            case ButtonUp(x, y, button):
                self._button_up(x, y, button)
            case Scroll(dx, dy):
                self._scroll(dx, dy)
            case GrabStart(x, y):
                self._grab_start(x, y)
            case GrabMove(x, y):
                self._grab_move(*self._pixel(x, y))
            case GrabEnd(x, y, throw):
                self._grab_end(*self._pixel(x, y), throw)
            case CloseGrabbed():
                self._close_grabbed()
            case ReleaseAll():
                self.release_all()

    # --- Coordenadas ---

    def _refresh_monitors(self) -> None:
        # Com a sessão bloqueada a lista pode vir vazia; a anterior continua valendo
        self._monitors = self._api.monitors() or self._monitors
        self._monitors_age = 0
        if not self._monitors:
            raise RuntimeError("nenhum monitor disponível")

    def _monitor(self) -> Monitor:
        index = self._config.monitor  # a interface muda a configuração com o programa rodando
        self._monitors_age += 1
        if (
            not self._monitors
            or self._monitors_age > MONITOR_TTL_MOVES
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
        rects = [monitor.rect for monitor in self._monitors]
        virtual = Rect(
            min(r.left for r in rects),
            min(r.top for r in rects),
            max(r.right for r in rects),
            max(r.bottom for r in rects),
        )
        flags = w.MOUSE_MOVE | w.MOUSE_ABSOLUTE | w.MOUSE_VIRTUALDESK
        return MouseEvent(flags, *to_absolute(virtual, px, py))

    def _send(self, *events: MouseEvent) -> bool:
        sent = self._api.send_mouse(events)
        if not sent and self._once("send"):
            log.warning("O Windows recusou a entrada do mouse (tela bloqueada ou UAC aberto?)")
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
        if not self._is_app_window(info):
            return False
        # Menus, dicas e listas suspensas são janelas de topo sem nenhum destes estilos
        frame_styles = w.WS_SYSMENU | w.WS_THICKFRAME | w.WS_MINIMIZEBOX
        has_caption = info.style & w.WS_CAPTION == w.WS_CAPTION
        if not (info.style & frame_styles or has_caption or info.ex_style & w.WS_EX_APPWINDOW):
            return False
        # Tela cheia (vídeo, jogo, F11) não tem para onde ir
        return (
            info.maximized
            or has_caption
            or not any(info.rect.covers(monitor.rect) for monitor in self._monitors)
        )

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

    def _grab_start(self, x: float, y: float) -> None:
        self.release_all()
        self._refresh_monitors()
        px, py = self._pixel(x, y)
        info = self._topmost(self._api.windows_near(px, py, 0), px, py)
        if info is None or not self._is_grabbable(info):
            return
        # Uma janela travada poderia prender esta thread, e com ela o botão de emergência
        if self._warn_if_above_us(info) or self._api.is_hung(info.hwnd):
            return

        snap = self._snaps.pop(info.hwnd, None)
        if snap and (snap.pid != info.pid or snap.rect != info.rect):
            snap = None  # o usuário já mexeu nela, ou o hwnd foi reciclado
        docked = info.maximized or info.arranged or snap is not None
        normal = info.rect
        if snap:
            normal = snap.normal
        elif docked and info.normal and info.normal.width > 0 and info.normal.height > 0:
            normal = info.normal
        rect = info.rect
        self._grab = _Grab(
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
        if snap:  # agarrar e soltar sem mover não pode esquecer o encaixe
            self._snaps[info.hwnd] = snap
        self._api.activate(info.hwnd)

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

    def _grab_end(self, px: int, py: int, throw: Direction | None) -> None:
        held = self._held()
        if held is None:
            return
        grab, info = held
        needed = {
            None: 0,
            Direction.UP: w.WS_MAXIMIZEBOX,
            Direction.DOWN: w.WS_MINIMIZEBOX,
            Direction.LEFT: w.WS_THICKFRAME,
            Direction.RIGHT: w.WS_THICKFRAME,
        }[throw]
        if throw is None or not info.style & needed:
            self._grab_move(px, py, final=True)
        elif throw is Direction.UP:
            self._api.set_placement(grab.hwnd, Show.MAXIMIZE, self._normal_here(grab))
        elif throw is Direction.DOWN:
            self._minimize(grab)
        else:
            self._snap(grab, info, throw)
        self._grab = None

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

    def _snap(self, grab: _Grab, info: WindowInfo, side: Direction) -> None:
        measured = not info.maximized and grab.stale_size is None
        # A mão está sempre no monitor controlado; a janela pode sobrar para o vizinho
        half = half_of(self._monitor().work, side)
        rect = with_borders(half, info, measured=measured)
        if self._api.set_placement(grab.hwnd, Show.RESTORE, rect):
            self._remember_snap(grab, rect, self._normal_here(grab))

    def _remember_snap(self, grab: _Grab, rect: Rect, normal: Rect) -> None:
        self._snaps = {h: s for h, s in self._snaps.items() if self._api.window(h) is not None}
        self._snaps[grab.hwnd] = _Snap(grab.pid, rect, normal)

    def _close_grabbed(self) -> None:
        if (held := self._held()) is not None:
            self._api.post_close(held[0].hwnd)
        self._grab = None
