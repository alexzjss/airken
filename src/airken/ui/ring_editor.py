"""Anel editável: arraste uma ação para um dos oito lugares."""

from __future__ import annotations

import math

from PySide6.QtCore import QMimeData, QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QDrag, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from airken.mine import Mine
from airken.stage import menus
from airken.types import Context, Option, StageView

from . import holo, theme
from .actions import ACTIONS, ActionBox
from .gestures import label
from .ring import BUBBLE, RING_RADIUS, Ring

MIME = "application/x-airken-action"
AUTOMATIC = "Automático"
TITLES = {"main": "Anel", "actions": "Ações"}
WHERE = ("em cima", "em cima à direita", "à direita", "embaixo à direita", "embaixo",
         "embaixo à esquerda", "à esquerda", "em cima à esquerda")  # fmt: skip
HELP = {
    "main": "Sem escolha sua, cinco lugares seguem os programas que você mais usa.",
    "actions": "Sem escolha sua, dois lugares mudam conforme o programa aberto.",
}


def pack(action: str, slot: int = -1) -> QMimeData:
    """O que se arrasta: a ação e, se saiu do anel, de que lugar."""
    data = QMimeData()
    data.setData(MIME, f"{slot}|{action}".encode())
    return data


def unpack(data: QMimeData) -> tuple[str, int]:
    slot, _, action = bytes(data.data(MIME)).decode().partition("|")
    return action, int(slot)


class Canvas(QWidget):
    picked = Signal(int)
    dropped = Signal(int, str, int)  # lugar, ação, de que lugar veio (-1 = da lista)
    emptied = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(340, 340)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Lugares do anel. Setas escolhem o lugar, Delete esvazia.")
        self.options: tuple[Option, ...] = (menus.EMPTY,) * 8
        self.title = ""
        self.slot = 0
        self.fixed: frozenset[int] = frozenset()  # os que a pessoa escolheu
        self._over = -1
        self._pressed: QPoint | None = None
        self._ring = Ring()

    def sizeHint(self) -> QSize:
        return QSize(440, 440)

    @property
    def _screen(self) -> float:
        """A altura de tela em que este anel preencheria o espaço."""
        return min(self.width(), self.height()) / (2 * (RING_RADIUS + BUBBLE) + 0.075)

    def spot(self, slot: int) -> QPointF:
        angle = math.tau * slot / 8
        center = QPointF(self.width() / 2, self.height() / 2)
        return center + QPointF(math.sin(angle), -math.cos(angle)) * RING_RADIUS * self._screen

    def slot_at(self, at: QPointF) -> int:
        away = at - QPointF(self.width() / 2, self.height() / 2)
        if math.hypot(away.x(), away.y()) < (RING_RADIUS - BUBBLE) * self._screen * 0.8:
            return -1
        return round(math.atan2(away.x(), -away.y()) % math.tau / (math.tau / 8)) % 8

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shown = self._over if self._over >= 0 else self.slot
        view = StageView("ring", self.title, (0.5, 0.5), self.options, shown, sticky=True)
        center = QPointF(self.width() / 2, self.height() / 2)
        self._ring.paint(painter, view, center, self._screen)
        size = BUBBLE * self._screen
        for slot, option in enumerate(self.options):
            if not option.id:
                at = self.spot(slot)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                pen = holo.pen(theme.FAINT, 1.2)
                pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawEllipse(at, size * 0.6, size * 0.6)
                if slot in self.fixed:
                    continue
                holo.write(painter, QRectF(at.x() - size, at.y() - 9, 2 * size, 18),
                           "auto", 11, theme.FAINT)  # fmt: skip

    def mousePressEvent(self, event) -> None:
        slot = self.slot_at(event.position())
        if event.button() == Qt.MouseButton.LeftButton and slot >= 0:
            self._pressed = event.position().toPoint()
            self.choose(slot)

    def mouseMoveEvent(self, event) -> None:
        if self._pressed is None:
            return
        moved = (event.position().toPoint() - self._pressed).manhattanLength()
        option = self.options[self.slot]
        if moved < QApplication.startDragDistance() or not option.id:
            return
        self._pressed = None
        drag = QDrag(self)
        drag.setMimeData(pack(option.id, self.slot))
        side = round(BUBBLE * self._screen * 2)
        picture = QPixmap(side, side)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._ring.icon(painter, option, QRectF(side * 0.2, side * 0.2, side * 0.6, side * 0.6),
                        True)  # fmt: skip
        painter.end()
        drag.setPixmap(picture)
        drag.setHotSpot(QPoint(side // 2, side // 2))
        drag.exec(Qt.DropAction.MoveAction)

    def mouseReleaseEvent(self, event) -> None:
        self._pressed = None

    def keyPressEvent(self, event) -> None:
        step = {Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1, Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1}
        if event.key() in step:
            self.choose((self.slot + step[event.key()]) % 8)
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.emptied.emit(self.slot)
        else:
            super().keyPressEvent(event)

    def choose(self, slot: int) -> None:
        self.slot = slot
        self.update()
        self.picked.emit(slot)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        over = self.slot_at(event.position())
        if over != self._over:
            self._over = over
            self.update()
        event.setAccepted(over >= 0)

    def dragLeaveEvent(self, event) -> None:
        self._over = -1
        self.update()

    def dropEvent(self, event) -> None:
        slot, self._over = self.slot_at(event.position()), -1
        if slot >= 0:
            event.acceptProposedAction()
            self.dropped.emit(slot, *unpack(event.mimeData()))
        self.update()


class Choices(QListWidget):
    """As ações que se podem arrastar. Soltar aqui o que veio do anel esvazia aquele lugar."""

    taken = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setAccessibleName("Ações disponíveis")
        self.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { padding: 6px 8px; border-radius: 5px; }"
        )

    def fill(self, items: list[tuple[str, str]]) -> None:
        self.clear()
        for text, action in items:
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, action)
            self.addItem(item)

    def mimeTypes(self) -> list[str]:
        return [MIME]

    def mimeData(self, items) -> QMimeData:
        return pack(items[0].data(Qt.ItemDataRole.UserRole))

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME) and unpack(event.mimeData())[1] >= 0:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:
        event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        event.acceptProposedAction()
        self.taken.emit(unpack(event.mimeData())[1])


