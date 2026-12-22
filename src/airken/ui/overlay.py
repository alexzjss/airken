"""HUD transparente sobre um monitor: cursor virtual e estados dos gestos.

A janela nunca recebe clique nem foco. Só as áreas que mudaram são repintadas, porque
recompor uma tela 4K translúcida inteira a cada quadro custaria caro.
"""

from __future__ import annotations

import sys
import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QFont, QFontMetrics, QPainter, QPen, QRegion, QScreen
from PySide6.QtWidgets import QWidget

from airken.types import EngineState, Mode

from . import theme

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
EXTRA_STYLES = WS_EX_TRANSPARENT | WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW

TRANSITION = 0.16  # s: entrada de um estado novo
RIPPLE = 0.24  # s: confirmação do clique solto
FLASH_HOLD = 1.3
FLASH_FADE = 0.25
CURSOR_EXTENT = 52  # raio que contém qualquer desenho em volta do cursor


def apply_win32_styles(hwnd: int, user32=None) -> None:
    """Reforça click-through e não-ativação; o Qt sozinho não garante NOACTIVATE."""
    import ctypes
    from ctypes import wintypes

    if user32 is None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
    long_ptr = ctypes.c_ssize_t
    # Em 32 bits não existem as variantes *Ptr.
    get = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
    put = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    get.argtypes = [wintypes.HWND, ctypes.c_int]
    get.restype = long_ptr
    put.argtypes = [wintypes.HWND, ctypes.c_int, long_ptr]
    put.restype = long_ptr
    put(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | EXTRA_STYLES)


