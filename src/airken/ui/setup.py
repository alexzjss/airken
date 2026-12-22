"""Passo a passo inicial e prática guiada. Grande o bastante para ler a dois metros do monitor."""

from __future__ import annotations

import math
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from airken import profiles
from airken.catalog import BY_ID
from airken.config import Config
from airken.fit import Check, Fit
from airken.tutorial import REACH, LessonView
from airken.types import HandFrame

from . import holo, icons, theme
from .gestures import ProfileButton, label
from .hands import HandClip
from .widgets import PreviewView

BY_HAND = {
    "how": "Jeito", "profile": "Uso", "connect": "Celular", "place": "Posição",
    "train": "Treino", "practice": "Prática", "done": "Pronto",
}  # fmt: skip
BY_EYES = {
    "how": "Jeito", "connect": "Celular", "sight": "Olhar", "practice": "Prática", "done": "Pronto",
}  # fmt: skip
WAYS = (
    profiles.Profile(
        "eyes", "Olhos e braços", "Olhe para mirar. As mãos ficam livres",
        ("Calibração de um minuto", "Clique com os dedos, o olhar ou uma piscada",
         "Braços trocam e movem janelas"),
        "zoom", {},
    ),
    profiles.Profile(
        "hand", "Mão como cursor", "A mão erguida leva o cursor",
        ("Mira mais fina, mas cansa mais", "Pinça para clicar, dois dedos para rolar",
         "Anel de programas e ações"),
        "cursor", {},
    ),
)  # fmt: skip
DONE = {
    True: (
        "Ligue o Controle no alto da janela e olhe para a tela.",
        ("close", "F8 para tudo na hora. Cruzar os braços pausa e retoma."),
        ("zoom", "Ao ligar, três pontos em cinco segundos ajustam o olhar ao lugar do dia."),
        ("mic", "Com os comandos falados ligados, dizer “clica” ou o número também vale."),
        ("sliders", "Em Ajustes → Olhar você liga e desliga cada jeito de clicar."),
    ),
    False: (
        "Ligue o Controle no alto da janela e mostre a palma aberta.",
        ("close", "F8 para tudo na hora, mesmo com outra janela na frente."),
        ("actions", "Segure polegar e médio para abrir o anel: quase tudo está ali."),
        ("sliders", "Em Meus gestos você liga, desliga e troca o que cada gesto faz."),
    ),
}
SETTLED = 1.2  # s com tudo certo antes de dizer que pode seguir


class Trail(QWidget):
    """Onde a pessoa está no passo a passo."""

    def __init__(self) -> None:
        super().__init__()
        self.index, self.names = 0, tuple(BY_HAND.values())
        self.setFixedHeight(40)
        self.setMinimumWidth(420)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_step(self, path: dict[str, str], step: str) -> None:
        self.names, self.index = tuple(path.values()), list(path).index(step)
        name = f"Passo {self.index + 1} de {len(path)}: {path[step]}"
        self.setAccessibleName(name)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        step = self.width() / len(self.names)
        for index, name in enumerate(self.names):
            x = step * (index + 0.5)
            done, now = index < self.index, index == self.index
            if index:
                painter.setPen(holo.pen(theme.ACCENT if done or now else theme.BORDER, 2))
                painter.drawLine(QPointF(x - step + 9, 10), QPointF(x - 9, 10))
            painter.setPen(holo.pen(theme.ACCENT if done or now else theme.BORDER, 2))
            painter.setBrush(theme.color(theme.ACCENT if done else theme.BG))
            painter.drawEllipse(QPointF(x, 10), 5, 5)
            if now:
                holo.glow(painter, QPointF(x, 10), 14, theme.ACCENT, 150)
            tone = theme.TEXT if now else theme.MUTED if done else theme.FAINT
            holo.write(painter, QRectF(x - step / 2, 20, step, 18), name, 12, tone, bold=now)


