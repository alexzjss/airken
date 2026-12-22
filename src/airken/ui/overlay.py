"""HUD transparente sobre um monitor: cursor virtual e estados dos gestos.

A janela nunca recebe clique nem foco. Só as áreas que mudaram são repintadas, porque
recompor uma tela 4K translúcida inteira a cada quadro custaria caro.
"""

from __future__ import annotations

import math
import sys
import time
from collections import deque

import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
    QPolygonF,
    QRegion,
    QScreen,
)
from PySide6.QtWidgets import QWidget

from airken.catalog import BY_ID, Gesture
from airken.hints import ghost_of
from airken.types import EngineState, Mode, Target

from . import holo, theme
from .hands import draw_gesture, still
from .holo import arc as _arc
from .holo import pen as _pen
from .holo import ring as _ring
from .holo import stroke as _stroke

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
HIGHLIGHT = 0.1  # s: entrada, saída e troca do alvo previsto
HIGHLIGHT_FILL = 40_000  # px²: só alvos pequenos ganham preenchimento, que custa repintar
HIGHLIGHT_PAD = 4  # o contorno fica fora do elemento, para não cobrir o texto
HIGHLIGHT_REACH = 240  # px: além disso o contorno não desliza, aparece no alvo novo
PINCH_SMOOTHING = 0.035  # s: constante de tempo do fechamento do retículo
BEACON_Y = 13  # px: centro do sinal de estado, no alto da tela
BEACON_SIZE = 8
RECORD_X = 22  # px à direita do sinal
CHARGE = 0.38  # s: o mesmo tempo que o motor leva para abrir o anel
TRAIL = 0.16  # s de rastro
TRAIL_SPEED = 0.9  # alturas de tela por segundo; devagar, o rastro só sujaria a mira
HAND_PALM = 52  # px da palma no contorno da mão
BONES = ((0, 1, 2, 3, 4), (0, 5, 6, 7, 8), (5, 9, 10, 11, 12), (9, 13, 14, 15, 16),
         (13, 17, 18, 19, 20), (0, 17))  # fmt: skip