class Overlay(QWidget):
    def __init__(self, screen: QScreen | None = None) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        for attribute in (
            Qt.WidgetAttribute.WA_TranslucentBackground,
            Qt.WidgetAttribute.WA_NoSystemBackground,
            Qt.WidgetAttribute.WA_ShowWithoutActivating,
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
        ):
            self.setAttribute(attribute)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle("airken overlay")
        self._screen: QScreen | None = None
        self._state = EngineState()
        self._mode_since = 0.0
        self._ripple: tuple[float, QPointF] | None = None
        self._flash: tuple[float, str] | None = None
        self._painted = QRegion()
        self.last_dirty = QRegion()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._flash_wait = QTimer(self)
        self._flash_wait.setSingleShot(True)
        self._flash_wait.timeout.connect(self._timer.start)
        self.set_screen(screen or self.screen())

    # --- API ---

    def set_screen(self, screen: QScreen) -> None:
        if self._screen is not None:
            try:
                self._screen.geometryChanged.disconnect(self._fit)
            except RuntimeError:  # o monitor anterior foi desconectado
                pass
        self._screen = screen
        self.setScreen(screen)
        screen.geometryChanged.connect(self._fit)
        self._fit()

    def update_state(self, state: EngineState) -> None:
        if state == self._state:
            return
        previous = self._state
        now = time.perf_counter()
        if state.mode != previous.mode:
            self._mode_since = now
            released = previous.mode is Mode.PINCHING and state.mode is Mode.POINTING
            if released and state.cursor is not None:
                self._ripple = (now, self._to_widget(state.cursor))
            if state.mode is not Mode.IDLE or self._ripple:
                self._timer.start()
        self._state = state
        self._invalidate()

    def flash(self, text: str) -> None:
        self._flash = (time.perf_counter(), text)
        self._timer.stop()
        self._flash_wait.start(int(FLASH_HOLD * 1000))
        if self._animating_state():
            self._timer.start()
        self._invalidate()

    # --- geometria ---

    def _fit(self, *_args) -> None:
        area = self._screen.geometry()
        # 1 px a menos: cobrir o monitor inteiro faz o Windows tratar como tela cheia
        # (silencia notificações, esconde a barra de tarefas).
        self.setGeometry(area.x(), area.y(), area.width(), area.height() - 1)
        self.update()

    def _to_widget(self, cursor: tuple[float, float]) -> QPointF:
        area = self._screen.geometry()
        return QPointF(cursor[0] * area.width(), cursor[1] * area.height())

    def _anchor(self) -> QPointF:
        if self._state.cursor is None:
            return QPointF(self.width() / 2, self.height() * 0.8)
        point = self._to_widget(self._state.cursor)
        if self._state.mode is Mode.CLOSING:
            # Fechar acontece no canto: sem puxar para dentro, o progresso sairia da tela.
            margin = CURSOR_EXTENT
            point = QPointF(
                min(max(point.x(), margin), self.width() - margin),
                min(max(point.y(), margin), self.height() - margin),
            )
        return point

    def _label(self) -> str:
        mode = self._state.mode
        if mode is Mode.CLOSING and self._state.cursor is not None:
            return "Segure para fechar"
        if mode is Mode.ARMING and self._state.cursor is None:
            return "Mantenha a palma aberta"
        return ""

    def _pill_rect(self, text: str, center: QPointF) -> QRectF:
        metrics = QFontMetrics(theme.font(14, QFont.Weight.DemiBold))
        width = metrics.horizontalAdvance(text) + 32
        height = 32
        x = min(max(center.x() - width / 2, 8), max(self.width() - width - 8, 8))
        y = min(max(center.y() - height / 2, 8), max(self.height() - height - 8, 8))
        return QRectF(x, y, width, height)

    def _label_rect(self) -> QRectF | None:
        text = self._label()
        if not text:
            return None
        anchor = self._anchor()
        below = anchor.y() + 66
        # Sem espaço embaixo, o rótulo sobe.
        y = below if below + 24 < self.height() else anchor.y() - 66
        return self._pill_rect(text, QPointF(anchor.x(), y))

    def _flash_rect(self) -> QRectF | None:
        if self._flash is None:
            return None
        return self._pill_rect(self._flash[1], QPointF(self.width() / 2, 52))

    def _region(self) -> QRegion:
        region = QRegion()

        def around(center: QPointF) -> QRect:
            e = CURSOR_EXTENT
            return QRectF(center.x() - e, center.y() - e, 2 * e, 2 * e).toAlignedRect()

        if self._state.mode is not Mode.IDLE:
            if self._state.cursor is not None or self._state.mode is Mode.ARMING:
                region += around(self._anchor())
        if self._ripple:
            region += around(self._ripple[1])
        for rect in (self._label_rect(), self._flash_rect()):
            if rect is not None:
                region += rect.toAlignedRect().adjusted(-4, -4, 4, 4)
        return region

    def _invalidate(self) -> None:
        region = self._region()
        self.last_dirty = region.united(self._painted)
        self._painted = region
        if not self.last_dirty.isEmpty():
            self.update(self.last_dirty)

    # --- animação ---

    def _animating_state(self) -> bool:
        now = time.perf_counter()
        return (
            self._state.mode is not Mode.IDLE and now - self._mode_since < TRANSITION
        ) or self._ripple is not None

    def _tick(self) -> None:
        now = time.perf_counter()
        if self._ripple and now - self._ripple[0] > RIPPLE:
            self._ripple = None
        if self._flash and now - self._flash[0] > FLASH_HOLD + FLASH_FADE:
            self._flash = None
        # Pelo timer de espera, não pela idade: ele pode disparar um pouco antes da hora.
        fading = self._flash is not None and not self._flash_wait.isActive()
        self._invalidate()
        if not fading and not self._animating_state():
            self._timer.stop()

    # --- pintura ---

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if sys.platform == "win32":
            apply_win32_styles(int(self.winId()))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        now = time.perf_counter()
        mode = self._state.mode
        if mode is not Mode.IDLE and (self._state.cursor is not None or mode is Mode.ARMING):
            intro = min((now - self._mode_since) / TRANSITION, 1.0)
            eased = 1 - (1 - intro) ** 3
            painter.save()
            painter.translate(self._anchor())
            # Pinçar e apontar trocam o tempo todo: ali a escala pulsaria.
            if mode not in (Mode.POINTING, Mode.PINCHING):
                painter.scale(1.18 - 0.18 * eased, 1.18 - 0.18 * eased)
                painter.setOpacity(0.35 + 0.65 * eased)
            self._paint_mode(painter)
            painter.restore()
        if self._ripple:
            age = min((now - self._ripple[0]) / RIPPLE, 1.0)
            painter.setOpacity(1 - age)
            _ring(painter, self._ripple[1], 22 + 22 * age, theme.ACCENT, 1.6)
            painter.setOpacity(1)
        label = self._label_rect()
        if label is not None:
            tone = theme.WARN if mode is Mode.CLOSING else theme.ACCENT
            _pill(painter, label, self._label(), tone)
        flash = self._flash_rect()
        if flash is not None:
            age = now - self._flash[0]
            painter.setOpacity(max(0.0, min(1.0, 1 - (age - FLASH_HOLD) / FLASH_FADE)))
            _pill(painter, flash, self._flash[1], theme.ACCENT)

    def _paint_mode(self, painter: QPainter) -> None:
        # O centro fica sempre vazio: o ponteiro real do Windows está ali.
        state = self._state
        origin = QPointF(0, 0)
        match state.mode:
            case Mode.POINTING:
                pinch = min(max(state.pinch, 0.0), 1.0)
                radius = 30 - 8 * pinch
                span = 46 + 44 * pinch  # aos 90 graus os quatro arcos fecham o anel
                for middle in (0, 90, 180, 270):
                    _arc(painter, radius, middle - span / 2, span, theme.ACCENT, 1.6 + pinch)
            case Mode.PINCHING:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                _ring(painter, origin, 27, theme.ACCENT, 7, alpha=60)
                _ring(painter, origin, 22, theme.ACCENT, 3)
            case Mode.SCROLLING:
                _ring(painter, origin, 25, theme.ACCENT, 1.6)
                for direction in (-1, 1):
                    for offset in (33, 40):
                        _chevron(painter, 0, direction * offset, 0, direction, theme.ACCENT)
            case Mode.GRABBING:
                _brackets(painter, 28, theme.ACCENT)
                for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    _chevron(painter, dx * 38, dy * 38, dx, dy, theme.ACCENT)
            case Mode.ARMING:
                _ring(painter, origin, 32, theme.TEXT, 3, alpha=70)
                _arc(painter, 32, 90, -360 * min(max(state.progress, 0), 1), theme.ACCENT, 3.5)
                if state.cursor is None:
                    _palm(painter, theme.ACCENT)
            case Mode.CLOSING:
                _ring(painter, origin, 34, theme.WARN, 4, alpha=60)
                _arc(painter, 34, 90, -360 * min(max(state.progress, 0), 1), theme.WARN, 4.5)
                for sx in (-1, 1):  # X discreto acima do anel, longe do ponteiro
                    painter.setPen(_pen(theme.WARN, 2))
                    painter.drawLine(QPointF(-4 * sx, -48), QPointF(4 * sx, -40))


