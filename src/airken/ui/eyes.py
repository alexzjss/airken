"""A calibração do olhar: treze pontos, a cabeça girando e, no fim, o olhar ao vivo."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from airken.eyes import DOTS, SETTLE, Course, Sight, Watch, measure
from airken.types import BodyFrame

from . import holo, theme

FRAME_MS = 16
FRESH = 0.6  # s
SMALL = 0.15  # altura do rosto na imagem; menor que isso faltam pixels nos olhos
VERDICTS = {
    "good": ("Seu olhar já serve de cursor", "Os olhos levam, a mão corrige e a pinça clica."),
    "fair": (
        "Dá para usar, com a mão ajudando",
        "Para melhorar: celular mais perto, logo abaixo da tela, e luz no rosto.",
    ),
    "poor": (
        "O olhar ainda erra demais",
        "Ponha o celular logo abaixo da tela, mais perto do rosto, com luz na frente, e repita.",
    ),
    "none": ("Não consegui ver seus olhos", "Confira a imagem do celular e a luz no rosto."),
}
USE, AGAIN = (0.36, 0.60, 0.64, 0.69), (0.36, 0.72, 0.64, 0.80)


class EyesWindow(QWidget):
    closed = Signal(bool)  # a pessoa quer usar os olhos

    def __init__(self, sight: Sight, latest: Callable[[], BodyFrame | None]) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("airken — olhar")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._sight, self._latest = sight, latest
        self.course: Course | None = None
        self._watch = Watch()
        self._t, self._size, self._gone = -math.inf, 0.0, False
        self._dot_t, self._step = 0.0, -1
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.tick)
        self._timer.start()

    @property
    def aspect(self) -> float:
        return self.width() / max(self.height(), 1)

    def tick(self) -> None:
        now = time.perf_counter()
        if self.course is None:
            self.course = Course(self._sight, self.aspect)
        body, row = self._latest(), None
        if body is not None and body.t > self._t and now - body.t < FRESH:
            self._t = body.t
            row = measure(body.face, body.aspect)
            if body.face is not None:
                self._size = body.face.size
        self.course.update(now, row)
        view = self.course.view
        if view.phase == "done":
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if row is not None and view.verdict != "none":
                self._watch.update(now, self._sight.see(row), row, self._sight.error)
        if view.step != self._step:
            self._step, self._dot_t = view.step, now
        self.update()

    def _start(self) -> None:
        if self.course is None:
            return
        if self.course.view.phase == "wait" and self.course.view.seen:
            self.course.start(time.perf_counter())
        elif self.course.view.phase == "done":
            self.course, self._step = None, -1
            self._watch.reset()
            self.setCursor(Qt.CursorShape.BlankCursor)

    def _leave(self, accepted: bool) -> None:
        if not self._gone:
            self._gone = True
            self._timer.stop()
            self.closed.emit(accepted)

    @property
    def usable(self) -> bool:
        view = self.course.view if self.course else None
        return view is not None and view.phase == "done" and view.verdict in ("good", "fair")

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._leave(False)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self._leave(True) if self.usable else self._start()

    def mousePressEvent(self, event) -> None:
        phase = self.course.view.phase if self.course else ""
        if phase == "wait":
            self._start()
        elif phase == "done" and self._box(AGAIN).contains(event.position()):
            self._start()
        elif self.usable and self._box(USE).contains(event.position()):
            self._leave(True)

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        self._leave(False)

    # --- pintura ---

    def _box(self, box: tuple[float, float, float, float]) -> QRectF:
        wide, tall = self.width(), self.height()
        return QRectF(QPointF(box[0] * wide, box[1] * tall), QPointF(box[2] * wide, box[3] * tall))

    def _line(self, painter: QPainter, y: float, text: str, size: float, tone: str = "") -> None:
        unit = self.height() / 100
        rect = QRectF(self.width() * 0.06, y * unit, self.width() * 0.88, size * 2 * unit)
        holo.write(painter, rect, text, size * unit, tone)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme.color(theme.BG))
        if self.course is None:
            return
        view = self.course.view
        if view.phase == "wait":
            self._line(painter, 24, "Vamos ensinar o airken a seguir seu olhar", 4.2)
            self._line(painter, 36, "Olhe para cada ponto até ele sumir. Leva meio minuto.", 2.6)
            tip = "Celular logo abaixo da tela, reto para o seu rosto, e luz na sua frente."
            self._line(painter, 43, tip, 2.2, theme.MUTED)
            if not view.seen:
                self._line(painter, 60, "Procurando seus olhos…", 2.6, theme.WARN)
            else:
                if self._size < SMALL:
                    near = "Seu rosto está pequeno na imagem: aproxime o celular se puder."
                    self._line(painter, 54, near, 2.2, theme.WARN)
                self._line(painter, 60, "Espaço ou um clique começa", 2.6, theme.ACCENT)
            self._line(painter, 92, "Esc sai", 1.8, theme.MUTED)
        elif view.phase == "done":
            self._result(painter, view)
        else:
            self._dot(painter, view)

    def _dot(self, painter: QPainter, view) -> None:
        unit = self.height() / 100
        x, y = view.dot
        if view.phase == "dots" and view.step > 0 and theme.MOTION != "none":
            # Desliza do ponto anterior: o olho o segue em vez de procurar
            part = min((time.perf_counter() - self._dot_t) / (SETTLE * 0.5), 1.0)
            part = part * part * (3 - 2 * part)
            before = DOTS[view.step - 1]
            x, y = (b + (a - b) * part for a, b in zip((x, y), before, strict=True))
        at = QPointF(x * self.width(), y * self.height())
        holo.ring(painter, at, unit * (3.4 - 2.4 * view.progress), theme.ACCENT, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.TEXT))
        painter.drawEllipse(at, unit * 0.55, unit * 0.55)
        if not view.seen:
            self._line(painter, 30, "Não estou vendo seus olhos", 2.6, theme.WARN)
        elif view.phase == "turn":
            text = "Sem tirar os olhos do ponto, gire a cabeça devagar em círculo"
            self._line(painter, 30, text, 2.8)

    def _result(self, painter: QPainter, view) -> None:
        title, text = VERDICTS[view.verdict]
        self._line(painter, 22, title, 4.2)
        if view.verdict != "none":
            share = f"Erro médio: {view.error:.0%} da altura da tela"
            self._line(painter, 33, share, 2.6, theme.ACCENT)
        self._line(painter, 40, text, 2.2, theme.MUTED)
        if view.verdict != "none":
            self._line(painter, 47, "O anel segue seu olhar. Confira.", 2.2, theme.MUTED)
        for box, label, on in ((USE, "Usar os olhos", self.usable), (AGAIN, "Repetir", True)):
            if on:
                rect = self._box(box)
                holo.glass(painter, rect, radius=14, on=box is USE)
                holo.write(painter, rect, label, self.height() * 0.026)
        self._line(painter, 92, "Esc sai sem mudar nada", 1.8, theme.MUTED)
        if self._watch.place is not None and view.verdict != "none":
            place = self._watch.place * self.height()
            radius = max(view.error, 0.03) * self.height()
            holo.ring(painter, QPointF(*place), radius, theme.ACCENT, 3, 170)
