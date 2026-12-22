"""Tela única de gestos: cada um num cartão, com animação, chave e ação à escolha."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from airken import catalog, profiles
from airken.catalog import Gesture
from airken.config import Config
from airken.mine import Mine, OwnGesture
from airken.types import HandFrame

from . import holo, icons, theme
from .actions import ActionBox, ListDialog, name_of
from .hands import HandClip
from .teach import TeachView

CARD_WIDTH = 250
GAP = 12
ANOTHER = "?"


def label(text: str = "", role: str = "", *, wrap: bool = False, size: int = 0) -> QLabel:
    result = QLabel(text)
    if role:
        result.setProperty("role", role)
    result.setWordWrap(wrap)
    if size:
        result.setStyleSheet(f"font-size: {size}px;")
    return result


class MiniSwitch(QAbstractButton):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setFixedSize(42, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(name)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        track = QRectF(3, 3, 36, 20)
        painter.setPen(holo.pen(theme.TEXT, 1.6) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.ACCENT if on else theme.BORDER))
        painter.drawRoundedRect(track, 10, 10)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.TEXT if on else theme.MUTED))
        x = track.right() - 17 if on else track.left() + 3
        painter.drawEllipse(QRectF(x, track.top() + 3, 14, 14))


class GestureCard(QFrame):
    changed = Signal()
    picked = Signal(str, object)  # gesto, e a ação ou None
    removed = Signal(str)

    def __init__(self, gesture: Gesture, config: Config, mine: Mine, shell=None) -> None:
        super().__init__()
        self.gesture, self.config = gesture, config
        self.setProperty("role", "card")
        self.setFixedWidth(CARD_WIDTH)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 10, 12, 12)
        column.setSpacing(4)
        self.clip = HandClip(gesture)
        self.clip.setFixedHeight(118)
        column.addWidget(self.clip)

        head = QHBoxLayout()
        self.title = label(gesture.title, wrap=True)
        self.title.setStyleSheet("font-weight: 600;")
        head.addWidget(self.title, 1)
        self.switch: MiniSwitch | None = None
        if gesture.points:
            remove = QPushButton("Apagar")
            remove.setStyleSheet("padding: 3px 8px; font-size: 11px;")
            remove.clicked.connect(lambda: self.removed.emit(gesture.id))
            head.addWidget(remove, 0, Qt.AlignmentFlag.AlignTop)
        elif gesture.switch or gesture.actions:
            self.switch = MiniSwitch(gesture.title)
            self.switch.clicked.connect(self._on_switch)
            head.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignTop)
        else:
            always = label("sempre", "muted", size=11)
            head.addWidget(always, 0, Qt.AlignmentFlag.AlignTop)
        column.addLayout(head)
        if gesture.effect:
            column.addWidget(label(gesture.effect, "muted", wrap=True, size=12))
        for how, what in gesture.more:
            text = f"<b>{how}:</b> {what[0].lower()}{what[1:]}"
            column.addWidget(label(text, "muted", wrap=True, size=11))

        self.combos: dict[str, ActionBox] = {}
        for name, title in gesture.actions:
            row = QHBoxLayout()
            if len(gesture.actions) > 1:
                caption = label(title, "muted", size=12)
                caption.setFixedWidth(62)
                row.addWidget(caption)
            box = ActionBox(mine, shell)
            box.setAccessibleName(f"{gesture.title}: {title}")
            box.chosen.connect(lambda action, n=name: self.picked.emit(n, action))
            row.addWidget(box, 1)
            column.addLayout(row)
            self.combos[name] = box
        self.note = label("", "hint", wrap=True)
        self.note.hide()
        column.addWidget(self.note)
        column.addStretch(1)

    def reload(self, actions: dict[str, str | None], app: bool, warning: str) -> None:
        """``actions``: o que cada escolha vale agora. ``app``: só num programa."""
        if self.gesture.switch:
            on = catalog.enabled(self.gesture, self.config)
        else:
            on = not actions or any(value != "" for value in actions.values())
        if self.switch is not None:
            self.switch.setChecked(on)
            self.switch.setVisible(not app)
        self.clip.dim = not on
        self.clip.update()
        self.title.setStyleSheet(f"font-weight: 600; color: {theme.TEXT if on else theme.MUTED};")
        for name, box in self.combos.items():
            box.set_action(actions[name], inherits=app)
        self.note.setText(warning)
        self.note.setVisible(bool(warning))

    def _on_switch(self, on: bool) -> None:
        catalog.set_enabled(self.gesture, self.config, on)
        self.changed.emit()

    def enterEvent(self, event) -> None:
        self.clip.play(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.clip.play(False)
        super().leaveEvent(event)


class ProfileButton(QAbstractButton):
    """Um perfil pronto: ícone, nome, uma linha e, no modo grande, o que ele traz."""

    def __init__(self, profile: profiles.Profile, *, large: bool = False) -> None:
        super().__init__()
        self.profile, self.large = profile, large
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(profile.name)
        self.setAccessibleDescription(". ".join((profile.line, *profile.points)))
        self.setToolTip(profile.line)
        if large:
            self.setMinimumSize(200, 210)
            self.setMaximumHeight(260)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedSize(118, 38)

    def sizeHint(self) -> QSize:
        return QSize(230, 230) if self.large else QSize(118, 38)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        on, profile = self.isChecked(), self.profile
        near = on or self.underMouse() or self.hasFocus()
        body = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        painter.setPen(holo.pen(theme.ACCENT if near else theme.BORDER, 2 if on else 1.2))
        painter.setBrush(theme.color(theme.ON if on else theme.RAISED))
        painter.drawRoundedRect(body, 10, 10)
        tone = theme.ACCENT if on else theme.TEXT
        if not self.large:
            icons.paint(painter, profile.glyph, QRectF(12, 10, 18, 18), tone)
            holo.write(painter, QRectF(38, 0, self.width() - 44, self.height()), profile.name, 13,
                       tone, left=True)  # fmt: skip
            return
        icons.paint(painter, profile.glyph, QRectF(20, 20, 34, 34), tone)
        holo.write(painter, QRectF(68, 20, self.width() - 80, 34), profile.name, 21, tone,
                   left=True)  # fmt: skip
        flags = int(Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap)
        painter.setFont(theme.font(14, QFont.Weight.DemiBold))
        painter.setPen(theme.color(theme.TEXT))
        line = QRectF(20, 66, self.width() - 40, 42)
        used = painter.drawText(line, flags, profile.line)
        y = used.bottom() + 12
        painter.setFont(theme.font(13))
        for point in profile.points:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawEllipse(QRectF(21, y + 6, 5, 5))
            painter.setPen(theme.color(theme.MUTED))
            area = QRectF(34, y, self.width() - 50, 60)
            y = painter.drawText(area, flags, point).bottom() + 6


class GesturesPage(QWidget):
    """Perfis no alto; embaixo, todos os cartões em colunas que cabem na largura."""

    changed = Signal()
    closed = Signal()
    practice_requested = Signal()
    teach_requested = Signal()

    def __init__(self, config: Config, mine: Mine | None = None, shell=None) -> None:
        super().__init__()
        self.config, self.mine, self.shell = config, mine or Mine(), shell
        self.app = ""  # programa cujas exceções estão à mostra; vazio = todos
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        self.back_button = QPushButton("‹  Voltar")
        self.back_button.clicked.connect(self.go_back)
        head.addWidget(self.back_button)
        head.addWidget(label("Meus gestos", "title"))
        head.addStretch(1)
        self.teach_button = QPushButton("&Ensinar um gesto")
        self.teach_button.clicked.connect(self.teach_requested)
        head.addWidget(self.teach_button)
        self.practice_button = QPushButton("&Praticar")
        self.practice_button.clicked.connect(self.practice_requested)
        head.addWidget(self.practice_button)
        column.addLayout(head)
        self.pages = QStackedWidget()
        column.addWidget(self.pages, 1)
        self.teach = TeachView(self.mine, shell)
        self.teach.finished.connect(self._on_taught)
        self.pages.addWidget(self._build_cards())
        self.pages.addWidget(self.teach)
        self._columns = 0
        self._own_shown: tuple | None = None
        self.reload()

    def _build_cards(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.profile_buttons = {p.id: ProfileButton(p) for p in profiles.PROFILES}
        for name, button in self.profile_buttons.items():
            button.clicked.connect(lambda _, n=name: self._on_profile(n))
            row.addWidget(button)
        self.profile_note = label("", "muted")
        row.addWidget(self.profile_note, 1)
        self.forget_app = QPushButton("Esquecer este programa")
        self.forget_app.clicked.connect(self._on_forget_app)
        row.addWidget(self.forget_app)
        self.app_box = QComboBox()
        self.app_box.setFixedWidth(230)
        self.app_box.setAccessibleName("Programa em que os gestos valem")
        self.app_box.activated.connect(self._on_app)
        row.addWidget(self.app_box)
        column.addLayout(row)

        self.content = QWidget()
        self.sections = QVBoxLayout(self.content)
        self.sections.setContentsMargins(0, 0, 4, 0)
        self.sections.setSpacing(8)
        self.cards: dict[str, GestureCard] = {}
        self.own_cards: dict[str, GestureCard] = {}
        self._groups: list[tuple[QLabel, QGridLayout, list[GestureCard]]] = []
        for group in ("Seus", *catalog.GROUPS):
            header = label(group.upper(), "section")
            header.setProperty("tone", "ok")
            header.setStyleSheet("padding-top: 6px;")
            self.sections.addWidget(header)
            grid = QGridLayout()
            grid.setSpacing(GAP)
            cards = []
            for gesture in catalog.GESTURES:
                if gesture.group == group:
                    card = self._card(gesture)
                    self.cards[gesture.id] = card
                    cards.append(card)
            self._groups.append((header, grid, cards))
            self.sections.addLayout(grid)
        self.sections.addStretch(1)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(self.content)
        column.addWidget(self.area, 1)
        return page

    def _card(self, gesture: Gesture) -> GestureCard:
        card = GestureCard(gesture, self.config, self.mine, self.shell)
        card.changed.connect(self._on_card)
        card.picked.connect(self._on_action)
        card.removed.connect(self._on_remove)
        return card

    def _arrange(self, force: bool = False) -> None:
        columns = max((self.width() - 12 + GAP) // (CARD_WIDTH + GAP), 1)
        if columns == self._columns and not force:
            return
        self._columns = columns
        for header, grid, cards in self._groups:
            while grid.count():
                grid.takeAt(0)
            for column in range(grid.columnCount() + 1):
                grid.setColumnStretch(column, 0)
            # Num programa só cabem escolhas de ação: ligar e desligar vale para todos
            shown = [card for card in cards if card.combos or not self.app]
            for card in cards:
                card.setVisible(card in shown)
            header.setVisible(bool(shown))
            for index, card in enumerate(shown):
                grid.addWidget(card, index // columns, index % columns)
            grid.setColumnStretch(columns, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def _fill_own(self) -> None:
        """Refaz os cartões da pessoa quando ela ensina, apaga ou troca o nome de um gesto."""
        shown = tuple((g.id, g.name, g.points) for g in self.mine.gestures)
        if shown == self._own_shown:
            return
        self._own_shown = shown
        _, _, cards = self._groups[0]
        for card in cards:
            card.hide()
            card.deleteLater()
        cards.clear()
        self.own_cards = {g.id: self._card(_as_card(g)) for g in self.mine.gestures}
        cards += self.own_cards.values()
        self._arrange(force=True)

    def _actions(self, card: GestureCard) -> dict[str, str | None]:
        if self.app:
            rules = self.mine.rules(self.app)
            return {name: rules.actions.get(name) if rules else None for name in card.combos}
        own = {gesture.id: gesture.action for gesture in self.mine.gestures}
        return {
            name: own[name] if name in own else getattr(self.config.stage, name)
            for name in card.combos
        }

    def reload(self) -> None:
        if self.app and self.mine.rules(self.app) is None:
            self.app = ""
        self._fill_own()
        self._arrange(force=True)
        self._fill_apps()
        own = [(_as_card(g), g.action) for g in self.mine.gestures]
        used = {action for _, action in own} | {
            getattr(self.config.stage, name) for g in catalog.GESTURES for name, _ in g.actions
        }
        names = [(action, name_of(action, self.mine)) for action in used]
        warnings = {} if self.app else catalog.conflicts(self.config, names, own)
        for name, card in {**self.cards, **self.own_cards}.items():
            card.reload(self._actions(card), bool(self.app), warnings.get(name, ""))
        current = profiles.match(self.config)
        for name, button in self.profile_buttons.items():
            button.setChecked(name == current)
            button.setVisible(not self.app)
        lines = {p.id: p.line for p in profiles.PROFILES}
        note = lines.get(current, "Personalizado por você")
        if self.app:
            note = f"O que você escolher aqui só vale no {self.app_box.currentText()}"
        self.profile_note.setText(note)
        self.forget_app.setVisible(bool(self.app))

    def _fill_apps(self) -> None:
        box = self.app_box
        box.clear()
        box.addItem("Em todos os programas", "")
        for rules in self.mine.apps:
            box.addItem(rules.name, rules.exe)
        box.insertSeparator(box.count())
        box.addItem("Outro programa…", ANOTHER)
        box.setCurrentIndex(max(box.findData(self.app), 0))

    # --- mudanças ---

    def _on_app(self, index: int) -> None:
        exe = self.app_box.itemData(index)
        if exe == ANOTHER:
            running = self.shell.running() if self.shell else ()
            items = [(name, exe) for exe, name in running if self.mine.rules(exe) is None]
            dialog = ListDialog("Gestos diferentes em…", items, self.window())
            if dialog.exec() and dialog.picked:
                name, exe = dialog.picked
                self.mine.add_app(exe, name)
                self.app = exe
        else:
            self.app = exe
        self.reload()

    def _on_forget_app(self) -> None:
        self.mine.remove_app(self.app)
        self.app = ""
        self.reload()

    def _on_action(self, name: str, action: str | None) -> None:
        if self.app:
            self.mine.set_rule(self.app, name, action)
        elif name in self.own_cards:
            self.mine.change(name, action=action)
        else:
            setattr(self.config.stage, name, action)
        self._on_card()

    def _on_remove(self, name: str) -> None:
        self.mine.remove(name)
        self.reload()

    def _on_card(self) -> None:
        self.reload()
        self.changed.emit()

    def _on_profile(self, name: str) -> None:
        profiles.apply(self.config, name)
        self.reload()
        self.changed.emit()

    # --- ensinar ---

    @property
    def teaching(self) -> bool:
        return self.pages.currentWidget() is self.teach

    def start_teaching(self) -> None:
        self.teach.start()
        self.pages.setCurrentWidget(self.teach)
        self.teach_button.hide()
        self.practice_button.hide()

    def _on_taught(self) -> None:
        self.pages.setCurrentIndex(0)
        self.teach_button.show()
        self.practice_button.show()
        self.reload()

    def go_back(self) -> None:
        if self.teaching:
            self._on_taught()
        else:
            self.closed.emit()

    def set_hands(self, frame: HandFrame) -> None:
        if self.teaching:
            self.teach.set_hands(frame)


def _as_card(own: OwnGesture) -> Gesture:
    return Gesture(own.id, "Seus", own.name, "", points=own.points, actions=((own.id, "Ação"),))
