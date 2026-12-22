"""Tela que pisca em preto e branco para medir a latência de ponta a ponta."""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme

# Cada lampejo são duas trocas; 0,2 s entre trocas limita a 2,5 Hz (abaixo dos 3 Hz
# considerados seguros para fotossensibilidade). O limite vale aqui, não em quem chama.
MIN_SWITCH_INTERVAL = 0.2


class FlashWindow(QWidget):
    started = Signal()  # o usuário leu o aviso e confirmou
    painted = Signal(bool, float)  # (claro, time.perf_counter() após o quadro ir à tela)
    cancelled = Signal()

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setWindowTitle("airken — teste de latência")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(theme.style())
        self.setFont(theme.font(14))
        self.resize(900, 620)
        self._bright = False
        self._wanted = False
        self._running = False
        self._unreported = False  # troca pedida e ainda não informada
        self._drawn = False  # o paintEvent já desenhou essa troca
        self._last_switch = float("-inf")
        self._later = QTimer(self)
        self._later.setSingleShot(True)
        self._later.setTimerType(Qt.TimerType.PreciseTimer)
        self._later.timeout.connect(self._apply)

        self.intro = QWidget()
        # Largura fixa (e sem alinhar cada rótulo) para o Qt calcular a altura da quebra.
        self.intro.setFixedWidth(640)
        column = QVBoxLayout(self.intro)
        column.setSpacing(14)
        column.addStretch(1)
        for text, style in (
            ("Teste de latência", "font-size: 28px; font-weight: 700;"),
            (
                "Aponte a câmera do celular para esta tela, de modo que ela ocupe boa parte "
                "da imagem, e mantenha o aparelho parado.",
                f"font-size: 16px; color: {theme.TEXT};",
            ),
            (
                "Atenção: a tela inteira vai alternar entre preto e branco por alguns segundos "
                "(menos de 3 lampejos por segundo). Se você ou alguém por perto tem "
                "fotossensibilidade ou epilepsia, não continue.",
                f"font-size: 14px; color: {theme.WARN};",
            ),
        ):
            label = QLabel(text)
            label.setStyleSheet(style)
            label.setWordWrap(True)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            column.addWidget(label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_button = QPushButton("Cancelar (Esc)")
        self.cancel_button.clicked.connect(self._cancel)
        self.start_button = QPushButton("Começar teste")
        self.start_button.clicked.connect(self._start)
        self.start_button.setAutoDefault(True)
        row.addWidget(self.cancel_button)
        row.addWidget(self.start_button)
        row.addStretch(1)
        column.addSpacing(10)
        column.addLayout(row)
        column.addStretch(1)
        outer = QVBoxLayout(self)
        outer.addWidget(self.intro, 0, Qt.AlignmentFlag.AlignHCenter)

    @property
    def running(self) -> bool:
        return self._running

    def set_bright(self, bright: bool) -> None:
        """Ignorado antes da confirmação. Trocas rápidas demais são adiadas."""
        if not self._running:
            return
        self._wanted = bool(bright)
        if self._wanted == self._bright:
            self._later.stop()
            return
        wait = self._last_switch + MIN_SWITCH_INTERVAL - time.perf_counter()
        if wait > 0:
            self._later.start(int(wait * 1000) + 1)
        else:
            self._apply()

    def _apply(self) -> None:
        if not self._running or self._wanted == self._bright:
            return
        self._bright = self._wanted
        self._last_switch = time.perf_counter()
        self._unreported, self._drawn = True, False
        self.repaint()  # síncrono: pinta e descarrega antes de voltar
        self._report()

    def _report(self) -> None:
        # Se o repaint não pintou (janela coberta), o paintEvent reagenda este aviso.
        if self._unreported and self._drawn:
            self._unreported = False
            self.painted.emit(self._bright, time.perf_counter())

    def _start(self) -> None:
        self._running = True
        self._bright = self._wanted = False
        self.intro.hide()
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.setFocus()
        self.update()
        self.started.emit()

    def _cancel(self) -> None:
        self.hide()
        self.cancelled.emit()

    def showEvent(self, event) -> None:
        self._running = False
        self._bright = self._wanted = False
        self.intro.show()
        self.unsetCursor()
        super().showEvent(event)
        self.start_button.setFocus()

    def hideEvent(self, event) -> None:
        self._running = False
        self._later.stop()
        super().hideEvent(event)

    def keyPressEvent(self, event) -> None:
        focused = self.focusWidget()
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and focused in (
            self.start_button,
            self.cancel_button,
        ):
            focused.click()  # fora de um QDialog o Enter não aciona botões sozinho
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        self._cancel()

    def closeEvent(self, event) -> None:
        if event.spontaneous():  # Alt+F4; close() do programa não conta como desistência
            self.cancelled.emit()
        super().closeEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        if not self._running:
            painter.fillRect(self.rect(), theme.color(theme.BG))
            return
        painter.fillRect(self.rect(), QColor("#ffffff" if self._bright else "#000000"))
        painter.setPen(QColor("#808080"))
        painter.setFont(theme.font(13))
        painter.drawText(
            self.rect().adjusted(0, 0, 0, -16),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
            "Medindo… Esc ou clique para cancelar",
        )
        if self._unreported and not self._drawn:
            self._drawn = True
            QTimer.singleShot(0, self._report)