def _pen(hex_code: str, width: float, alpha: int = 255) -> QPen:
    pen = QPen(theme.color(hex_code, alpha), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _stroke(painter: QPainter, draw, hex_code: str, width: float, alpha: int = 255) -> None:
    """Halo escuro por baixo: o traço precisa aparecer também sobre janelas claras."""
    for pen in (_pen("#05070a", width + 2.4, alpha * 120 // 255), _pen(hex_code, width, alpha)):
        painter.setPen(pen)
        draw()


def _ring(painter, center: QPointF, radius: float, hex_code, width, alpha: int = 255) -> None:
    painter.setBrush(Qt.BrushStyle.NoBrush)
    _stroke(painter, lambda: painter.drawEllipse(center, radius, radius), hex_code, width, alpha)


def _arc(painter, radius: float, start: float, span: float, hex_code, width) -> None:
    if span == 0:
        return
    rect = QRectF(-radius, -radius, 2 * radius, 2 * radius)
    _stroke(
        painter, lambda: painter.drawArc(rect, int(start * 16), int(span * 16)), hex_code, width
    )


def _chevron(painter, x: float, y: float, dx: int, dy: int, hex_code: str) -> None:
    tip = QPointF(x + dx * 3, y + dy * 3)
    side = QPointF(dy * 5, dx * 5)
    back = QPointF(x - dx * 2, y - dy * 2)
    _stroke(painter, lambda: painter.drawPolyline([back + side, tip, back - side]), hex_code, 1.8)


def _brackets(painter, half: float, hex_code: str) -> None:
    arm = 11
    for sx in (-1, 1):
        for sy in (-1, 1):
            corner = QPointF(sx * half, sy * half)
            points = [corner - QPointF(sx * arm, 0), corner, corner - QPointF(0, sy * arm)]
            _stroke(painter, lambda p=points: painter.drawPolyline(p), hex_code, 2.6)


def _palm(painter, hex_code: str) -> None:
    def draw() -> None:
        for x, top in ((-8, -10), (-2.5, -14), (3, -13), (8.5, -8)):
            painter.drawLine(QPointF(x, 1), QPointF(x, top))
        painter.drawArc(QRectF(-8, -8, 16.5, 22), 180 * 16, 180 * 16)
        painter.drawLine(QPointF(-8, 5), QPointF(-15, -2))

    _stroke(painter, draw, hex_code, 2.6)


def _pill(painter: QPainter, rect: QRectF, text: str, hex_code: str) -> None:
    painter.setPen(QPen(theme.color(hex_code, 170), 1))
    painter.setBrush(theme.color(theme.BG, 232))
    painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
    painter.setPen(theme.color(hex_code if hex_code == theme.WARN else theme.TEXT))
    painter.setFont(theme.font(14, QFont.Weight.DemiBold))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