BURST, BURST_REACH = 0.34, 150  # s e px do risco de uma janela jogada
THROWN = 1.0  # alturas de tela por segundo ao abrir a mão
HINT_Y = 0.9
GHOST_SIZE = 120  # px
# O que o sinal diz: cor e se o ponto do meio está aceso
BEACONS = {
    "ready": ("MUTED", False),  # ligado, sem ver a mão
    "hand": ("ACCENT", True),
    "paused": ("WARN", False),
    "listening": ("RECORD", True),
}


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
        self._recording = False
        self._beacon = ""
        self._hint = ""
        self._ghost: Gesture | None = None  # a mão transparente que mostra o gesto da dica
        self._ghost_at = 0.0
        self.show_ghost = True
        self.show_trail = True
        self._trail: deque[tuple[float, QPointF, bool]] = deque()  # quando, onde, depressa
        self._hand: np.ndarray | None = None  # os 21 pontos em px, com a pinça na origem
        self._outline = QPainterPath()
        self._moves: deque[tuple[float, QPointF]] = deque(maxlen=12)
        self._burst: tuple[float, QPointF, QPointF] | None = None  # quando, onde, para onde
        self._paused = self._laser = False
        self._target: Target | None = None
        # (início, retângulo de, retângulo para, opacidade de, opacidade para)
        self._highlight: tuple[float, QRectF, QRectF, float, float] | None = None
        self._pinch = 0.0  # pinça desenhada: segue a medida sem saltar
        self._pinch_at = 0.0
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
        if previous.mode is Mode.IDLE:
            self._pinch, self._pinch_at = state.pinch, now
        if state.mode is Mode.IDLE and previous.mode is not Mode.IDLE:
            self.update_target(None)  # sem controle não há alvo, mesmo se ninguém avisar
        if state.mode != previous.mode:
            self._mode_since = now
            released = previous.mode is Mode.PINCHING and state.mode is Mode.POINTING
            if previous.mode is Mode.GRABBING:
                self._throw(now)
            if released and state.cursor is not None:
                self._ripple = (now, self._to_widget(state.cursor))
            if state.mode is not Mode.IDLE or self._ripple:
                self._timer.start()
        if state.cursor is not None and state.cursor != previous.cursor:
            self._leave_trail(now, state)
            self._moves.append((now, self._to_widget(state.cursor)))
        self._state = state
        self._follow_pinch(now)
        self._invalidate()

    def update_target(self, target: Target | None) -> None:
        """Realça o elemento que o cursor deve atingir; None apaga."""
        if target == self._target:
            return
        self._target = target
        now = time.perf_counter()
        current = self._highlight_now(now)
        if target is None:
            if current is None:
                return
            rect, alpha = current
            self._highlight = (now, rect, rect, alpha, 0.0)
        else:
            to = self._target_rect(target)
            if current is not None and _distance(current[0], to) < HIGHLIGHT_REACH:
                start, alpha = current
            else:
                start, alpha = to.adjusted(-5, -5, 5, 5), 0.0  # assenta sobre o alvo
            self._highlight = (now, start, to, alpha, 1.0)
        self._timer.start()
        self._invalidate()

    def set_recording(self, active: bool) -> None:
        if active != self._recording:
            self._recording = active
            self._invalidate()

    def set_beacon(self, state: str) -> None:
        """O sinal no alto da tela: uma chave de ``BEACONS``; vazio esconde."""
        if state != self._beacon:
            self._beacon = state
            self._invalidate()

    def set_hint(self, text: str) -> None:
        """Dica de gesto, embaixo; vazia some."""
        if text != self._hint:
            self._hint = text
            self._ghost = BY_ID.get(ghost_of(text)) if text else None
            self._ghost_at = time.perf_counter()
            self._invalidate()
            if self._ghost is not None and self.show_ghost and theme.MOTION == "full":
                self._timer.start()

    def set_hand(self, points: np.ndarray | None, aspect: float = 1.0) -> None:
        """Os 21 pontos da mão que controla, como a câmera os vê; ``None`` esconde."""
        if points is None:
            if self._hand is not None:
                self._hand = None
                self._invalidate()
            return
        flat = np.asarray(points, float) * (aspect, 1.0)
        palm = float(np.linalg.norm(flat[[5, 9, 17]] - flat[0], axis=1).mean())
        if not math.isfinite(palm) or palm < 1e-4:
            return
        shape = (flat - (flat[4] + flat[8]) / 2) / palm * HAND_PALM
        # Metade do caminho por imagem: some o tremor da câmera, fica o gesto
        self._hand = shape if self._hand is None else self._hand + (shape - self._hand) * 0.5
        self._outline = _outline(self._hand)
        self._invalidate()

    def _shows_hand(self) -> bool:
        return (
            self._hand is not None
            and self._state.cursor is not None
            and self._state.mode not in (Mode.IDLE, Mode.ARMING, Mode.CLOSING)
            and not self._state.fine
            and not self._laser
            and not self._focused
        )

    @property
    def _focused(self) -> bool:
        """O foco salta de elemento em elemento: quem mostra onde se está é o contorno."""
        return self._state.step and self._target is not None

    def _throw(self, now: float) -> None:
        """Se a mão abriu em movimento, a janela foi jogada: um risco mostra para onde."""
        recent = [move for move in self._moves if now - move[0] < 0.12]
        if self._hand is None or len(recent) < 2 or theme.MOTION != "full":
            return
        (t0, a), (t1, b) = recent[0], recent[-1]
        away = _length(a, b)
        if away > THROWN * self.height() * max(t1 - t0, 0.02):
            self._burst = (now, b, (b - a) / away)
            self._timer.start()

    def set_laser(self, on: bool) -> None:
        """Apresentando, o cursor vira um ponto de luz que a plateia enxerga."""
        if on != self._laser:
            self._laser = on
            self._invalidate()

    def set_paused(self, paused: bool) -> None:
        if paused != self._paused:
            self._paused = paused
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

    def _target_rect(self, target: Target) -> QRectF:
        top_left = self._to_widget((target.x0, target.y0))
        bottom_right = self._to_widget((target.x1, target.y1))
        p = HIGHLIGHT_PAD
        rect = QRectF(top_left, bottom_right).adjusted(-p, -p, p, p)
        # Alvo encostado na borda (abas, barra de tarefas): o contorno continua visível.
        return rect.intersected(QRectF(2, 2, self.width() - 4, self.height() - 4))

    def _highlight_now(self, now: float) -> tuple[QRectF, float] | None:
        if self._highlight is None:
            return None
        start, a, b, alpha_a, alpha_b = self._highlight
        t = min(max((now - start) / HIGHLIGHT, 0.0), 1.0) if theme.MOTION != "none" else 1.0
        eased = 1 - (1 - t) ** 3
        alpha = alpha_a + (alpha_b - alpha_a) * eased
        if alpha <= 0.001 and alpha_b == 0:
            return None

        def mix(x: float, y: float) -> float:
            return x + (y - x) * eased

        rect = QRectF(
            mix(a.x(), b.x()),
            mix(a.y(), b.y()),
            mix(a.width(), b.width()),
            mix(a.height(), b.height()),
        )
        return rect, alpha

    def _highlight_moving(self, now: float) -> bool:
        return self._highlight is not None and now - self._highlight[0] < HIGHLIGHT

    def _follow_pinch(self, now: float) -> None:
        dt = max(now - self._pinch_at, 0.0)
        self._pinch_at = now
        self._pinch += (self._state.pinch - self._pinch) * (1 - math.exp(-dt / PINCH_SMOOTHING))
        if not self._pinch_settled():
            self._timer.start()

    def _leave_trail(self, now: float, state: EngineState) -> None:
        if not self.show_trail or theme.MOTION != "full" or state.mode is not Mode.POINTING:
            self._trail.clear()
            return
        here = self._to_widget(state.cursor)
        fast = False
        if self._trail:
            when, last, _ = self._trail[-1]
            away = _length(here, last)
            fast = away > TRAIL_SPEED * self.height() * max(now - when, 0.004)
        self._trail.append((now, here, fast))
        if fast:
            self._timer.start()

    def _trail_lines(self, now: float) -> list[tuple[QPointF, QPointF, float]]:
        """Trechos ainda visíveis e o quanto de cada um resta (1 = recém-passado)."""
        while self._trail and now - self._trail[0][0] > TRAIL:
            self._trail.popleft()
        points = list(self._trail)
        return [
            (a[1], b[1], 1 - (now - b[0]) / TRAIL)
            for a, b in zip(points, points[1:], strict=False)
            if b[2]
        ]

    def _pinch_settled(self) -> bool:
        return self._state.mode is not Mode.POINTING or abs(self._state.pinch - self._pinch) < 0.02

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
        metrics = QFontMetrics(theme.font(round(14 * theme.SCALE), QFont.Weight.DemiBold))
        width = metrics.horizontalAdvance(text) + 32 * theme.SCALE
        height = 32 * theme.SCALE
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

    def _paused_rect(self) -> QRectF | None:
        if not self._paused:
            return None
        return self._pill_rect("Pausado", QPointF(self.width() / 2, 36 + 16 * theme.SCALE))

    def _signals(self) -> list[float]:
        """Onde há sinais no alto da tela: o de estado e o de gravação."""
        x = self.width() / 2
        return [x] * bool(self._beacon) + [x + RECORD_X] * self._recording

    def _hint_rect(self) -> QRectF | None:
        if not self._hint:
            return None
        return self._pill_rect(self._hint, QPointF(self.width() / 2, self.height() * HINT_Y))

    def _ghost_rect(self) -> QRectF | None:
        hint = self._hint_rect()
        if hint is None or self._ghost is None or not self.show_ghost:
            return None
        wide = GHOST_SIZE * theme.SCALE * (1.7 if self._ghost.other else 1.0)
        tall = GHOST_SIZE * theme.SCALE
        return QRectF(hint.center().x() - wide / 2, hint.top() - tall - 6, wide, tall)

    def _flash_rect(self) -> QRectF | None:
        if self._flash is None:
            return None
        # Avisos ficam abaixo de "Pausado"
        y = 36 + (56 if self._paused else 16) * theme.SCALE
        return self._pill_rect(self._flash[1], QPointF(self.width() / 2, y))

    def _region(self) -> QRegion:
        region = QRegion()

        def around(center: QPointF) -> QRect:
            e = CURSOR_EXTENT
            return QRectF(center.x() - e, center.y() - e, 2 * e, 2 * e).toAlignedRect()

        if self._state.mode is not Mode.IDLE:
            if self._state.cursor is not None or self._state.mode is Mode.ARMING:
                region += around(self._anchor())
        highlight = self._highlight_now(time.perf_counter())
        if highlight is not None:
            # Em alvos grandes, só a moldura: o miolo nunca é repintado.
            rect = highlight[0]
            ring = QRegion(rect.adjusted(-5, -5, 5, 5).toAlignedRect())
            inner = rect.adjusted(9, 9, -9, -9)
            if inner.width() > 0 and inner.height() > 0 and not _filled(rect):
                ring -= QRegion(inner.toRect())
            region += ring
        for x in self._signals():
            region += QRectF(x - 12, BEACON_Y - 12, 24, 24).toAlignedRect()
        if self._ripple:
            region += around(self._ripple[1])
        if self._shows_hand():
            low, high = self._hand.min(axis=0), self._hand.max(axis=0)
            box = QRectF(QPointF(*low), QPointF(*high)).translated(self._anchor())
            region += box.adjusted(-14, -14, 14, 14).toAlignedRect()
        if self._burst:
            _, at, way = self._burst
            box = QRectF(at, at + way * BURST_REACH).normalized()
            region += box.adjusted(-34, -34, 34, 34).toAlignedRect()
        for a, b, _ in self._trail_lines(time.perf_counter()):
            # Em pedaços: a caixa de uma diagonal longa repintaria meia tela
            pieces = max(int(_length(a, b) // 60), 1)
            for n in range(pieces):
                piece = QRectF(a + (b - a) * (n / pieces), a + (b - a) * ((n + 1) / pieces))
                region += piece.normalized().adjusted(-7, -7, 7, 7).toAlignedRect()
        rects = (
            self._label_rect(), self._paused_rect(), self._flash_rect(), self._hint_rect(),
            self._ghost_rect(),
        )  # fmt: skip
        for rect in rects:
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
            (self._state.mode is not Mode.IDLE and now - self._mode_since < TRANSITION)
            or self._ripple is not None
            or self._burst is not None
            or self._highlight_moving(now)
            or not self._pinch_settled()
            or (self._state.mode is Mode.CHOOSING and now - self._mode_since < CHARGE + 0.05)
            or bool(self._trail_lines(now))
            or (self._ghost_rect() is not None and theme.MOTION == "full")
        )

    def _tick(self) -> None:
        now = time.perf_counter()
        if self._ripple and now - self._ripple[0] > RIPPLE:
            self._ripple = None
        if self._burst and now - self._burst[0] > BURST:
            self._burst = None
        if self._flash and now - self._flash[0] > FLASH_HOLD + FLASH_FADE:
            self._flash = None
        # Pelo timer de espera, não pela idade: ele pode disparar um pouco antes da hora.
        fading = self._flash is not None and not self._flash_wait.isActive()
        self._follow_pinch(now)
        if self._highlight and self._target is None and not self._highlight_moving(now):
            self._highlight = None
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
        highlight = self._highlight_now(now)
        if highlight is not None:
            _highlight(painter, *highlight, strong=self._focused)
        for a, b, left in self._trail_lines(now):
            _stroke(painter, lambda a=a, b=b: painter.drawLine(a, b), theme.ACCENT,
                    0.6 + 3.4 * left, round(200 * left))  # fmt: skip
        if self._shows_hand():
            painter.save()
            painter.translate(self._anchor())
            _ghost(
                painter,
                self._outline,
                self._hand,
                self._ghost_light(),
                min(max(self._pinch, 0.0), 1.0),
            )
            painter.restore()
        if self._burst:
            _streaks(painter, *self._burst[1:], min((now - self._burst[0]) / BURST, 1.0))
        if self._beacon:
            self._paint_beacon(painter)
        if self._recording:
            _record_dot(painter, QPointF(self.width() / 2 + RECORD_X, BEACON_Y))
        paused = self._paused_rect()
        if paused is not None:
            _pill(painter, paused, "Pausado", theme.WARN)
        if mode is not Mode.IDLE and (self._state.cursor is not None or mode is Mode.ARMING):
            intro = min((now - self._mode_since) / TRANSITION, 1.0)
            eased = 1 - (1 - intro) ** 3
            painter.save()
            painter.translate(self._anchor())
            # Pinçar e apontar trocam o tempo todo: ali a escala pulsaria.
            if mode not in (Mode.POINTING, Mode.PINCHING):
                painter.scale(1.18 - 0.18 * eased, 1.18 - 0.18 * eased)
                painter.setOpacity(0.35 + 0.65 * eased)
            if not self._focused:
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
        hint = self._hint_rect()
        if hint is not None:
            _pill(painter, hint, self._hint, theme.ACCENT)
        ghost = self._ghost_rect()
        if ghost is not None:
            seconds = now - self._ghost_at if theme.MOTION == "full" else still(self._ghost.clip)
            painter.setOpacity(0.75)
            draw_gesture(painter, self._ghost, ghost, seconds)
            painter.setOpacity(1)
        flash = self._flash_rect()
        if flash is not None:
            age = now - self._flash[0]
            painter.setOpacity(max(0.0, min(1.0, 1 - (age - FLASH_HOLD) / FLASH_FADE)))
            _pill(painter, flash, self._flash[1], theme.ACCENT)

    def _ghost_light(self) -> float:
        """Discreta sobre um botão, para não tapar o que se mira; acesa quando segura algo."""
        if self._state.mode is Mode.POINTING:
            return 0.35 if self._target is not None else 0.6
        return 1.0

    def _paint_beacon(self, painter: QPainter) -> None:
        name, lit = BEACONS[self._beacon]
        tone = getattr(theme, name)
        center = QPointF(self.width() / 2, BEACON_Y)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(holo.HALO, 150))
        painter.drawEllipse(center, BEACON_SIZE + 3, BEACON_SIZE + 3)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for middle in (45, 225):
            _arc(painter, BEACON_SIZE, middle - 58, 116, tone, 1.8, center=center)
        if lit:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(tone))
            painter.drawEllipse(center, 3, 3)

    def _paint_mode(self, painter: QPainter) -> None:
        # O centro fica sempre vazio: o ponteiro real do Windows está ali.
        state = self._state
        origin = QPointF(0, 0)
        if self._laser and state.mode in (Mode.POINTING, Mode.PINCHING):
            pinch = min(max(self._pinch, 0.0), 1.0)
            holo.glow(painter, origin, 46 - 10 * pinch, theme.ACCENT, 210)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.TEXT))
            painter.drawEllipse(origin, 8 - 2 * pinch, 8 - 2 * pinch)
            return
        progress = min(max(state.progress, 0.0), 1.0)
        match state.mode:
            case Mode.POINTING if state.fine:
                holo.ticks(painter, origin, 21, 5, 24, theme.ACCENT, 220)
                _ring(painter, origin, 25, theme.ACCENT, 1.2, alpha=170)
                pinch = min(max(self._pinch, 0.0), 1.0)
                if pinch > 0.05:
                    for middle in (45, 225):
                        _arc(painter, 25, middle - 90 * pinch, 180 * pinch, theme.ACCENT, 2.8)
            case Mode.POINTING:
                # O símbolo do airken: polegar e indicador, que fecham com a pinça medida
                pinch = min(max(self._pinch, 0.0), 1.0)
                radius, half = 30 - 8 * pinch, 34 + 56 * pinch
                for middle in (45, 225):
                    _arc(painter, radius, middle - half, 2 * half, theme.ACCENT, 1.8 + pinch)
                if pinch < 0.9:
                    alpha = round(150 * (1 - pinch))
                    for middle in (0, 90, 180, 270):
                        _arc(painter, 37, middle - 4, 8, theme.ACCENT, 1.2, alpha)
            case Mode.PINCHING:
                holo.glow(painter, origin, 44, theme.ACCENT, 70)
                _ring(painter, origin, 22, theme.ACCENT, 3.2)
                _ring(painter, origin, 28, theme.ACCENT, 1.2, alpha=150)
            case Mode.CHOOSING:
                filled = min((time.perf_counter() - self._mode_since) / CHARGE, 1.0)
                _ring(painter, origin, 30, theme.ACCENT, 1.2, alpha=110)
                _arc(painter, 30, 90, -360 * filled, theme.ACCENT, 3)
            case Mode.SCROLLING:
                for middle in (0, 180):
                    _arc(painter, 25, middle - 48, 96, theme.ACCENT, 1.8)
                for direction in (-1, 1):
                    for offset in (28, 35):
                        _chevron(painter, 0, direction * offset, 0, direction, theme.ACCENT)
            case Mode.GRABBING:
                _brackets(painter, 28, theme.ACCENT)
                for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
                    _chevron(painter, dx * 38, dy * 38, dx, dy, theme.ACCENT)
            case Mode.ARMING:
                holo.ticks(painter, origin, 40, 5, 36, theme.TEXT, 120, lit=progress)
                _ring(painter, origin, 31, theme.TEXT, 1.2, alpha=80)
                _arc(painter, 31, 90, -360 * progress, theme.ACCENT, 3.2)
                if state.cursor is None:
                    _palm(painter, theme.ACCENT)
            case Mode.CLOSING:
                _ring(painter, origin, 34, theme.WARN, 1.4, alpha=90)
                _arc(painter, 34, 90, -360 * progress, theme.WARN, 4.2)
                for sx in (-1, 1):  # X discreto acima do anel, longe do ponteiro
                    painter.setPen(_pen(theme.WARN, 2))
                    painter.drawLine(QPointF(-4 * sx, -48), QPointF(4 * sx, -40))


