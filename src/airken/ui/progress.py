"""Treino e uso: os jogos e quanto se usou, só com o que está guardado neste PC."""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from airken.catalog import BY_ID
from airken.config import Config
from airken.games import HOW, NAMES
from airken.slips import OFTEN, SLIPS
from airken.usage import GESTURES, SECONDS, Usage

from . import holo, theme
from .actions import name_of
from .gestures import label
from .hands import HandClip
from .widgets import OptionSwitch

DAYS = 14
LABELS = {
    "click": "Clique", "right": "Botão direito", "scroll": "Rolagem", "flick": "Peteleco",
    "ring": "Anel", "dial": "Anel girado", "grab": "Janela agarrada", "palm": "Palma varrendo",
    "three": "Três dedos", "horns": "Indicador e mínimo", "pinky": "Só o mínimo",
    "own": "Seus gestos",
}  # fmt: skip
MOST = 6
TRIES = 3


def span(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "menos de 1 min" if seconds >= 1 else "0 min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02} min" if hours else f"{minutes} min"


def number(value: float) -> str:
    return f"{value:,.0f}".replace(",", ".")


class DayBars(QWidget):
    """Tempo de controle por dia. O valor de cada um aparece ao passar o mouse."""

    def __init__(self) -> None:
        super().__init__()
        self.days: list[tuple[date, float]] = []
        self._over = -1
        self.setMouseTracking(True)
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Tempo de controle por dia")

    def sizeHint(self) -> QSize:
        return QSize(320, 120)

    def set_days(self, days: list[tuple[date, float]]) -> None:
        if days != self.days:
            self.days = days
            said = "; ".join(f"{day:%d/%m}: {span(value)}" for day, value in days if value)
            self.setAccessibleDescription(said or "Sem uso ainda")
            self.update()

    def _slot(self) -> float:
        return self.width() / max(len(self.days), 1)

    def mouseMoveEvent(self, event) -> None:
        over = min(int(event.position().x() / self._slot()), len(self.days) - 1)
        if over != self._over:
            self._over = over
            self.update()
        if over >= 0:
            day, value = self.days[over]
            QToolTip.showText(event.globalPosition().toPoint(), f"{day:%d/%m}: {span(value)}", self)

    def leaveEvent(self, event) -> None:
        self._over = -1
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base, top = self.height() - 22, 20
        painter.setPen(holo.pen(theme.LINE, 1))
        painter.drawLine(0, base, self.width(), base)
        most = max((value for _, value in self.days), default=0)
        slot = self._slot()
        wide = min(slot - 4, 22)
        for index, (day, value) in enumerate(self.days):
            left = index * slot
            if value and most:
                high = max((base - top) * value / most, 3)
                bar = QRectF(left + (slot - wide) / 2, base - high, wide, high)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.color(theme.TEXT if index == self._over else theme.ACCENT))
                radius = min(4.0, high / 2)
                painter.drawRoundedRect(bar, radius, radius)
                painter.drawRect(bar.adjusted(0, high / 2, 0, 0))  # reta na base
                if value == most:
                    room = QRectF(left + slot / 2 - 60, bar.top() - 18, 120, 16)
                    room.moveLeft(min(max(room.left(), 0), self.width() - 120))
                    holo.write(painter, room, span(value), 11, theme.TEXT, bold=False)
            if (len(self.days) - 1 - index) % 3 == 0:
                last = index == len(self.days) - 1
                room = QRectF(left + slot / 2 - 24, base + 4, 48, 16)
                room.moveRight(min(room.right(), self.width()))
                text = "hoje" if last else f"{day:%d/%m}"
                holo.write(painter, room, text, 11, theme.MUTED, bold=False)


