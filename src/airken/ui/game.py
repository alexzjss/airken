"""A tela dos jogos de treino. Cobre o monitor controlado; Esc ou o botão Sair fecham."""

from __future__ import annotations

import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPolygonF
from PySide6.QtWidgets import QWidget

from airken.catalog import BY_ID
from airken.games import AGAIN, HOW, LEAVE, NAMES, Game, GameView

from . import holo, theme
from .hands import draw_gesture

FRAME_MS = 16
POP = 0.45  # s do lampejo de acerto


class GameWindow(QWidget):
    again = Signal()
    left = Signal()

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("airken — treino")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.game: Game | None = None
        self.best = 0
        self.tuned: tuple[str, ...] = ()  # o que o jogo mudou no controle
        self._view = GameView("aim")
        self._pop: tuple[QPointF, float, bool] | None = None  # onde, quando, acertou
        self._mouse = QPointF(-1, -1)
        self._start = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self._tick)

    def play(self, game: Game, best: int) -> None:
        self.game, self.best, self.tuned = game, best, ()
        self._view, self._pop = game.view, None
        self._start = time.monotonic()
        self._timer.start()
        self.update()

    def _tick(self) -> None:
        if self.game is None:
            return
        before, view = self._view, self.game.view
        if view.index != before.index or (view.gained < 0 and before.combo > view.combo):
            spot = before.spot or before.cursor or (0.5, 0.5)
            self._pop = self._at(spot), time.monotonic(), view.gained > 0
        self._view = view
        self.update()
        if view.choice:
            self._chosen(view.choice)

    def _chosen(self, choice: str) -> None:
        self._timer.stop()
        (self.again if choice == "again" else self.left).emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._chosen("leave")
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._view.phase == "done":
            self._chosen("again")

    def mouseMoveEvent(self, event) -> None:
        self._mouse = event.position()

    def mousePressEvent(self, event) -> None:
        if self._box(LEAVE).contains(event.position()) and self._view.phase in ("done", "wait"):
            self._chosen("leave")
        elif self._view.phase == "done" and self._box(AGAIN).contains(event.position()):
            self._chosen("again")

    def closeEvent(self, event) -> None:
        self._timer.stop()
        super().closeEvent(event)

    # --- pintura ---

    def _at(self, spot: tuple[float, float]) -> QPointF:
        return QPointF(spot[0] * self.width(), spot[1] * self.height())

    def _box(self, box: tuple[float, float, float, float]) -> QRectF:
        return QRectF(self._at(box[:2]), self._at(box[2:]))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme.color(theme.BG))
        view, unit = self._view, self.height() / 100
        if view.phase in ("wait", "ready"):
            self._intro(painter, view, unit)
        else:
            self._head(painter, view, unit)
            if view.phase == "done":
                self._result(painter, view, unit)
            else:
                self._field(painter, view, unit)
        self._flash(painter, view, unit)
        if view.cursor is not None and not (view.phase == "wait"):
            at = self._at(view.cursor)
            radius = unit * (2.4 - 1.2 * view.pinch)
            holo.ring(painter, at, radius, theme.ACCENT, 2.5)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.TEXT))
            painter.drawEllipse(at, 3.5, 3.5)

    def _line(self, painter: QPainter, y: float, high: float, text: str, size: float, tone="",
              **options) -> None:  # fmt: skip
        unit = self.height() / 100
        rect = QRectF(self.width() * 0.08, y * unit, self.width() * 0.84, high * unit)
        holo.write(painter, rect, text, size * unit, tone, **options)

    def _intro(self, painter: QPainter, view: GameView, unit: float) -> None:
        self._line(painter, 10, 8, NAMES[view.game], 5)
        side = 44 * unit
        figure = QRectF((self.width() - side) / 2, 20 * unit, side, side)
        seconds = 1.0 if theme.MOTION == "none" else time.monotonic() - self._start
        gesture = BY_ID["click" if view.game == "aim" else view.game]
        draw_gesture(painter, gesture, figure, seconds)
        self._line(painter, 65, 6, HOW[view.game], 3)
        if view.phase == "ready":
            self._line(painter, 73, 5, "Prepare-se…", 2.4, theme.ACCENT)
            bar = QRectF(self.width() * 0.4, 80 * unit, self.width() * 0.2, 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.LINE))
            painter.drawRoundedRect(bar, 3, 3)
            bar.setWidth(bar.width() * view.count)
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawRoundedRect(bar, 3, 3)
        else:
            text = "Mostre a palma por meio segundo para começar"
            self._line(painter, 73, 5, text, 2.4, theme.ACCENT)
        self._line(painter, 92, 4, "Esc sai", 1.8, theme.MUTED, bold=False)

    def _head(self, painter: QPainter, view: GameView, unit: float) -> None:
        if view.phase == "done":
            return
        painter.setPen(Qt.PenStyle.NoPen)
        step = 2.2 * unit
        left = (self.width() - step * (view.total - 1)) / 2
        for index in range(view.total):
            on = index < view.index
            painter.setBrush(theme.color(theme.ACCENT if on else theme.LINE))
            painter.drawEllipse(QPointF(left + index * step, 5 * unit), 0.55 * unit, 0.55 * unit)
        rect = QRectF(4 * unit, 2 * unit, 30 * unit, 6 * unit)
        holo.write(painter, rect, f"{view.score}", 3.6 * unit, number=True, left=True)
        if view.combo >= 3:
            rect = QRectF(self.width() - 34 * unit, 2 * unit, 30 * unit, 6 * unit)
            painter.setFont(theme.font(round(2.4 * unit)))
            painter.setPen(theme.color(theme.ACCENT))
            text = f"{view.combo} seguidos"
            flags = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            painter.drawText(rect, int(flags), text)

    def _field(self, painter: QPainter, view: GameView, unit: float) -> None:
        if view.arrow is not None:
            self._arrow(painter, view, unit)
        elif view.slot is not None:
            side = view.size * self.height()
            for spot, tone, solid in (
                (view.slot, theme.MUTED, False), (view.spot, theme.ACCENT, True)
            ):  # fmt: skip
                at = self._at(spot)
                rect = QRectF(at.x() - side, at.y() - side, 2 * side, 2 * side)
                if solid:
                    if view.held:
                        holo.glow(painter, at, side * 2, tone, 90)
                    holo.glass(painter, rect, radius=1.6 * unit, alpha=250)
                else:
                    pen = holo.pen(tone, 2)
                    pen.setStyle(Qt.PenStyle.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRoundedRect(rect, 1.6 * unit, 1.6 * unit)
        elif view.spot is not None:
            at, radius = self._at(view.spot), view.size * self.height()
            holo.glow(painter, at, radius * 2.2, theme.ACCENT, 80)
            holo.ring(painter, at, radius, theme.ACCENT, 3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawEllipse(at, radius * 0.22, radius * 0.22)

    def _arrow(self, painter: QPainter, view: GameView, unit: float) -> None:
        center = QPointF(self.width() / 2, self.height() / 2)
        holo.ring(painter, center, 17 * unit, theme.LINE, 2)
        left = 360 * (1 - view.count)
        holo.arc(painter, 17 * unit, 90, left, theme.ACCENT, 3, center=center)
        x, y = view.arrow
        way, side = QPointF(x, y), QPointF(-y, x)
        tip = center + way * 9 * unit
        painter.setPen(holo.pen(theme.TEXT, 1.4 * unit))
        painter.drawLine(center - way * 9 * unit, tip)
        painter.drawPolyline(QPolygonF([
            tip - way * 6 * unit + side * 6 * unit, tip, tip - way * 6 * unit - side * 6 * unit,
        ]))  # fmt: skip

    def _flash(self, painter: QPainter, view: GameView, unit: float) -> None:
        if self._pop is None:
            return
        at, since, good = self._pop
        age = (time.monotonic() - since) / POP
        if age >= 1:
            self._pop = None
            return
        tone = theme.ACCENT if good else theme.WARN
        if theme.MOTION == "full":
            holo.ring(painter, at, (3 + 9 * age) * unit, tone, 3, round(220 * (1 - age)))
        text = f"+{view.gained}" if good else "errou"
        rect = QRectF(at.x() - 20 * unit, at.y() - (9 + 3 * age) * unit, 40 * unit, 5 * unit)
        holo.write(painter, rect, text, 3 * unit, tone)

    def _result(self, painter: QPainter, view: GameView, unit: float) -> None:
        self._line(painter, 12, 6, NAMES[view.game], 3, theme.MUTED)
        self._line(painter, 19, 14, f"{view.score}", 11, number=True)
        record = view.score > self.best > 0
        text = "Novo recorde" if record else f"Seu recorde: {max(self.best, view.score)}"
        self._line(painter, 34, 5, text, 2.6, theme.ACCENT if record else theme.MUTED)
        lines = [*self.tuned, *view.advice]
        if not lines:
            lines = ["O controle já está certo para a sua mão"] if view.game == "aim" else []
        for index, line in enumerate(lines[:4]):
            self._line(painter, 45 + 5 * index, 5, line, 2.4, bold=False)
        for box, name, text in ((AGAIN, "again", "De novo"), (LEAVE, "leave", "Sair")):
            rect = self._box(box)
            on = view.hover == name or rect.contains(self._mouse)
            if on:
                holo.glow(painter, rect.center(), rect.width() * 0.6, theme.ACCENT, 70)
            holo.glass(painter, rect, radius=1.6 * unit, alpha=250, on=on)
            holo.write(painter, rect, text, 2.8 * unit)
        text = "Clique com a pinça ou com o mouse. Esc sai"
        self._line(painter, 86, 4, text, 1.8, theme.MUTED, bold=False)