def _length(a: QPointF, b: QPointF) -> float:
    return math.hypot(a.x() - b.x(), a.y() - b.y())


def _distance(a: QRectF, b: QRectF) -> float:
    return _length(a.center(), b.center())


def _filled(rect: QRectF) -> bool:
    return rect.width() * rect.height() <= HIGHLIGHT_FILL


def _highlight(painter: QPainter, rect: QRectF, alpha: float, strong: bool = False) -> None:
    radius = min(9.0, rect.height() / 2)
    if _filled(rect):
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.ACCENT, int(44 * alpha)))
        painter.drawRoundedRect(rect, radius, radius)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    width = 2.6 if strong else 1.4
    for each in (_pen(holo.HALO, 5, int(130 * alpha)), _pen(theme.ACCENT, width, int(200 * alpha))):
        painter.setPen(each)
        painter.drawRoundedRect(rect, radius, radius)
    painter.setOpacity(alpha)
    holo.corners(painter, rect, radius, theme.ACCENT, 3.2)
    painter.setOpacity(1)


def _outline(hand: np.ndarray) -> QPainterPath:
    """O contorno da mão: os ossos engrossados, com a palma preenchida."""
    spots = [QPointF(x, y) for x, y in hand]
    bones = QPainterPath()
    for line in BONES:
        bones.moveTo(spots[line[0]])
        for index in line[1:]:
            bones.lineTo(spots[index])
    wide = QPainterPathStroker()
    wide.setWidth(HAND_PALM * 0.24)
    wide.setCapStyle(Qt.PenCapStyle.RoundCap)
    wide.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    palm = QPainterPath()
    palm.addPolygon(QPolygonF([spots[n] for n in (0, 5, 9, 13, 17, 0)]))
    return wide.createStroke(bones).united(palm).simplified()


