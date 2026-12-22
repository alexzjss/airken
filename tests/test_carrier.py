"""Pegar e soltar com a área de transferência de verdade do Qt."""

import os
import subprocess
import sys
import time

import pytest
from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from airken.objects.tray import Tray, image_item, text_item
from airken.ui import carrier as module
from airken.ui.carrier import Carrier, to_png


class Rig:
    def __init__(self, monkeypatch):
        app = QApplication.instance() or QApplication([])
        monkeypatch.setattr(module, "COPY_MS", 150)
        monkeypatch.setattr(module, "SETTLE_MS", 10)
        self.clipboard = app.clipboard()
        self.clipboard.clear()
        self.viewed = []
        self.ran, self.said, self.sent, self.states = [], [], [], []
        self.selection = None  # o que o programa copiaria
        self.phone = True
        self.it = Carrier(
            self.clipboard,
            self.run,
            Tray(),
            carrying=self.states.append,
            flash=self.said.append,
            view=self.viewed.append,
            send=lambda item: self.phone and not self.sent.append(item),
        )

    def run(self, request):
        self.ran.append(request)
        if request == "copy:" and self.selection is not None:
            self.clipboard.setMimeData(self.selection)

    def pump(self, seconds=0.25):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            QApplication.processEvents()
            time.sleep(0.005)

    def take(self, text="olá"):
        self.selection = QMimeData()
        self.selection.setText(text)
        self.it.ask("take")
        self.pump()


@pytest.fixture
def rig(monkeypatch):
    rig = Rig(monkeypatch)
    yield rig
    rig.it.close()


def test_take_and_drop(rig):
    rig.take()
    assert rig.it.held.text == "olá" and rig.states == [True]
    rig.clipboard.setText("outra coisa")  # copiada no meio do caminho
    rig.it.ask("take")
    assert rig.ran == ["copy:", "paste:here"] and rig.clipboard.text() == "olá"
    assert rig.it.held is None and rig.states == [True, False]
    rig.pump()
    assert [i.text for i in rig.it.tray.items] == ["olá"]


def test_view_shows_the_selection_without_keeping_it(rig):
    rig.it.ask("view")
    rig.pump()
    assert rig.viewed == [None] and rig.said == []  # sem seleção, quem mostra decide
    rig.selection = QMimeData()
    rig.selection.setText("algo")
    rig.it.ask("view")
    rig.pump()
    assert rig.viewed[-1].text == "algo"
    assert rig.it.held is None and rig.it.tray.items == ()
    rig.take("na mão")
    rig.it.ask("view")
    assert rig.viewed[-1].text == "na mão"


def test_nothing_selected_is_explained_and_throwing_needs_something(rig):
    rig.it.ask("right")
    assert rig.ran == []
    rig.it.ask("take")
    rig.pump()
    assert rig.it.held is None and "Selecione" in rig.said[-1]


def test_files_win_over_their_own_path_and_formatting_is_kept(rig, tmp_path):
    path = tmp_path / "a.txt"
    path.touch()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(path))])
    mime.setText(str(path))
    item = module.read(mime)
    assert item.kind == "files" and module.write(item).urls() == mime.urls()
    mime = QMimeData()
    mime.setText("a")
    mime.setHtml("<b>a</b>")
    assert "<b>" in module.write(module.read(mime)).html()
    image = QImage(4, 3, QImage.Format.Format_RGB32)
    image.fill(0xFF3366)
    mime = QMimeData()
    mime.setImageData(image)
    back = QImage(module.write(module.read(mime)).imageData())
    assert (back.width(), back.height()) == (4, 3) and back.pixel(1, 1) == image.pixel(1, 1)
    assert module.read(QMimeData()) is None and module.read(None) is None


def test_up_goes_to_the_phone_and_stays_in_the_tray_without_one(rig):
    rig.take()
    rig.it.ask("up")
    assert [i.text for i in rig.sent] == ["olá"] and rig.it.held is None
    rig.phone = False
    rig.it.ask("phone")  # sem nada na mão: pega a seleção e já envia
    rig.pump()
    assert rig.said[-1] == "Nenhum celular conectado" and len(rig.it.tray.items) == 1


def test_received_things_are_ready_to_paste(rig):
    image = QImage(4, 3, QImage.Format.Format_RGB32)
    image.fill(0xFF3366)
    rig.it.receive(image_item(to_png(image)), "Pronto")
    assert not rig.clipboard.image().isNull() and rig.said == ["Pronto"]
    rig.it.receive(text_item("oi"), "Texto")
    first = rig.it.tray.items[1]
    rig.it.ask(str(first.id))
    assert rig.ran == ["paste:front"] and not rig.clipboard.image().isNull()
    rig.it.ask("clear")
    assert rig.it.tray.items == ()


COPY_AND_LEAVE = """
from PySide6.QtWidgets import QApplication
from airken.objects.tray import Tray, text_item
from airken.ui.carrier import Carrier
app = QApplication([])
it = Carrier(app.clipboard(), lambda request: None, Tray())
it.receive(text_item("fica depois de sair", "<b>fica</b>"), "")
it.close()
"""
READ = """
from PySide6.QtWidgets import QApplication
app = QApplication([])
print(ascii(app.clipboard().text()))
"""


def test_leaving_is_clean_and_keeps_what_was_copied():
    env = dict(os.environ)
    if sys.platform == "win32":
        env["QT_QPA_PLATFORM"] = "windows"  # a área de transferência de verdade

    def run(code):
        return subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60
        )

    left = run(COPY_AND_LEAVE)
    assert left.returncode == 0, left.stderr
    if sys.platform == "win32":
        assert "fica depois de sair" in run(READ).stdout


def test_several_files_reach_the_phone_one_by_one_and_folders_do_not(rig, tmp_path):
    from airken.objects.tray import files_item

    paths = [tmp_path / name for name in ("a.txt", "b.txt")]
    for path in paths:
        path.touch()
    (tmp_path / "pasta").mkdir()
    rig.it.held = files_item([*map(str, paths), str(tmp_path / "pasta")])
    rig.it.ask("up")
    assert [item.paths for item in rig.sent] == [(str(paths[1]),), (str(paths[0]),)]
    rig.it.held = files_item([str(tmp_path / "pasta")])
    rig.it.ask("up")
    assert len(rig.sent) == 2 and "Pastas" in rig.said[-1]