class CheckRow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.check = Check("", "", "wait", "")
        self.setFixedHeight(64)

    def set_check(self, check: Check) -> None:
        if check != self.check:
            self.check = check
            self.setAccessibleName(f"{check.title}: {check.text}")
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        check = self.check
        tone = {"ok": theme.ACCENT, "warn": theme.WARN, "wait": theme.FAINT}[check.state]
        painter.setPen(holo.pen(tone, 1.4))
        painter.setBrush(theme.color(tone, 28))
        painter.drawEllipse(QRectF(4, 14, 34, 34))
        glyph = {"ok": "check", "warn": "alert", "wait": "timer"}[check.state]
        icons.paint(painter, glyph, QRectF(12, 22, 18, 18), tone)
        room = self.width() - 56
        holo.write(painter, QRectF(52, 8, room, 22), check.title, 14, theme.MUTED, left=True)
        body = theme.TEXT if check.state != "wait" else theme.MUTED
        holo.write(painter, QRectF(52, 28, room, 28), check.text, 17, body, left=True)


class PracticeView(QWidget):
    """O quadro da lição: alvos, cursor e anel de mentira."""

    def __init__(self) -> None:
        super().__init__()
        self.view = LessonView()
        self._cheer = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(320, 220)

    def set_view(self, view: LessonView) -> None:
        if view.cheer and not self.view.cheer:
            self._cheer = time.monotonic()
            self._timer.start()
        elif not view.cheer:
            self._timer.stop()
        if view != self.view:
            self.view = view
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        view, height = self.view, self.height()
        holo.glass(painter, QRectF(self.rect()).adjusted(1, 1, -1, -1), radius=14, on=False)

        def at(spot) -> QPointF:
            return QPointF(spot[0] * self.width(), spot[1] * height)

        for dot in view.dots:
            radius = REACH * height
            holo.glow(painter, at(dot), radius * 1.5, theme.ACCENT, 60)
            holo.ring(painter, at(dot), radius, theme.ACCENT, 2, 200)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.color(theme.TEXT))
            painter.drawEllipse(at(dot), 4, 4)
        if view.cursor is not None and not view.finished:
            spot = at(view.cursor)
            if view.ring:
                holo.ring(painter, spot, 70, theme.ACCENT, 2, 200)
                holo.ticks(painter, spot, 64, 6, 48, theme.ACCENT, 120)
                holo.arc(painter, 70, 68, 44, theme.ACCENT, 6, center=spot)
                holo.write(painter, QRectF(spot.x() - 60, spot.y() - 64, 120, 24), "aqui", 14)
            holo.symbol(painter, spot, 17, plain=True, close=view.pinch)
        if view.cheer:
            age = time.monotonic() - self._cheer
            middle = QPointF(self.width() / 2, height / 2)
            grow = 1 - math.exp(-6 * age)
            holo.ring(painter, middle, 30 + 90 * grow, theme.ACCENT, 3, round(255 * (1 - grow)))
            holo.glow(painter, middle, 90, theme.ACCENT, 90)
            icons.paint(painter, "check", QRectF(middle.x() - 32, middle.y() - 32, 64, 64),
                        theme.TEXT)  # fmt: skip


