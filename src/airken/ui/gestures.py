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
    QVBoxLayout,
    QWidget,
)

from airken import catalog, profiles
from airken.catalog import Gesture
from airken.config import Config

from . import holo, icons, theme
from .hands import HandClip

CARD_WIDTH = 250
GAP = 12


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

    def __init__(self, gesture: Gesture, config: Config, choices) -> None:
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
        if gesture.switch or gesture.actions:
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

        self.combos: dict[str, QComboBox] = {}
        for name, title in gesture.actions:
            row = QHBoxLayout()
            if len(gesture.actions) > 1:
                caption = label(title, "muted", size=12)
                caption.setFixedWidth(62)
                row.addWidget(caption)
            box = QComboBox()
            for text, data in choices:
                box.addItem(text, data)
            box.setAccessibleName(f"{gesture.title}: {title}")
            box.currentIndexChanged.connect(lambda _, n=name: self._on_action(n))
            box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            row.addWidget(box, 1)
            column.addLayout(row)
            self.combos[name] = box
        self.note = label("", "hint", wrap=True)
        self.note.hide()
        column.addWidget(self.note)
        column.addStretch(1)

    def reload(self, warning: str) -> None:
        on = catalog.enabled(self.gesture, self.config)
        if self.switch is not None:
            self.switch.setChecked(on)
        self.clip.dim = not on
        self.clip.update()
        self.title.setStyleSheet(f"font-weight: 600; color: {theme.TEXT if on else theme.MUTED};")
        for name, box in self.combos.items():
            box.blockSignals(True)
            box.setCurrentIndex(max(box.findData(getattr(self.config.stage, name)), 0))
            box.blockSignals(False)
        self.note.setText(warning)
        self.note.setVisible(bool(warning))

    def _on_switch(self, on: bool) -> None:
        catalog.set_enabled(self.gesture, self.config, on)
        self.changed.emit()

    def _on_action(self, name: str) -> None:
        setattr(self.config.stage, name, self.combos[name].currentData())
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
        painter.setBrush(theme.color("#123240" if on else theme.RAISED))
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

    def __init__(self, config: Config, choices) -> None:
        super().__init__()
        self.config = config
        self.names = tuple((data, text) for text, data in choices if data)
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        head = QHBoxLayout()
        back = QPushButton("‹  Voltar")
        back.clicked.connect(self.closed)
        self.back_button = back
        head.addWidget(back)
        head.addWidget(label("Meus gestos", "title"))
        head.addStretch(1)
        self.practice_button = QPushButton("&Praticar")
        self.practice_button.clicked.connect(self.practice_requested)
        head.addWidget(self.practice_button)
        column.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.profile_buttons = {p.id: ProfileButton(p) for p in profiles.PROFILES}
        for name, button in self.profile_buttons.items():
            button.clicked.connect(lambda _, n=name: self._on_profile(n))
            row.addWidget(button)
        self.profile_note = label("", "muted")
        row.addWidget(self.profile_note, 1)
        column.addLayout(row)

        self.content = QWidget()
        self.sections = QVBoxLayout(self.content)
        self.sections.setContentsMargins(0, 0, 4, 0)
        self.sections.setSpacing(8)
        self.cards: dict[str, GestureCard] = {}
        self._grids: list[tuple[QGridLayout, list[GestureCard]]] = []
        for group in catalog.GROUPS:
            header = label(group.upper(), "section")
            header.setStyleSheet(f"color: {theme.ACCENT}; padding-top: 6px;")
            self.sections.addWidget(header)
            grid = QGridLayout()
            grid.setSpacing(GAP)
            cards = []
            for gesture in catalog.GESTURES:
                if gesture.group == group:
                    card = GestureCard(gesture, config, choices)
                    card.changed.connect(self._on_card)
                    self.cards[gesture.id] = card
                    cards.append(card)
            self._grids.append((grid, cards))
            self.sections.addLayout(grid)
        self.sections.addStretch(1)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setWidget(self.content)
        column.addWidget(self.area, 1)
        self._columns = 0
        self._arrange()
        self.reload()

    def _arrange(self) -> None:
        columns = max((self.width() - 12 + GAP) // (CARD_WIDTH + GAP), 1)
        if columns == self._columns:
            return
        self._columns = columns
        for grid, cards in self._grids:
            while grid.count():
                grid.takeAt(0)
            for column in range(grid.columnCount() + 1):
                grid.setColumnStretch(column, 0)
            for index, card in enumerate(cards):
                grid.addWidget(card, index // columns, index % columns)
            grid.setColumnStretch(columns, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange()

    def reload(self) -> None:
        warnings = catalog.conflicts(self.config, self.names)
        for name, card in self.cards.items():
            card.reload(warnings.get(name, ""))
        current = profiles.match(self.config)
        for name, button in self.profile_buttons.items():
            button.setChecked(name == current)
        lines = {p.id: p.line for p in profiles.PROFILES}
        self.profile_note.setText(lines.get(current, "Personalizado por você"))

    def _on_card(self) -> None:
        self.reload()
        self.changed.emit()

    def _on_profile(self, name: str) -> None:
        profiles.apply(self.config, name)
        self.reload()
        self.changed.emit()