def _ghost(
    painter: QPainter, outline: QPainterPath, hand: np.ndarray, light: float, pinch: float
) -> None:
    painter.setPen(_pen(holo.HALO, 3.4, round(80 * light)))
    painter.setBrush(theme.color(theme.ACCENT, round(16 * light)))
    painter.drawPath(outline)
    painter.setPen(_pen(theme.ACCENT, 1.3, round(190 * light)))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(outline)
    if pinch > 0.05:
        for index in (4, 8):
            holo.glow(painter, QPointF(*hand[index]), 10, theme.ACCENT, round(200 * pinch))


def _streaks(painter: QPainter, at: QPointF, way: QPointF, age: float) -> None:
    side = QPointF(-way.y(), way.x())
    head = 1 - (1 - age) ** 3
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for n in (-2, -1, 0, 1, 2):
        reach = BURST_REACH * (1 - 0.18 * abs(n))
        start = at + side * (11 * n) + way * reach * max(head - 0.35, 0.0)
        end = at + side * (11 * n) + way * reach * head
        painter.setPen(_pen(theme.ACCENT, 2.2 - 0.4 * abs(n), round(220 * (1 - age))))
        painter.drawLine(start, end)


def _record_dot(painter: QPainter, center: QPointF) -> None:
    painter.setPen(QPen(theme.color("#04080c", 150), 2))
    painter.setBrush(theme.color(theme.RECORD))
    painter.drawEllipse(center, 5.5, 5.5)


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
    holo.glass(painter, rect, hex_code, radius=rect.height() / 2, alpha=234)
    tone = hex_code if hex_code == theme.WARN else theme.TEXT
    painter.setFont(theme.font(round(14 * theme.SCALE), QFont.Weight.DemiBold))
    painter.setPen(theme.color(tone))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
