"""Macros: montar uma sequência em lista ou gravando o que se faz."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from airken.macro import seconds
from airken.mine import MOST_MACROS, MOST_STEPS, Macro, Mine

from . import theme
from .actions import ActionBox, name_of
from .gestures import label

LIST_STYLE = (
    "QListWidget {{ background: {0}; border: 1px solid {1}; border-radius: 8px; padding: 4px;"
    " outline: none; }}"
    "QListWidget::item {{ padding: 8px; border-radius: 5px; }}"
    "QListWidget::item:selected {{ background: {1}; color: {2}; }}"
)
WARNING = "Não ponha senhas: o texto fica escrito, sem proteção, no seu computador."


def step_name(step: str, mine: Mine) -> str:
    kind, _, value = step.partition(":")
    if kind == "wait":
        return f"Esperar {seconds(value):g} s".replace(".", ",")
    if kind == "text":
        shown = value.replace("\n", " ⏎ ")
        return f"Digitar “{shown[:60]}{'…' if len(shown) > 60 else ''}”"
    if kind == "key":
        return f"Apertar {name_of(step, mine)}"
    if kind == "app":
        return name_of(step, mine) if step in mine.labels else f"Abrir {name_of(step, mine)}"
    return name_of(step, mine)


class MacrosPage(QWidget):
    run_requested = Signal(str)
    record_toggled = Signal(bool)
    removed = Signal(str)

    def __init__(self, mine: Mine, shell=None) -> None:
        super().__init__()
        self.mine, self.shell = mine, shell
        self.current = ""
        self._recording = False
        row = QHBoxLayout(self)
        row.setContentsMargins(18, 16, 18, 16)
        row.setSpacing(18)
        side = QVBoxLayout()
        self.list = QListWidget()
        self.list.setAccessibleName("Suas macros")
        self.list.currentRowChanged.connect(self._on_pick)
        side.addWidget(self.list, 1)
        self.new_button = QPushButton("&Nova macro")
        self.new_button.clicked.connect(self._on_new)
        side.addWidget(self.new_button)
        holder = QWidget()
        holder.setLayout(side)
        holder.setFixedWidth(220)
        row.addWidget(holder)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_empty())
        self.pages.addWidget(self._build_editor())
        row.addWidget(self.pages, 1)
        self.restyle()
        self.reload()

    @staticmethod
    def _build_empty() -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.addStretch(1)
        title = label("Uma ação que faz várias coisas", "title")
        text = label(
            "Abrir um programa, esperar, digitar, apertar atalhos: na ordem que você quiser."
            "<br>Depois, dê a macro a um gesto em Meus gestos, ponha no anel ou diga"
            " “roda” e o nome dela.",
            "muted",
            wrap=True,
        )
        for each in (title, text):
            each.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(each)
        column.addStretch(1)
        return page

    def _build_editor(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        top = QHBoxLayout()
        self.name = QLineEdit()
        self.name.setMaxLength(40)
        self.name.setAccessibleName("Nome da macro")
        self.name.editingFinished.connect(self._on_name)
        top.addWidget(self.name, 1)
        self.record_button = QPushButton("&Gravar")
        self.record_button.clicked.connect(self._on_record)
        self.test_button = QPushButton("&Testar")
        self.test_button.clicked.connect(lambda: self.run_requested.emit(self.current))
        self.remove_button = QPushButton("Apagar")
        self.remove_button.clicked.connect(self._on_remove)
        for button in (self.record_button, self.test_button, self.remove_button):
            top.addWidget(button)
        column.addLayout(top)
        self.steps = QListWidget()
        self.steps.setAccessibleName("Passos, em ordem. Arraste para mudar a ordem.")
        self.steps.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.steps.model().rowsMoved.connect(lambda *_: self._keep())
        self.steps.itemDoubleClicked.connect(self._on_edit)
        self.steps.currentRowChanged.connect(lambda _: self._update_buttons())
        column.addWidget(self.steps, 1)
        self.note = label("", "muted", wrap=True)
        column.addWidget(self.note)
        add = QHBoxLayout()
        self.add_action = ActionBox(self.mine, self.shell, blank="Pôr uma ação…", macros=False)
        self.add_action.setAccessibleName("Pôr uma ação")
        self.add_action.chosen.connect(self._on_add_action)
        add.addWidget(self.add_action, 1)
        self.add_text = QPushButton("Digitar um texto…")
        self.add_text.clicked.connect(self._on_add_text)
        self.add_wait = QPushButton("Esperar…")
        self.add_wait.clicked.connect(self._on_add_wait)
        self.drop_step = QPushButton("Tirar")
        self.drop_step.clicked.connect(self._on_drop_step)
        for button in (self.add_text, self.add_wait, self.drop_step):
            add.addWidget(button)
        column.addLayout(add)
        return page

    # --- mostrar ---

    def restyle(self) -> None:
        for each in (self.list, self.steps):
            each.setStyleSheet(LIST_STYLE.format(theme.SURFACE, theme.BORDER, theme.TEXT))

    def reload(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for macro in self.mine.macros:
            item = QListWidgetItem(macro.name)
            item.setData(Qt.ItemDataRole.UserRole, macro.id)
            self.list.addItem(item)
        ids = [macro.id for macro in self.mine.macros]
        if self.current not in ids:
            self.current = ids[0] if ids else ""
        self.list.setCurrentRow(ids.index(self.current) if self.current else -1)
        self.list.blockSignals(False)
        self.new_button.setEnabled(len(ids) < MOST_MACROS)
        self._show()

    def _show(self) -> None:
        macro = self.mine.macro(self.current)
        self.pages.setCurrentIndex(1 if macro else 0)
        if macro is None:
            return
        if not self.name.hasFocus() or self.name.text() == "":
            self.name.setText(macro.name)
        row = self.steps.currentRow()
        self.steps.clear()
        for step in macro.steps:
            item = QListWidgetItem(step_name(step, self.mine))
            item.setData(Qt.ItemDataRole.UserRole, step)
            self.steps.addItem(item)
        self.steps.setCurrentRow(min(max(row, 0), len(macro.steps) - 1))
        self._update_buttons()

    def _update_buttons(self) -> None:
        count, free = self.steps.count(), not self._recording
        for button in (self.add_action, self.add_text, self.add_wait):
            button.setEnabled(free and count < MOST_STEPS)
        self.drop_step.setEnabled(free and self.steps.currentRow() >= 0)
        self.test_button.setEnabled(free and count > 0)
        self.remove_button.setEnabled(free)
        self.list.setEnabled(free)
        self.new_button.setEnabled(free and len(self.mine.macros) < MOST_MACROS)
        self.record_button.setText("Parar de gravar" if self._recording else "&Gravar")
        self.note.setText(
            "Gravando: abra programas, digite e use atalhos. Cliques não entram, porque os"
            " lugares mudam. Volte aqui e pare quando terminar."
            if self._recording
            else WARNING
            if any(self._step(n).startswith("text:") for n in range(count))
            else "Arraste para mudar a ordem. Dois cliques mudam um texto ou uma espera."
        )

    def _step(self, row: int) -> str:
        return self.steps.item(row).data(Qt.ItemDataRole.UserRole)

    # --- mudar ---

    def _keep(self) -> None:
        steps = tuple(self._step(n) for n in range(self.steps.count()))
        self.mine.change_macro(self.current, steps=steps)

    def _add(self, step: str) -> None:
        macro = self.mine.macro(self.current)
        if macro is None:
            return
        at = self.steps.currentRow() + 1 if self.steps.count() else 0
        self.mine.change_macro(self.current, steps=(*macro.steps[:at], step, *macro.steps[at:]))
        self._show()
        self.steps.setCurrentRow(at)

    def _on_pick(self, row: int) -> None:
        self.current = self.list.item(row).data(Qt.ItemDataRole.UserRole) if row >= 0 else ""
        self.name.setText("")
        self._show()

    def _on_new(self) -> None:
        made: Macro | None = self.mine.add_macro(f"Macro {len(self.mine.macros) + 1}")
        if made:
            self.current = made.id
            self.name.setText("")
            self.reload()
            self.name.setFocus()
            self.name.selectAll()

    def _on_name(self) -> None:
        macro = self.mine.macro(self.current)
        if macro and self.name.text().strip() not in ("", macro.name):
            self.mine.change_macro(self.current, name=self.name.text())
            if row := self.list.currentItem():
                row.setText(self.mine.macro(self.current).name)

    def _on_remove(self) -> None:
        gone, self.current = self.current, ""
        self.mine.remove_macro(gone)
        self.removed.emit(gone)
        self.name.setText("")
        self.reload()

    def _on_add_action(self, action: str | None) -> None:
        self.add_action.set_action("")
        if action:
            self._add(action)

    def _on_add_text(self, _=False, old: str = "") -> str:
        text, done = QInputDialog.getMultiLineText(
            self.window(), "Digitar um texto", f"O que digitar?\n{WARNING}", old
        )
        if done and text and not old:
            self._add(f"text:{text}")
        return text if done else ""

    def _on_add_wait(self, _=False, old: float = 0.0) -> float:
        value, done = QInputDialog.getDouble(
            self.window(), "Esperar", "Quantos segundos?", old or 1.0, 0.1, 60.0, 1
        )
        if done and not old:
            self._add(f"wait:{value:g}")
        return value if done else 0.0

    def _on_edit(self, item: QListWidgetItem) -> None:
        kind, _, value = item.data(Qt.ItemDataRole.UserRole).partition(":")
        fresh = ""
        if kind == "text" and (text := self._on_add_text(old=value)):
            fresh = f"text:{text}"
        elif kind == "wait" and (wait := self._on_add_wait(old=seconds(value))):
            fresh = f"wait:{wait:g}"
        if fresh:
            item.setData(Qt.ItemDataRole.UserRole, fresh)
            item.setText(step_name(fresh, self.mine))
            self._keep()

    def _on_drop_step(self) -> None:
        self.steps.takeItem(self.steps.currentRow())
        self._keep()
        self._update_buttons()

    # --- gravar ---

    @property
    def recording(self) -> bool:
        return self._recording

    def _on_record(self) -> None:
        self.record_toggled.emit(not self._recording)

    def set_recording(self, on: bool) -> None:
        self._recording = on
        self._update_buttons()

    def add_steps(self, steps: tuple[str, ...]) -> None:
        """O que foi gravado entra no fim do que já havia."""
        macro = self.mine.macro(self.current)
        if macro is not None and steps:
            self.mine.change_macro(self.current, steps=(*macro.steps, *steps))
            self._show()
            self.steps.setCurrentRow(self.steps.count() - 1)
