"""Pegar, jogar e trocar com o celular: junta a área de transferência, a bandeja e o Windows.

Vive na thread do Qt, dona da área de transferência. Pegar é copiar e soltar é colar: funciona em
qualquer programa e nunca apaga o original.
"""

from __future__ import annotations

import ctypes
import logging
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QObject, QTimer, QUrl
from PySide6.QtGui import QClipboard, QGuiApplication, QImage

from airken.objects.tray import Item, Tray, files_item, image_item, text_item

log = logging.getLogger(__name__)

COPY_MS, SETTLE_MS = 900, 70  # até a cópia aparecer; até o programa terminar de entregá-la
HOLD_MS = 25_000  # com algo na mão, sem soltar
SIDES = ("left", "right")


def to_png(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def read(mime: QMimeData | None) -> Item | None:
    """Arquivos primeiro: o Explorador também oferece o caminho como texto."""
    if mime is None:
        return None
    paths = [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
    if item := files_item(paths):
        return item
    if mime.hasText() and (item := text_item(mime.text(), mime.html() if mime.hasHtml() else "")):
        return item
    if mime.hasImage():
        image = QImage(mime.imageData())
        if not image.isNull():
            return image_item(to_png(image))
    return None


def write(item: Item) -> QMimeData:
    mime = QMimeData()
    if item.kind == "files":
        mime.setUrls([QUrl.fromLocalFile(path) for path in item.paths])
    elif item.kind == "image":
        mime.setImageData(QImage.fromData(item.image))
    else:
        mime.setText(item.text)
        if item.html:
            mime.setHtml(item.html)
    return mime


class Carrier(QObject):
    def __init__(
        self,
        clipboard: QClipboard,
        run: Callable[[str], None],
        tray: Tray,
        *,
        show: Callable[[], None] = lambda: None,
        carrying: Callable[[bool], None] = lambda on: None,
        flash: Callable[[str], None] = lambda text: None,
        sound: Callable[[str], None] = lambda name: None,
        send: Callable[[Item], bool] = lambda item: False,
        view: Callable[[Item | None], None] = lambda item: None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._clipboard, self._run, self.tray = clipboard, run, tray
        self._show, self._carrying, self._flash = show, carrying, flash
        self._sound, self._send, self._view = sound, send, view
        self.held: Item | None = None
        self._then = ""  # o que fazer com o que está sendo copiado
        self._copying = self._timer(COPY_MS, self._nothing)
        self._settling = self._timer(SETTLE_MS, self._copied)
        self._holding = self._timer(HOLD_MS, self.put_down)
        clipboard.dataChanged.connect(self._changed)

    def _timer(self, ms: int, call: Callable[[], None]) -> QTimer:
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(ms)
        timer.timeout.connect(call)
        return timer

    # --- pedidos ---

    def ask(self, what: str) -> None:
        """``take``, ``here``, ``left``, ``right``, ``up``, ``down``, ``phone``, ``view``,
        ``clear`` ou o número de um item da bandeja."""
        if what == "take":
            if self.held is None:
                self._copy("hold")
            else:
                self._drop("here")
        elif what == "view":
            if self.held is not None:
                self._view(self.held)
            else:
                self._copy("view")
        elif what in ("phone", "up"):
            if self.held is not None:
                self._to_phone(self.held)
            else:
                self._copy("phone")
        elif what == "here" and self.held is None and self.tray.items:
            self._paste(self.tray.items[0], "here")
        elif what == "down":
            self.put_down()
        elif what in ("here", *SIDES):
            self._drop(what)
        elif what == "clear":
            self.tray.clear()
            self.put_down()
            self._flash("Bandeja vazia")
        elif what.isdigit() and (item := self.tray.get(int(what))):
            self._paste(item, "front")  # o cursor está sobre a bandeja, não sobre o destino

    def receive(self, item: Item, said: str) -> None:
        """Chegou do celular ou da câmera: entra na bandeja e já dá para colar."""
        self._clipboard.setMimeData(write(item))
        self.tray.add(item)
        self._sound("choose")
        self._flash(said)
        self._show()

    def put_down(self) -> None:
        """Larga na bandeja o que estava na mão."""
        self._copying.stop()
        self._settling.stop()
        self._holding.stop()
        self._then = ""
        if self.held is not None:
            self.held = None
            self._carrying(False)
            self._show()

    def close(self) -> None:
        """Entrega ao Windows o que está copiado, para continuar valendo depois que o airken fecha.

        Sem isto o Qt destruiria o conteúdo com o Python já encerrado, e o processo cairia.
        """
        self.put_down()
        if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
            if self._clipboard.ownsClipboard():
                ctypes.windll.ole32.OleFlushClipboard()
        else:
            self._clipboard.clear()

    # --- copiar ---

    def _copy(self, then: str) -> None:
        self._then = then
        self._copying.start()
        self._run("copy:")

    def _changed(self) -> None:
        if self._then:
            self._copying.stop()
            self._settling.start()  # alguns programas avisam várias vezes

    def _nothing(self) -> None:
        then, self._then = self._then, ""
        if then == "view":  # sem nada selecionado, vale o que estiver na bandeja
            self._view(None)
            return
        self._sound("cancel")
        self._flash("Selecione algo antes de pegar")

    def _copied(self) -> None:
        then, self._then = self._then, ""
        try:
            item = read(self._clipboard.mimeData())
        except Exception:
            log.warning("Área de transferência ilegível", exc_info=True)
            item = None
        if then == "view":
            self._view(item)
            return
        if item is None:
            self._nothing()
            return
        item = self.tray.add(item)
        if then == "phone":
            self._to_phone(item)
            return
        self.held = item
        self._carrying(True)
        self._holding.start()
        self._sound("open")
        self._show()

    # --- colar ---

    def _drop(self, where: str) -> None:
        item = self.held
        if item is not None:
            self.put_down()
            self._paste(item, where)

    def _paste(self, item: Item, where: str) -> None:
        self._clipboard.setMimeData(write(item))
        self._sound("snap")
        self._run(f"paste:{where}")

    def _to_phone(self, item: Item) -> None:
        self.put_down()
        parts = [item]
        if item.kind == "files":  # o celular baixa um por vez, e pasta não tem como baixar
            files = [path for path in item.paths if Path(path).is_file()]
            parts = [files_item([path]) for path in files]
            if not parts:
                self._flash("Pastas não vão para o celular")
                return
        if all([self._send(part) for part in reversed(parts)]):
            self._sound("snap")
            self._flash("Enviado para o celular")
        else:
            self._flash("Nenhum celular conectado")