class RingPage(QWidget):
    def __init__(self, mine: Mine, shell=None) -> None:
        super().__init__()
        self.mine, self.shell = mine, shell
        self.menu = "main"
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(18)
        left = QVBoxLayout()
        top = QHBoxLayout()
        self.tabs = QButtonGroup(self)
        self.menu_buttons = {}
        for menu, title in TITLES.items():
            button = QPushButton(title)
            button.setCheckable(True)
            button.clicked.connect(lambda _, m=menu: self.show_menu(m))
            self.tabs.addButton(button)
            self.menu_buttons[menu] = button
            top.addWidget(button)
        top.addStretch(1)
        self.reset = QPushButton("Voltar ao original")
        self.reset.clicked.connect(self._on_reset)
        top.addWidget(self.reset)
        left.addLayout(top)
        self.canvas = Canvas()
        left.addWidget(self.canvas, 1)
        self.note = label("", "muted", wrap=True)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        left.addWidget(self.note)
        row.addLayout(left, 1)
        side = QVBoxLayout()
        side.setSpacing(8)
        self.where = label("", "section")
        self.where.setProperty("tone", "ok")
        side.addWidget(self.where)
        self.box = ActionBox(mine, shell, inherits=True, same=AUTOMATIC)
        self.box.setAccessibleName("Ação deste lugar")
        self.box.chosen.connect(self._on_box)
        side.addWidget(self.box)
        side.addSpacing(10)
        side.addWidget(label("Ou arraste para um lugar:", "muted"))
        self.choices = Choices()
        self.choices.taken.connect(lambda slot: self.put(slot, ""))
        side.addWidget(self.choices, 1)
        holder = QWidget()
        holder.setLayout(side)
        holder.setFixedWidth(260)
        row.addWidget(holder)
        self.canvas.picked.connect(self._show_slot)
        self.canvas.dropped.connect(self.drop)
        self.canvas.emptied.connect(lambda slot: self.put(slot, ""))
        self.show_menu("main")

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.reload()  # os programas mais usados e as macros mudam enquanto isso

    def show_menu(self, menu: str) -> None:
        self.menu = menu
        self.menu_buttons[menu].setChecked(True)
        self.canvas.slot = 0
        self.reload()

    def usual(self) -> tuple[Option, ...]:
        if self.menu == "actions":
            return menus.action_menu(Context())
        return menus.main_menu(self.shell.apps() if self.shell else (), True)

    def reload(self) -> None:
        own = self.mine.rings.get(self.menu, {})
        names = self.mine.names()
        self.canvas.options = tuple(
            menus.option_of(own[slot], names) if slot in own else option
            for slot, option in enumerate(self.usual())
        )
        self.canvas.fixed = frozenset(own)
        self.canvas.title = TITLES[self.menu]
        self.canvas.update()
        self.reset.setEnabled(bool(own))
        self.note.setText(HELP[self.menu])
        extra = [("Janelas", "do:windows"), ("Ações", "do:actions"), ("Central", "do:quick"),
                 ("Arranjos", "do:layouts"), ("Objetos", "do:objects")]  # fmt: skip
        taken = {action for _, action in extra}
        items = extra + [(text, action) for text, action in ACTIONS if action not in taken][1:]
        items += [(f"Macro “{macro.name}”", macro.id) for macro in self.mine.macros]
        self.choices.fill(items)
        self._show_slot(self.canvas.slot)

    def _show_slot(self, slot: int) -> None:
        self.where.setText(WHERE[slot].upper())
        own = self.mine.rings.get(self.menu, {})
        self.box.set_action(own.get(slot))

    def _on_box(self, action: str | None) -> None:
        self.put(self.canvas.slot, action)

    def put(self, slot: int, action: str | None) -> None:
        self.mine.set_slot(self.menu, slot, action)
        self.canvas.slot = slot
        self.reload()

    def drop(self, slot: int, action: str, source: int) -> None:
        """Do anel para o anel troca os dois de lugar."""
        if source == slot:
            return
        if source >= 0:
            other = self.canvas.options[slot]
            for option in (self.canvas.options[source], other):
                if option.id.startswith("app:") and option.id not in self.mine.labels:
                    self.mine.name_action(option.id, option.label)
            self.mine.set_slot(self.menu, source, other.id)
        self.put(slot, action)

    def _on_reset(self) -> None:
        self.mine.reset_ring(self.menu)
        self.reload()
