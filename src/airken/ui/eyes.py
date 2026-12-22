"""A calibração do olhar: o lugar do celular, o ponto a seguir e, no fim, o olhar ao vivo."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QWidget

from airken.eyes import SETTLE, Course, Sight, Watch, measure
from airken.types import BodyFrame, Face

from . import holo, theme

FRAME_MS = 16
FRESH = 0.6  # s
NEAR, ENOUGH = 0.24, 0.17  # altura do rosto na imagem: bom, e o mínimo que ainda serve
TURNED = 14.0  # graus de rosto virado em relação ao celular
STEEP = 28.0
SMOOTH = 0.12
QUICK_MOST = 15.0  # s; o ajuste ao ligar nunca prende ninguém
VERDICTS = {
    "good": ("Seu olhar já controla sozinho", "Olhe para um botão até ele acender e confirme."),
    "fair": (
        "Dá para usar",
        "Nos alvos pequenos a tela vai ampliar mais. Celular mais perto e no centro melhora.",
    ),
    "poor": (
        "O olhar ainda erra demais",
        "Acerte o lugar do celular pelo guia, com luz no rosto, e repita.",
    ),
    "none": ("Não consegui ver seus olhos", "Confira a imagem do celular e a luz no rosto."),
}


def placement(face: Face | None) -> tuple[tuple[str, bool, str], ...]:
    """O que o guia confere: nome, se está bom e o que fazer."""
    if face is None:
        return (("Rosto", False, "Aponte o celular para o seu rosto"),)
    middle = 0.25 < face.x < 0.75 and 0.2 < face.y < 0.8
    across, along = abs(face.yaw) <= TURNED, abs(face.pitch) <= STEEP
    side = "direita" if face.yaw > 0 else "esquerda"
    return (
        ("Distância", face.size >= NEAR,
         "Aproxime o celular: 40 a 60 cm" if face.size < ENOUGH else "Um pouco mais perto"),
        ("De frente", across and along,
         f"Leve o celular para a sua {side}, até o meio da tela" if not across
         else "Incline o celular até ele encarar o seu rosto"),
        ("Rosto no meio", middle, "Aponte o celular para o rosto ficar no meio da imagem"),
    )  # fmt: skip


USE, AGAIN = (0.36, 0.60, 0.64, 0.69), (0.36, 0.72, 0.64, 0.80)


class EyesWindow(QWidget):
    closed = Signal(bool)  # a pessoa quer usar os olhos

    def __init__(
        self, sight: Sight, latest: Callable[[], BodyFrame | None], quick: bool = False
    ) -> None:
        """``quick``: só três pontos, sem perguntas, para quem acabou de ligar o controle."""
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("airken — olhar")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.BlankCursor)
        self._sight, self._latest = sight, latest
        self.course: Course | None = None
        self._watch = Watch()
        self._t, self._gone = -math.inf, False
        self._quick, self._opened = quick, time.perf_counter()
        self._face: Face | None = None  # suavizado, para o guia não piscar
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
            self.course = Course(self._sight, self.aspect, self._quick)
        body, row = self._latest(), None
        if body is not None and body.t > self._t and now - body.t < FRESH:
            self._t = body.t
            row = measure(body.face, body.aspect)
            self._see(body.face)
        self.course.update(now, row)
        view = self.course.view
        if self._quick:
            if view.phase == "wait" and view.seen:
                self.course.start(now)
            elif view.phase == "done" or now - self._opened > QUICK_MOST:
                self._leave(view.phase == "done" and view.verdict != "none")
                return
        if view.phase == "done":
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if row is not None and view.verdict != "none":
                self._watch.update(now, self._sight.see(row), row, self._sight.error)
        if view.step != self._step:
            self._step, self._dot_t = view.step, now
        self.update()

    def _see(self, face: Face | None) -> None:
        if face is None or self._face is None:
            self._face = face
            return
        old = self._face
        self._face = Face(*(
            getattr(old, name) + SMOOTH * (getattr(face, name) - getattr(old, name))
            for name in ("yaw", "pitch", "roll", "x", "y", "size")
        ))  # fmt: skip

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
            self._leave(True) if self.usable and not self._quick else self._start()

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
            if self._quick:
                self._line(painter, 46, "Procurando seus olhos…", 2.6, theme.WARN)
                self._line(painter, 92, "Esc pula", 1.8, theme.MUTED)
                return
            self._line(painter, 14, "Vamos ensinar o airken a seguir seu olhar", 4.2)
            tip = "Celular logo abaixo do meio da tela, em pé e reto para o seu rosto."
            self._line(painter, 24, tip, 2.4, theme.MUTED)
            self._guide(painter)
            if not view.seen:
                self._line(painter, 74, "Procurando seus olhos…", 2.6, theme.WARN)
            else:
                self._line(painter, 74, "Espaço ou um clique começa", 2.8, theme.ACCENT)
            how = "Siga o ponto com os olhos, sem mover muito a cabeça. Leva um minuto."
            self._line(painter, 81, how, 2.2)
            self._line(painter, 92, "Esc sai", 1.8, theme.MUTED)
        elif view.phase == "done":
            self._result(painter, view)
        else:
            self._dot(painter, view)

    def _guide(self, painter: QPainter) -> None:
        """O enquadramento ao vivo e o que falta acertar."""
        unit = self.height() / 100
        middle, face = self.width() / 2, self._face
        frame = QRectF(middle - 48 * unit, 34 * unit, 20 * unit, 35 * unit)
        checks = placement(face)
        good = all(ok for _, ok, _ in checks)
        holo.glass(painter, frame, radius=2 * unit, on=good)
        wanted = NEAR * 1.15 * frame.height()
        centre = frame.center()
        holo.ring(painter, centre, wanted / 2, theme.MUTED, 2, 150)
        if face is not None:
            x = frame.left() + min(max(face.x, 0.0), 1.0) * frame.width()
            y = frame.top() + min(max(face.y, 0.0), 1.0) * frame.height()
            radius = min(face.size, 0.5) * frame.height() / 2
            tone = theme.ACCENT if good else theme.WARN
            holo.ring(painter, QPointF(x, y), radius, tone, 3)
        for index, (name, ok, how) in enumerate(checks):
            y = (37 + 11 * index) * unit
            dot = QPointF(middle - 20 * unit, y + 2.6 * unit)
            holo.ring(painter, dot, 1.1 * unit, theme.ACCENT if ok else theme.WARN, 3)
            if ok:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.color(theme.ACCENT))
                painter.drawEllipse(dot, 0.6 * unit, 0.6 * unit)
            line = QRectF(middle - 16 * unit, y, 74 * unit, 4.6 * unit)
            holo.write(painter, line, name, 2.6 * unit, left=True)
            line.translate(0, 4.4 * unit)
            text, tone = ("Bom", theme.MUTED) if ok else (how, theme.WARN)
            holo.write(painter, line, text, 2.1 * unit, tone, left=True)

    def _dot(self, painter: QPainter, view) -> None:
        unit = self.height() / 100
        x, y = view.dot
        if view.phase != "follow" and view.before is not None and theme.MOTION != "none":
            # Desliza do ponto anterior: o olho o segue em vez de procurar
            part = min((time.perf_counter() - self._dot_t) / (SETTLE * 0.5), 1.0)
            part = part * part * (3 - 2 * part)
            x, y = (b + (a - b) * part for a, b in zip((x, y), view.before, strict=True))
        at = QPointF(x * self.width(), y * self.height())
        size = 2.0 if view.phase == "follow" else 3.4 - 2.4 * view.progress
        holo.ring(painter, at, unit * size, theme.ACCENT, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.TEXT))
        painter.drawEllipse(at, unit * 0.55, unit * 0.55)
        if not view.seen:
            self._line(painter, 30, "Não estou vendo seus olhos", 2.6, theme.WARN)
        elif view.phase == "follow" and view.progress < 0.08:
            self._line(painter, 62, "Siga o ponto com os olhos", 2.8)
        elif self._quick and view.step == 0:
            self._line(painter, 62, "Olhe para os três pontos", 2.8)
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
