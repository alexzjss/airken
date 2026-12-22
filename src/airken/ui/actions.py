"""Escolher o que um gesto faz: ações prontas, um programa, um atalho ou uma rotina."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from airken.desktop.shell import KEYS, fold
from airken.mine import Mine
from airken.stage.menus import KNOWN

from . import theme

ACTIONS = (
    ("Nada", ""),
    ("Falar", "do:listen"),
    ("Mostrar janelas", "do:windows"),
    ("Numerar botões", "do:labels"),
    ("Teclado no ar", "do:keys"),
    ("Modo apresentação", "do:present"),
    ("Mostrar o painel rápido", "do:panel"),
    ("Mostrar o que dá para fazer", "do:help"),
    ("Pegar ou soltar", "obj:take"),
    ("Desenhar na tela", "do:draw"),
    ("Central completa", "do:hub"),
    ("Janelas no espaço", "do:space"),
    ("Ver em 3D", "obj:view"),
    ("Mostrar à câmera", "obj:scan"),
    ("Abrir a bandeja", "do:tray"),
    ("Mandar para o celular", "obj:phone"),
    ("Janela anterior", "do:last-window"),
    ("Tocar ou pausar", "act:play_pause"),
    ("Sem som", "key:mute"),
    ("Capturar a tela", "key:win+shift+s"),
    ("Copiar", "key:ctrl+c"),
    ("Colar", "key:ctrl+v"),
    ("Desfazer", "key:ctrl+z"),
    ("Tela cheia", "key:f11"),
    ("Enter", "key:enter"),
    ("Esc", "key:esc"),
)
NAMES = {data: text for text, data in ACTIONS}
SAME = "Como nos outros programas"
PICK_APP, PICK_KEYS = "?app", "?keys"

_SPOKEN = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "esc": "Esc",
           "enter": "Enter", "space": "Espaço", "back": "Backspace", "delete": "Delete",
           "pageup": "Page Up", "pagedown": "Page Down", "plus": "+", "minus": "-"}  # fmt: skip
_QT = {"meta": "win", "escape": "esc", "return": "enter", "backspace": "back", "del": "delete",
       "ins": "insert", "pgup": "pageup", "pgdown": "pagedown", "+": "plus", "-": "minus",
       "print": "printscreen", "volume up": "volume_up", "volume down": "volume_down",
       "volume mute": "mute", "media play": "play_pause", "media next": "media_next",
       "media previous": "media_prev"}  # fmt: skip


def chord_of(sequence: QKeySequence) -> str:
    """``Ctrl+Shift+T`` do Qt no formato de ``airken.desktop.shell.chord``; vazio se não dá."""
    text = sequence.toString(QKeySequence.SequenceFormat.PortableText).lower()
    if not text:
        return ""
    plus = text.endswith("++") or text == "+"
    parts = text.removesuffix("+").removesuffix("+").split("+") if plus else text.split("+")
    parts = [part for part in parts if part] + (["+"] if plus else [])
    names = [_QT.get(part, part) for part in parts]
    return "+".join(names) if all(name in KEYS for name in names) else ""


def name_of(action: str, mine: Mine | None = None) -> str:
    """A ação por extenso, para listas, cartões e avisos."""
    if action in NAMES:
        return NAMES[action]
    kind, _, value = action.partition(":")
    if kind == "key":
        return " + ".join(_SPOKEN.get(part, part.upper()) for part in value.split("+"))
    if kind == "layout":
        return f"Rotina “{value}”"
    if kind == "macro":
        macro = mine.macro(action) if mine else None
        return f"Macro “{macro.name}”" if macro else "Macro apagada"
    if action in KNOWN:
        return KNOWN[action].label
    if mine is not None and action in mine.labels:
        return f"Abrir {mine.labels[action]}"
    return value.replace("/", "\\").rsplit("\\", 1)[-1].removesuffix(".exe") or "Ação"


class ActionBox(QComboBox):
    """``chosen`` traz o id da ação, ou ``None`` para seguir o que vale nos outros programas."""

    chosen = Signal(object)

    def __init__(
        self, mine: Mine | None = None, shell=None, *, inherits: bool = False, same: str = SAME,
        blank: str = "", macros: bool = True,
    ) -> None:  # fmt: skip
        super().__init__()
        self.mine, self.shell = mine, shell
        self._same, self._blank, self._macros = same, blank, macros
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._value: str | None = ""
        self._inherits = inherits
        self._fill()
        self.activated.connect(self._on_activated)

    def set_action(self, action: str | None, *, inherits: bool | None = None) -> None:
        self._value = action
        if inherits is not None:
            self._inherits = inherits
        self._fill()

    @property
    def action(self) -> str | None:
        return self._value

    def _fill(self) -> None:
        self.blockSignals(True)
        self.clear()
        if self._inherits:
            self.addItem(self._same, None)
        for text, data in ACTIONS:
            self.addItem(text if data or not self._blank else self._blank, data)
        for macro in self.mine.macros if self.mine and self._macros else ():
            self.addItem(name_of(macro.id, self.mine), macro.id)
        for name in self.shell.layouts() if self.shell else ():
            self.addItem(name_of(f"layout:{name}"), f"layout:{name}")
        if self._value and self.findData(self._value) < 0:
            self.addItem(name_of(self._value, self.mine), self._value)
        self.insertSeparator(self.count())
        self.addItem("Abrir um programa…", PICK_APP)
        self.addItem("Atalho de teclado…", PICK_KEYS)
        self.setCurrentIndex(0 if self._value is None else max(self.findData(self._value), 0))
        self.blockSignals(False)

    def showPopup(self) -> None:
        self._fill()  # uma rotina pode ter sido guardada depois
        super().showPopup()

    def wheelEvent(self, event) -> None:
        event.ignore()  # rolar a página não pode trocar uma ação sem querer

    def _on_activated(self, index: int) -> None:
        value = self.itemData(index)
        if value == PICK_APP:
            value = self._pick_app()
        elif value == PICK_KEYS:
            value = self._pick_keys()
        else:
            self._set(value)
            return
        if value:
            self._set(value)
        else:
            self._fill()

    def _set(self, value: str | None) -> None:
        self._value = value
        self._fill()
        self.chosen.emit(value)

    def _pick_app(self) -> str:
        apps = self.shell.programs() if self.shell else ()
        dialog = ListDialog("Abrir um programa", [(a.name, a.launch) for a in apps], self.window())
        if dialog.exec() and dialog.picked:
            name, launch = dialog.picked
            if self.mine is not None:
                self.mine.name_action(f"app:{launch}", name)
            return f"app:{launch}"
        return ""

    def _pick_keys(self) -> str:
        dialog = KeysDialog(self.window())
        return f"key:{dialog.chord}" if dialog.exec() and dialog.chord else ""


class ListDialog(QDialog):
    """Uma lista com busca. ``picked`` é o par (nome, valor) escolhido."""

    def __init__(self, title: str, items: Sequence[tuple[str, str]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setFont(theme.font(13))
        self.setStyleSheet(theme.style() + f"QDialog {{ background: {theme.BG}; }}")
        self.resize(380, 460)
        self.picked: tuple[str, str] | None = None
        column = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Buscar")
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self.accept)
        column.addWidget(self.search)
        self.list = QListWidget()
        self.list.setStyleSheet(
            f"QListWidget {{ background: {theme.SURFACE}; border: 1px solid {theme.BORDER};"
            " border-radius: 8px; padding: 4px; outline: none; }"
            "QListWidget::item { padding: 7px 8px; border-radius: 5px; }"
            f"QListWidget::item:selected {{ background: {theme.BORDER}; color: {theme.TEXT}; }}"
        )
        for name, value in items:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, value)
            self.list.addItem(item)
        self.list.setCurrentRow(0)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        column.addWidget(self.list, 1)
        if not items:
            column.addWidget(QLabel("Nenhum programa ainda. Tente de novo em instantes."))
        column.addWidget(_buttons(self))
        self.search.setFocus()

    def _filter(self, text: str) -> None:
        wanted, first = fold(text), None
        for row in range(self.list.count()):
            item = self.list.item(row)
            shown = wanted in fold(item.text())
            item.setHidden(not shown)
            first = item if shown and first is None else first
        if first is not None:
            self.list.setCurrentItem(first)

    def accept(self) -> None:
        item = self.list.currentItem()
        if item is not None and not item.isHidden():
            self.picked = item.text(), item.data(Qt.ItemDataRole.UserRole)
            super().accept()


class KeysDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Atalho de teclado")
        self.setFont(theme.font(13))
        self.setStyleSheet(theme.style() + f"QDialog {{ background: {theme.BG}; }}")
        self.chord = ""
        column = QVBoxLayout(self)
        column.setSpacing(10)
        column.addWidget(QLabel("Aperte as teclas do atalho"))
        self.edit = QKeySequenceEdit()
        self.edit.setMaximumSequenceLength(1)
        self.edit.keySequenceChanged.connect(self._on_keys)
        column.addWidget(self.edit)
        self.note = QLabel("")
        self.note.setProperty("role", "hint")
        column.addWidget(self.note)
        self.buttons = _buttons(self)
        self._ok.setEnabled(False)
        column.addWidget(self.buttons)
        self.edit.setFocus()

    @property
    def _ok(self):
        return self.buttons.button(QDialogButtonBox.StandardButton.Ok)

    def _on_keys(self, sequence: QKeySequence) -> None:
        self.chord = chord_of(sequence)
        self._ok.setEnabled(bool(self.chord))
        self.note.setText("" if self.chord or sequence.isEmpty() else "Essa tecla não dá para usar")


def _buttons(dialog: QDialog) -> QDialogButtonBox:
    kinds = QDialogButtonBox.StandardButton
    box = QDialogButtonBox(kinds.Ok | kinds.Cancel)
    box.button(kinds.Ok).setText("Usar")
    box.button(kinds.Cancel).setText("Cancelar")
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box