class GestureBars(QWidget):
    """Os gestos mais usados, com o número ao lado de cada barra."""

    ROW = 24

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, float]] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Gestos mais usados")

    def sizeHint(self) -> QSize:
        return QSize(320, self.ROW * len(self.rows))

    def set_rows(self, rows: list[tuple[str, float]]) -> None:
        if rows != self.rows:
            self.rows = rows
            self.setFixedHeight(self.ROW * len(rows))
            self.setAccessibleDescription("; ".join(f"{n}: {number(v)}" for n, v in rows))
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        most = max((value for _, value in self.rows), default=1)
        room = self.width() - 150 - 60
        for index, (name, value) in enumerate(self.rows):
            top = index * self.ROW
            holo.write(painter, QRectF(0, top, 142, self.ROW), name, 13, left=True, bold=False)
            wide = max(room * value / most, 3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT))
            bar = QRectF(150, top + 7, wide, self.ROW - 14)
            radius = min(4.0, wide / 2)
            painter.drawRoundedRect(bar, radius, radius)
            painter.drawRect(bar.adjusted(0, 0, -wide / 2, 0))
            text = QRectF(150 + wide + 8, top, 60, self.ROW)
            holo.write(painter, text, number(value), 12, theme.MUTED, left=True, bold=False)


class ProgressPage(QWidget):
    play_requested = Signal(str)
    changed = Signal()
    fix_requested = Signal(str)

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.usage = Usage()
        self._ready = False
        self._fixed: set[str] = set()  # já ajustados desde que a janela abriu
        inside = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        row = QHBoxLayout(inside)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(36)
        row.addLayout(self._build_games(), 4)
        row.addLayout(self._build_usage(), 5)
        self.reload()

    def _build_games(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(8)
        column.addWidget(label("JOGOS DE TREINO", "section"))
        text = "Um minuto cada. Enquanto você joga, o airken mede a sua mão e acerta o controle."
        column.addWidget(label(text, "muted", wrap=True))
        self.play_buttons: dict[str, QPushButton] = {}
        self._bests = {}
        for name, title in NAMES.items():
            card = QFrame()
            card.setProperty("role", "card")
            inner = QHBoxLayout(card)
            inner.setContentsMargins(8, 8, 14, 8)
            clip = HandClip(BY_ID["click" if name == "aim" else name])
            clip.setFixedSize(92, 80)
            inner.addWidget(clip)
            texts = QVBoxLayout()
            texts.setSpacing(2)
            head = label(title)
            head.setStyleSheet("font-weight: 600;")
            texts.addWidget(head)
            texts.addWidget(label(HOW[name], "muted", wrap=True))
            self._bests[name] = label("", "muted")
            texts.addWidget(self._bests[name])
            inner.addLayout(texts, 1)
            button = QPushButton("Jogar")
            button.setAccessibleName(f"Jogar {title}")
            button.clicked.connect(lambda _=False, n=name: self.play_requested.emit(n))
            self.play_buttons[name] = button
            inner.addWidget(button)
            column.addWidget(card)
        self.tuned = label("", wrap=True)
        self.tuned.hide()
        column.addWidget(self.tuned)
        self.undo_button = QPushButton("&Desfazer o ajuste")
        self.undo_button.clicked.connect(self._undo)
        self.undo_button.hide()
        column.addWidget(self.undo_button, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch(1)
        self._before: dict[str, float] = {}
        return column

    def _build_usage(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(6)
        column.addWidget(label("SEU USO", "section"))
        self.headline = label("", size=24)
        column.addWidget(self.headline)
        self.detail = label("", "muted", wrap=True)
        column.addWidget(self.detail)
        self.bars = DayBars()
        column.addWidget(self.bars)
        column.addSpacing(6)
        self.top = GestureBars()
        column.addWidget(self.top)
        column.addSpacing(8)
        self.slips_title = label("DIÁRIO DE FALHAS", "section")
        column.addWidget(self.slips_title)
        self.slip_rows: dict[str, tuple[QWidget, QLabel, QPushButton]] = {}
        for name, slip in SLIPS.items():
            line = QWidget()
            inner = QHBoxLayout(line)
            inner.setContentsMargins(0, 0, 0, 0)
            text = label("", wrap=True)
            inner.addWidget(text, 1)
            button = QPushButton(slip.fix)
            button.setVisible(bool(slip.fix))
            button.clicked.connect(lambda _=False, n=name: self._fix(n))
            inner.addWidget(button)
            column.addWidget(line)
            self.slip_rows[name] = line, text, button
        column.addSpacing(8)
        self.tries_title = label("AINDA NÃO USADOS", "section")
        column.addWidget(self.tries_title)
        self.tries = label("", wrap=True)
        column.addWidget(self.tries)
        column.addSpacing(8)
        self.keep = OptionSwitch(
            "Contar o uso",
            "Só quantidades por dia, só neste PC, por 90 dias. Nenhum programa, texto ou horário.",
        )
        self.keep.toggled.connect(self._on_keep)
        column.addWidget(self.keep)
        self.forget_button = QPushButton("&Apagar contagens e recordes")
        self.forget_button.clicked.connect(self._forget)
        column.addWidget(self.forget_button, 0, Qt.AlignmentFlag.AlignLeft)
        column.addStretch(1)
        return column

    def reload(self) -> None:
        self.keep.blockSignals(True)
        self.keep.setChecked(self.config.stage.usage)
        self.keep.blockSignals(False)
        for name, best in self._bests.items():
            score = self.usage.best(name)
            best.setText(f"Recorde: {number(score)}" if score else "Ainda sem recorde")
        days = self.usage.days(DAYS)
        total = self.usage.total(DAYS)
        seconds = total.pop(SECONDS, 0)
        self.headline.setText(span(seconds) if seconds else "Nada contado ainda")
        used = sum(bool(day.get(SECONDS)) for _, day in days)
        text = f"de controle nos últimos {DAYS} dias, em {used} dia{'s' * (used > 1)}"
        self.detail.setText(text if seconds else "Use o controle e volte aqui.")
        self.bars.set_days([(day, counts.get(SECONDS, 0)) for day, counts in days])
        self.bars.setVisible(bool(seconds))
        rows = sorted(
            ((LABELS[n], total[n]) for n in GESTURES if total.get(n)), key=lambda r: -r[1]
        )
        self.top.set_rows(rows[:MOST])
        week = self.usage.total(7)
        for name, (line, text, button) in self.slip_rows.items():
            count = round(week.get(name, 0))
            line.setVisible(count >= OFTEN)
            text.setText(f"{SLIPS[name].title.format(n=count)} nesta semana")
            button.setEnabled(name not in self._fixed)
        self.slips_title.setVisible(any(week.get(name, 0) >= OFTEN for name in SLIPS))
        never = [BY_ID[name] for name in self.usage.never()][:TRIES] if seconds else []
        self.tries.setText("\n".join(f"{g.title}: {self._what(g)}" for g in never))
        self.tries.setVisible(bool(never))
        self.tries_title.setVisible(bool(never))
        self.forget_button.setEnabled(bool(seconds or any(map(self.usage.best, NAMES))))

    def _fix(self, name: str) -> None:
        self._fixed.add(name)
        self.slip_rows[name][2].setEnabled(False)
        self.fix_requested.emit(name)

    def _what(self, gesture) -> str:
        if gesture.effect:
            return gesture.effect
        action = getattr(self.config.stage, gesture.id)
        return name_of(action) if action else "escolha a ação em Meus gestos"

    def set_ready(self, ready: bool) -> None:
        for button in self.play_buttons.values():
            button.setEnabled(ready)
            button.setToolTip("" if ready else "Conecte o celular primeiro")

    def _on_keep(self, on: bool) -> None:
        self.config.stage.usage = on
        self.changed.emit()

    def _forget(self) -> None:
        self.usage.forget()
        self.reload()

    # --- o que o jogo mudou ---

    def set_tuned(self, before: dict[str, float], why: tuple[str, ...]) -> None:
        self._before = before
        self.tuned.setText("Ajustado pelo jogo. " + ". ".join(why) + ".")
        self.tuned.show()
        self.undo_button.show()

    def _undo(self) -> None:
        for name, value in self._before.items():
            setattr(self.config.gestures, name, value)
        self._before = {}
        self.tuned.hide()
        self.undo_button.hide()
        self.changed.emit()
