"""Treino dos gestos: quatro poses, uma instrução grande e o progresso.

Feito para ser lido a um metro, com a prévia da câmera ao lado. As mãos são desenhadas
por código, para a interface não depender de arquivos de imagem.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPainterPathStroker, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from . import theme

# (passo, nome curto, instrução usada se o motor não mandar uma)
STEPS = (
    ("relax", "Relaxada", "Deixe a mão aberta e relaxada"),
    ("pinch", "Pinça", "Junte o polegar e o indicador"),
    ("middle", "Médio", "Junte o polegar e o dedo médio"),
    ("scroll", "Rolagem", "Estenda dois dedos juntos"),
)
COMFORT = (
    ("still", "Parada", "Aponte e segure a mão parada"),
    ("wide", "De lado a lado", "Leve a mão de um lado ao outro"),
    ("light", "Toque leve", "Toque o polegar no indicador de leve"),
)
COURSES = {"train": ("TREINO DOS SEUS GESTOS", STEPS), "comfort": ("TESTE DE CONFORTO", COMFORT)}
ACTIVE = {step for _, steps in COURSES.values() for step, _, _ in steps}
CLOSE_AFTER_MS = 4000

# Poses em uma caixa de 100 x 100, palma para a câmera. Cada dedo é uma linha da base à
# ponta; os dedos em "front" passam por cima dos outros.
_PALM = ((35, 57), (70, 60), (68, 80), (62, 93), (43, 93), (34, 80))
_INDEX = ((41, 60), (37, 40), (34, 18))
_MIDDLE = ((51, 58), (51, 36), (51, 11))
_RING = ((60, 60), (63, 40), (66, 18))
_PINKY = ((67, 65), (73, 50), (79, 33))
_THUMB = ((40, 82), (27, 71), (17, 54))
POSES = {
    "relax": {"back": (_INDEX, _MIDDLE, _RING, _PINKY, _THUMB), "front": (), "touch": None},
    "pinch": {
        "back": (_MIDDLE, _RING, _PINKY),
        "front": (((42, 82), (25, 71), (20, 53)), ((41, 61), (31, 40), (20, 48))),
        "touch": (20, 50),
    },
    "middle": {
        "back": (_INDEX, _RING, _PINKY),
        "front": (((42, 82), (25, 74), (20, 58)), ((51, 58), (36, 40), (21, 55))),
        "touch": (20, 56),
    },
    "scroll": {
        "back": (((60, 63), (63, 54)), ((67, 68), (72, 61))),
        "front": (
            ((42, 61), (42, 38), (42, 13)),
            ((53, 59), (53, 36), (53, 10)),
            ((38, 82), (37, 69), (54, 69)),
        ),
        "touch": None,
    },
}
POSES |= {"still": POSES["relax"], "wide": POSES["relax"], "light": POSES["pinch"]}
FINGER_WIDTH = 10.5


def _finger(points) -> QPainterPath:
    line = QPainterPath(QPointF(*points[0]))
    if len(points) == 3:
        line.quadTo(QPointF(*points[1]), QPointF(*points[2]))
    else:
        line.lineTo(QPointF(*points[1]))
    stroker = QPainterPathStroker()
    stroker.setWidth(FINGER_WIDTH)
    stroker.setCapStyle(Qt.PenCapStyle.RoundCap)
    return stroker.createStroke(line).simplified()


def draw_hand(
    painter: QPainter, rect: QRectF, pose: str, hex_code: str, fill: str, width: float
) -> None:
    spec = POSES[pose]
    scale = min(rect.width(), rect.height()) / 100
    painter.save()
    painter.translate(rect.center().x() - 50 * scale, rect.center().y() - 50 * scale)
    painter.scale(scale, scale)
    palm = QPainterPath(QPointF(*_PALM[0]))
    for point in _PALM[1:]:
        palm.lineTo(QPointF(*point))
    palm.closeSubpath()
    for finger in spec["back"]:
        palm = palm.united(_finger(finger))
    pen = QPen(theme.color(hex_code), width / scale)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(theme.color(fill))
    painter.drawPath(palm.simplified())
    for finger in spec["front"]:
        painter.drawPath(_finger(finger))

    accent = QPen(theme.color(theme.ACCENT), width * 1.2 / scale)
    accent.setCapStyle(Qt.PenCapStyle.RoundCap)
    accent.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(accent)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if spec["touch"]:  # onde os dedos se encontram
        painter.drawEllipse(QPointF(*spec["touch"]), 9.5, 9.5)
    if pose == "scroll":  # sobe e desce
        x = 76
        painter.drawLine(QPointF(x, 12), QPointF(x, 46))
        for y, d in ((12, 1), (46, -1)):
            tip = QPointF(x, y)
            painter.drawPolyline([QPointF(x - 6, y + 7 * d), tip, QPointF(x + 6, y + 7 * d)])
    if pose == "wide":  # vai e volta
        painter.drawLine(QPointF(8, 104), QPointF(92, 104))
        for x, d in ((8, 1), (92, -1)):
            tip = QPointF(x, 104)
            painter.drawPolyline([QPointF(x + 7 * d, 98), tip, QPointF(x + 7 * d, 110)])
    painter.restore()


class PoseView(QWidget):
    """A pose atual em tamanho grande; no fim, um visto ou um alerta."""

    def __init__(self) -> None:
        super().__init__()
        self.step = "relax"
        self.setMinimumHeight(90)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height(), 260)
        rect = QRectF((self.width() - side) / 2, (self.height() - side) / 2, side, side)
        if self.step in POSES:
            draw_hand(painter, rect, self.step, theme.TEXT, theme.RAISED, 2.4)
            return
        done = self.step == "done"
        pen = QPen(theme.color(theme.ACCENT if done else theme.WARN), side * 0.045)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawEllipse(rect.center(), side * 0.36, side * 0.36)

        def at(x: float, y: float) -> QPointF:
            return QPointF(rect.x() + x * side, rect.y() + y * side)

        if done:
            painter.drawPolyline([at(0.34, 0.51), at(0.46, 0.63), at(0.68, 0.39)])
        else:
            painter.drawLine(at(0.5, 0.31), at(0.5, 0.55))
            painter.drawPoint(at(0.5, 0.68))


class StepTile(QWidget):
    def __init__(self, pose: str, name: str, number: int) -> None:
        super().__init__()
        self.pose, self.name, self.number = pose, name, number
        self.state = "next"  # next | current | done
        self.setMinimumSize(72, 92)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(120, 100)

    def set_state(self, state: str) -> None:
        self.state = state
        status = {"next": "a fazer", "current": "agora", "done": "feito"}[state]
        self.setAccessibleName(f"Passo {self.number}, {self.name}: {status}")
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        current, done = self.state == "current", self.state == "done"
        body = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        fill = theme.ON if current else theme.RAISED
        painter.setPen(QPen(theme.color(theme.ACCENT if current else theme.BORDER), 2))
        painter.setBrush(theme.color(fill))
        painter.drawRoundedRect(body, 9, 9)
        line = theme.TEXT if current else theme.MUTED if done else theme.FAINT
        draw_hand(painter, body.adjusted(6, 6, -6, -28), self.pose, line, fill, 1.4)
        painter.setFont(theme.font(13, QFont.Weight.DemiBold))
        painter.setPen(theme.color(line))
        flags = Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter
        label = f"✓ {self.name}" if done else self.name
        painter.drawText(body.adjusted(2, 0, -2, -7), flags, label)


class TrainingView(QFrame):
    cancel_requested = Signal()
    retry_requested = Signal()
    closed = Signal()  # o usuário terminou de ler o resultado

    def __init__(self) -> None:
        super().__init__()
        self.setProperty("role", "training")
        self.step = ""
        self._auto_close = QTimer(self)
        self._auto_close.setSingleShot(True)
        self._auto_close.setInterval(CLOSE_AFTER_MS)
        self._auto_close.timeout.connect(self.closed)

        column = QVBoxLayout(self)
        column.setContentsMargins(18, 14, 18, 16)
        column.setSpacing(10)
        head = QHBoxLayout()
        self.title = QLabel()
        self.title.setProperty("role", "section")
        head.addWidget(self.title)
        head.addStretch(1)
        self.counter = QLabel()
        self.counter.setProperty("role", "section")
        head.addWidget(self.counter)
        column.addLayout(head)

        self._row = QHBoxLayout()
        self._row.setSpacing(8)
        self.tiles: list[StepTile] = []
        self.set_course("train")
        column.addLayout(self._row)

        self.pose = PoseView()
        column.addWidget(self.pose, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setStyleSheet("font-size: 28px; font-weight: 700;")
        self.message.setMinimumHeight(76)  # duas linhas: a mão não pula quando o texto muda
        column.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setStyleSheet(
            "QProgressBar { max-height: 12px; min-height: 12px; border-radius: 6px; }"
            "QProgressBar::chunk { border-radius: 6px; }"
        )
        self.bar.setAccessibleName("Progresso do passo do treino")
        column.addWidget(self.bar)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.retry_button = QPushButton("Tentar de &novo")
        self.retry_button.setProperty("tone", "primary")
        self.retry_button.clicked.connect(self.retry_requested)
        self.cancel_button = QPushButton()
        self.cancel_button.clicked.connect(self._leave)
        buttons.addWidget(self.retry_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        column.addLayout(buttons)

    def set_course(self, course: str) -> None:
        """ "train" ensina a pinça; "comfort" escolhe os ajustes de conforto."""
        self.course = course
        title, self.steps = COURSES[course]
        self.title.setText(title)
        for tile in self.tiles:
            self._row.removeWidget(tile)
            tile.hide()
            tile.deleteLater()
        self.tiles = [StepTile(step, name, i) for i, (step, name, _) in enumerate(self.steps, 1)]
        for tile in self.tiles:
            self._row.addWidget(tile)

    @property
    def active(self) -> bool:
        return self.step in ACTIVE

    def set_training(self, step: str, progress: float, message: str) -> None:
        changed, self.step = step != self.step, step
        order = [name for name, _, _ in self.steps]
        index = order.index(step) if step in order else len(order) if step == "done" else -1
        for i, tile in enumerate(self.tiles):
            tile.set_state("done" if i < index else "current" if i == index else "next")
        self.counter.setText(f"PASSO {index + 1} DE {len(order)}" if step in ACTIVE else "")
        fallback = {
            "done": "Pronto! O airken aprendeu a sua mão.",
            "failed": "Não deu para aprender desta vez.",
            **{name: text for name, _, text in self.steps},
        }
        self.message.setText(message or fallback.get(step, ""))
        self.pose.step = step
        self.pose.setAccessibleName(self.message.text())
        self.pose.update()
        self.bar.setValue(round(min(max(progress, 0.0), 1.0) * 1000))
        self.bar.setVisible(self.active)
        self.retry_button.setVisible(step == "failed")
        self.cancel_button.setText(
            "&Cancelar (Esc)" if self.active else "C&oncluir" if step == "done" else "&Fechar"
        )
        if changed:
            self._auto_close.stop()
            if step == "done":
                self._auto_close.start()

    def reset(self) -> None:
        self._auto_close.stop()
        self.step = ""

    def _leave(self) -> None:
        if self.active:
            self.cancel_requested.emit()
        else:
            self.closed.emit()