class SetupView(QWidget):
    """Os passos, menos o do celular e o do treino, que usam as telas de sempre."""

    step_changed = Signal(str)
    profile_changed = Signal()
    practice_requested = Signal(bool)
    skip_requested = Signal()
    back_requested = Signal()
    sight_requested = Signal()  # calibrar o olhar
    finished = Signal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.step = ""
        self.alone = False  # só a prática, fora do passo a passo
        self.eyes = False  # o caminho escolhido
        self.fit = Fit()
        self._good_since: float | None = None
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        self.pages = QStackedWidget()
        self.how_page = self._build_how()
        self.sight_page = self._build_sight()
        self.profile_page = self._build_profile()
        self.place_page = self._build_place()
        self.practice_page = self._build_practice()
        self.done_page = self._build_done()
        for page in (
            self.how_page, self.profile_page, self.place_page, self.sight_page,
            self.practice_page, self.done_page,
        ):  # fmt: skip
            self.pages.addWidget(page)
        column.addWidget(self.pages, 1)

    # --- montagem ---

    @staticmethod
    def _page(title: str, line: str) -> tuple[QWidget, QVBoxLayout]:
        page = QFrame()
        page.setProperty("role", "card")
        column = QVBoxLayout(page)
        column.setContentsMargins(24, 20, 24, 20)
        column.setSpacing(12)
        head = label(title)
        head.setStyleSheet("font-size: 27px; font-weight: 700;")
        column.addWidget(head)
        column.addWidget(label(line, "muted", wrap=True, size=15))
        return page, column

    @staticmethod
    def _button(text: str, call, primary: bool = False) -> QPushButton:
        button = QPushButton(text)
        button.setMinimumHeight(44)
        if primary:
            button.setProperty("tone", "primary")
        button.clicked.connect(call)
        return button

    def _build_how(self) -> QWidget:
        page, column = self._page(
            "O que vai levar o cursor?", "Dá para trocar depois, em Ajustes → Mover-se pela tela."
        )
        row = QHBoxLayout()
        row.setSpacing(12)
        self.way_buttons = {way.id: ProfileButton(way, large=True) for way in WAYS}
        for name, button in self.way_buttons.items():
            button.clicked.connect(lambda _, n=name: self._choose_way(n == "eyes"))
            row.addWidget(button)
        column.addStretch(1)
        column.addLayout(row, 4)
        column.addStretch(1)
        return page

    def _build_sight(self) -> QWidget:
        page, column = self._page(
            "Ensine seu olhar",
            "Uma tela cheia mostra se o celular está no lugar. Depois é só seguir um ponto por "
            "um minuto.",
        )
        column.addStretch(1)
        for glyph, text in (
            ("phone", "Celular logo abaixo do meio da tela, em pé e reto para o seu rosto."),
            ("expand", "A 40 a 60 cm de você: mais perto, mais preciso."),
            ("sun", "Luz de frente no rosto. Sem uma janela clara atrás de você."),
        ):
            column.addLayout(_line(glyph, text))
            column.addSpacing(8)
        self.sight_note = label("", "hint", wrap=True)
        self.sight_note.setStyleSheet("font-size: 16px;")
        column.addWidget(self.sight_note)
        column.addStretch(2)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.hand_button = self._button("Usar a mão", lambda: self._choose_way(False))
        self.sight_button = self._button("Começar", self.sight_requested, True)
        buttons.addWidget(self.hand_button)
        buttons.addWidget(self.sight_button)
        column.addLayout(buttons)
        return page

    def _build_profile(self) -> QWidget:
        page, column = self._page(
            "Como você vai usar?", "Isso escolhe quais gestos ficam ligados. Dá para mudar depois."
        )
        row = QHBoxLayout()
        row.setSpacing(12)
        self.profile_buttons = {p.id: ProfileButton(p, large=True) for p in profiles.PROFILES}
        for name, button in self.profile_buttons.items():
            button.clicked.connect(lambda _, n=name: self._choose(n))
            row.addWidget(button)
        column.addStretch(1)
        column.addLayout(row, 4)
        column.addStretch(1)
        return page

    def _build_place(self) -> QWidget:
        page, column = self._page(
            "Posicione o celular",
            "Sente como vai usar e mostre a mão aberta. As dicas mudam na hora.",
        )
        row = QHBoxLayout()
        row.setSpacing(20)
        self.preview = PreviewView()
        row.addWidget(self.preview, 3)
        side = QVBoxLayout()
        side.addStretch(1)
        self.rows = [CheckRow() for _ in range(4)]
        for widget in self.rows:
            side.addWidget(widget)
        side.addStretch(1)
        row.addLayout(side, 2)
        column.addLayout(row, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.place_button = self._button("Continuar assim mesmo", self._after_place)
        buttons.addWidget(self.place_button)
        column.addLayout(buttons)
        return page

    def _build_practice(self) -> QWidget:
        page = QFrame()
        page.setProperty("role", "card")
        column = QVBoxLayout(page)
        column.setContentsMargins(24, 18, 24, 18)
        column.setSpacing(10)
        self.lesson_text = label("", wrap=True)
        self.lesson_text.setStyleSheet("font-size: 27px; font-weight: 700;")
        self.lesson_text.setMinimumHeight(72)
        self.lesson_text.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        column.addWidget(self.lesson_text)
        row = QHBoxLayout()
        row.setSpacing(16)
        left = QVBoxLayout()
        self.clip = HandClip(playing=True)
        self.clip.setMinimumWidth(200)
        left.addWidget(self.clip, 3)
        self.practice_preview = PreviewView()
        left.addWidget(self.practice_preview, 2)
        row.addLayout(left, 2)
        self.canvas = PracticeView()
        row.addWidget(self.canvas, 5)
        column.addLayout(row, 1)
        self.lesson_note = label("", "hint", wrap=True)
        self.lesson_note.setStyleSheet("font-size: 16px;")
        self.lesson_note.setMinimumHeight(24)
        column.addWidget(self.lesson_note)
        buttons = QHBoxLayout()
        self.counter = label("", "muted")
        buttons.addWidget(self.counter)
        buttons.addStretch(1)
        self.previous_button = self._button("Anterior", self.back_requested)
        self.skip_button = self._button("Pular este", self.skip_requested)
        self.leave_button = self._button("Sair da prática", self.leave_practice)
        for button in (self.previous_button, self.skip_button, self.leave_button):
            buttons.addWidget(button)
        column.addLayout(buttons)
        return page

    def _build_done(self) -> QWidget:
        page, column = self._page("Tudo pronto", "")
        self.done_parts = {}
        for eyes, (first, *lines) in DONE.items():
            part = QWidget()
            inside = QVBoxLayout(part)
            inside.setContentsMargins(0, 0, 0, 0)
            inside.addWidget(label(first, "muted", wrap=True, size=15))
            inside.addStretch(1)
            for glyph, text in lines:
                inside.addLayout(_line(glyph, text))
                inside.addSpacing(8)
            inside.addStretch(2)
            column.addWidget(part, 1)
            self.done_parts[eyes] = part
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self._button("Começar a usar", self.finish, True))
        column.addLayout(buttons)
        return page

    # --- passos ---

    def go(self, step: str) -> None:
        before, self.step = self.step, step
        if before == "practice" and step != "practice":
            self.practice_requested.emit(False)
        if step == "how":
            self.eyes = self.config.gestures.move == "eyes"
            for name, button in self.way_buttons.items():
                button.setChecked(self.config.setup.done and name == self.config.gestures.move)
            self.pages.setCurrentWidget(self.how_page)
            self.way_buttons["eyes"].setFocus()
        elif step == "sight":
            self.sight_note.setText("")
            self.sight_button.setText("Começar")
            self.pages.setCurrentWidget(self.sight_page)
            self.sight_button.setFocus()
        elif step == "profile":
            current = profiles.match(self.config)
            for name, button in self.profile_buttons.items():
                button.setChecked(name == current)
            self.pages.setCurrentWidget(self.profile_page)
            self.profile_buttons[current or "essential"].setFocus()
        elif step == "place":
            self.fit, self._good_since = Fit(), None
            self._show_ready(False)
            self.pages.setCurrentWidget(self.place_page)
        elif step == "practice":
            self.pages.setCurrentWidget(self.practice_page)
            self.practice_requested.emit(True)
        elif step == "done":
            for eyes, part in self.done_parts.items():
                part.setVisible(eyes == self.eyes)
            self.pages.setCurrentWidget(self.done_page)
        self.step_changed.emit(step)

    @property
    def path(self) -> dict[str, str]:
        return BY_EYES if self.eyes else BY_HAND

    def _choose_way(self, eyes: bool) -> None:
        self.eyes = eyes
        self.config.setup.eyes = True  # já escolheu: não oferecer o olhar de novo ao ligar
        if eyes:
            self.config.big.arms = True  # os braços fazem parte deste jeito
        else:
            self.config.gestures.move = "hand"
        self.profile_changed.emit()
        self.go("connect" if eyes else "profile")

    def connected(self) -> None:
        self.go("sight" if self.eyes else "place")

    def sighted(self, accepted: bool) -> None:
        """A calibração fechou."""
        if self.step != "sight":
            return
        if accepted:
            self.go("practice")
            return
        self.sight_note.setText("O olhar não foi calibrado. Repita quando quiser, ou use a mão.")
        self.sight_button.setText("Tentar de novo")

    def _choose(self, name: str) -> None:
        profiles.apply(self.config, name)
        self.profile_changed.emit()
        self.go("connect")

    def _after_place(self) -> None:
        self.go("practice" if self.config.gestures.trained else "train")

    def leave_practice(self) -> None:
        self.finish() if self.alone else self.go("done")

    def finish(self) -> None:
        self.go("")
        self.alone = False
        self.finished.emit()

    # --- dados ---

    @property
    def wants_frames(self) -> bool:
        return self.step in ("place", "practice")

    def set_frame(self, frame, hands: HandFrame | None, fps: float) -> None:
        if self.step == "practice":
            self.practice_preview.set_frame(_small(frame.image), hands)
            return
        self.preview.set_frame(frame.image, hands)
        self.fit.update(frame, hands)
        checks = self.fit.checks(fps)
        for row, check in zip(self.rows, checks, strict=True):
            row.set_check(check)
        if not Fit.good(checks):
            self._good_since = None
        elif self._good_since is None:
            self._good_since = frame.t_recv
        ready = self._good_since is not None and frame.t_recv - self._good_since >= SETTLED
        self._show_ready(ready)

    def _show_ready(self, ready: bool) -> None:
        tone = "primary" if ready else ""
        if self.place_button.property("tone") != tone:
            self.place_button.setProperty("tone", tone)
            self.place_button.setText("Tudo certo, continuar" if ready else "Continuar assim mesmo")
            self.place_button.style().unpolish(self.place_button)
            self.place_button.style().polish(self.place_button)

    def set_lesson(self, view: LessonView) -> None:
        if self.step != "practice":
            return
        if view.finished:
            self.leave_practice()
            return
        self.clip.set_gesture(BY_ID.get("arm" if view.gesture == "rest" else view.gesture))
        text = "Isso!" if view.cheer else view.text
        if view.steps > 1 and not view.cheer:
            text += f"  ({view.done}/{view.steps})"
        self.lesson_text.setText(text)
        self.lesson_note.setText("" if view.cheer else view.note)
        self.counter.setText(f"Gesto {view.index + 1} de {view.total}")
        self.previous_button.setEnabled(view.index > 0)
        self.canvas.set_view(view)


def _line(glyph: str, text: str) -> QHBoxLayout:
    line = QHBoxLayout()
    line.setSpacing(14)
    line.addWidget(_Glyph(glyph))
    line.addWidget(label(text, wrap=True, size=16), 1)
    return line


class _Glyph(QWidget):
    def __init__(self, name: str) -> None:
        super().__init__()
        self.name = name
        self.setFixedSize(40, 40)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(holo.pen(theme.BORDER, 1.4))
        painter.setBrush(theme.color(theme.RAISED))
        painter.drawEllipse(QRectF(1, 1, 38, 38))
        icons.paint(painter, self.name, QRectF(10, 10, 20, 20), theme.ACCENT)


def _small(image: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(image[::2, ::2])
