"""Gera os ícones e as imagens do README com os mesmos desenhos do aplicativo.

    python tools/art.py

Rode de novo depois de mudar ``ui/holo.py``. As mãos são sintéticas: nenhuma foto entra aqui.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import gesture_hands as sim  # noqa: E402
from airken.companion import Card, Notice, Row  # noqa: E402
from airken.config import Config  # noqa: E402
from airken.desktop.machine import Load  # noqa: E402
from airken.mine import Mine  # noqa: E402
from airken.objects.scan import png  # noqa: E402
from airken.objects.solid import reactor  # noqa: E402
from airken.objects.tray import Tray, files_item, image_item, text_item  # noqa: E402
from airken.stage import cards, dial, menus  # noqa: E402
from airken.stage.hub import Hub  # noqa: E402
from airken.stage.keyboard import AirKeyboard  # noqa: E402
from airken.stage.space import Space  # noqa: E402
from airken.stage.viewer import Model, Viewer  # noqa: E402
from airken.types import (  # noqa: E402
    ButtonDown,
    MoveTo,
    Option,
    ReleaseAll,
    Resize,
    StageView,
    Zoom,
)
from airken.ui import holo, theme  # noqa: E402
from airken.ui.card import CardWindow  # noqa: E402
from airken.ui.gestures import GesturesPage  # noqa: E402
from airken.ui.objects import TrayWindow  # noqa: E402
from airken.ui.ring_editor import RingPage  # noqa: E402
from airken.ui.scenes import HubInfo  # noqa: E402
from airken.ui.stage import StageWindow  # noqa: E402
from airken.ui.tray import tile  # noqa: E402
from airken.ui.widgets import CONNECTIONS  # noqa: E402

DOCS, WEB = ROOT / "docs", ROOT / "src/airken/capture/web"
RING = sim.Pose((0.05, 0.52, 0.10, 0.05), (-0.004, 0.004, -0.012), 12)
GESTURES = (
    (sim.OPEN, "Palma aberta", "liga o controle"),
    (sim.PINCH, "Pinça", "clica e arrasta"),
    (sim.TWO, "Dois dedos", "rola a página"),
    (RING, "Polegar no médio", "abre o anel"),
    (sim.FIST, "Mão fechada", "pega a janela"),
)


def canvas(width: int, height: int) -> tuple[QImage, QPainter]:
    image = QImage(width * 2, height * 2, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    return image, painter


def back(painter: QPainter, width: int, height: int) -> None:
    shade = QLinearGradient(0, 0, width, height)
    shade.setColorAt(0, QColor("#0d2130"))
    shade.setColorAt(1, theme.color(theme.BG))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(shade)
    painter.drawRoundedRect(QRectF(0, 0, width, height), 18, 18)


def hand(painter: QPainter, pose, center: QPointF, size: float, *lit: int) -> None:
    points = sim.joints(pose)[:, :2]
    low, high = points.min(axis=0), points.max(axis=0)
    middle = (low + high) / 2
    spots = [
        center + QPointF(*(float(v) for v in (point - middle) / 0.19 * size)) for point in points
    ]
    for a, b in CONNECTIONS:
        holo.stroke(
            painter, lambda a=a, b=b: painter.drawLine(spots[a], spots[b]), theme.ACCENT, 2.2, 190
        )
    painter.setPen(Qt.PenStyle.NoPen)
    for index, spot in enumerate(spots):
        painter.setBrush(theme.color(theme.TEXT if index in (4, 8, 12, 16, 20) else theme.ACCENT))
        side = 3.6 if index in (4, 8, 12, 16, 20) else 2.4
        painter.drawEllipse(spot, side, side)
    if lit:
        spot = sum((spots[i] for i in lit), QPointF()) / len(lit)
        holo.glow(painter, spot, size * 0.22, theme.ACCENT, 200)


def banner() -> None:
    image, painter = canvas(1200, 380)
    back(painter, 1200, 380)
    spot = QPointF(960, 190)
    holo.ticks(painter, spot, 172, 8, 120, theme.ACCENT, 70)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(holo.pen(theme.ACCENT, 1, 70))
    painter.drawEllipse(spot, 150, 150)
    for middle in (45, 225):
        holo.arc(painter, 128, middle - 58, 116, theme.ACCENT, 9, center=spot)
    hand(painter, sim.PINCH, spot + QPointF(0, 6), 190, 4, 8)
    holo.symbol(painter, QPointF(118, 142), 48)
    holo.write(painter, QRectF(186, 92, 500, 100), "airken", 78, left=True, spacing=1)
    holo.write(painter, QRectF(74, 214, 640, 40), "Controle o Windows com as mãos.", 27, left=True)
    holo.write(painter, QRectF(74, 256, 640, 34), "O celular é o olho. O resto acontece no seu PC.",
               19, theme.MUTED, bold=False, left=True)  # fmt: skip
    painter.end()
    image.save(str(DOCS / "banner.png"))


def gestures() -> None:
    width, height, gap = 224, 236, 20
    whole = len(GESTURES) * (width + gap) - gap
    image, painter = canvas(whole, height)
    touching = {sim.PINCH: (4, 8), RING: (4, 12)}
    for index, (pose, name, effect) in enumerate(GESTURES):
        painter.save()
        painter.translate(index * (width + gap), 0)
        back(painter, width, height)
        hand(painter, pose, QPointF(width / 2, 92), 132, *touching.get(pose, ()))
        holo.write(painter, QRectF(8, 172, width - 16, 26), name, 17)
        holo.write(painter, QRectF(8, 197, width - 16, 22), effect, 14, theme.MUTED, bold=False)
        painter.restore()
    painter.end()
    image.save(str(DOCS / "gestos.png"))


def screens() -> None:
    """O anel e a troca de janelas, sobre uma área de trabalho inventada."""
    window = StageWindow(QApplication.primaryScreen())
    apps = [Option(f"app:{n}", n) for n in ("Navegador", "Música", "Editor", "Notas", "Arquivos")]
    names = ("Navegador", "Relatório", "Música", "Editor", "Arquivos")
    windows = tuple(Option(f"win:{i}", n, window=i + 1) for i, n in enumerate(names))
    views = {
        "anel": StageView("ring", "", (0.5, 0.5), menus.main_menu(apps, True), 1, (0.55, -0.55)),
        "giro": StageView(
            "dial", "Volume", (0.5, 0.45), dial.KNOBS, 0, progress=0.61, reading="61%"
        ),
        "janelas": StageView("grid", "Janelas", (0.5, 0.5), windows, 1, boxes=cards(5)),
    }
    width, height = 1440, 810
    for name, view in views.items():
        image = QImage(width, height, QImage.Format.Format_RGB32)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shade = QLinearGradient(0, 0, width, height)
        shade.setColorAt(0, QColor("#24465c"))
        shade.setColorAt(1, QColor("#101c2b"))
        painter.fillRect(0, 0, width, height, shade)
        painter.setPen(Qt.PenStyle.NoPen)
        for x, y, w, h, tone in ((90, 75, 840, 600, "#eef2f5"), (645, 180, 705, 540, "#1d2733")):
            painter.setBrush(QColor(tone))
            painter.drawRoundedRect(QRectF(x, y, w, h), 8, 8)
            painter.setBrush(QColor("#8fa3b0"))
            for line in range(6):
                painter.setOpacity(0.35)
                painter.drawRoundedRect(QRectF(x + 26, y + 50 + line * 34, w * 0.6, 9), 4, 4)
                painter.setOpacity(1)
        window.set_view(view)
        window.resize(width, height)
        for index in range(len(names)):
            window.set_thumb(index + 1, mini(index))
        window.render(painter, QPoint(0, 0), window.rect(), QWidget.RenderFlag.DrawChildren)
        painter.end()
        image.save(str(DOCS / f"{name}.png"))
    window.close()


def panel() -> None:
    timer, bell = Row("timer", "Timer", "09:41"), Row("bell", "Ligar para a Ana", "15:30")
    rows = (timer, bell, Row("play", "Nome da música", "Banda"), Row("battery", "80%", "na tomada"))
    window = CardWindow(QApplication.primaryScreen(), lambda: Card("14:10", "terça", rows))
    window.show_notice(Notice())
    image, painter = canvas(window.width(), window.height())
    window.render(painter, QPoint(0, 0), window.rect(), QWidget.RenderFlag(0))
    painter.end()
    image.save(str(DOCS / "painel.png"))
    window.close()


def keyboard() -> None:
    keys = AirKeyboard()
    for letter in "voc":
        keys.press(next(i for i, o in enumerate(keys.options) if o.label == letter), 0.0)
    held = next(i for i, o in enumerate(keys.options) if o.label == "e")
    view = StageView("keys", options=keys.options, boxes=keys.boxes, selected=held, reading="voc")
    window = StageWindow(QApplication.primaryScreen())
    window.resize(1500, 780)
    window._view = view
    image, painter = canvas(1130, 480)
    back(painter, 1130, 480)
    window.render(painter, QPoint(-185, -310), window.rect(), QWidget.RenderFlag.DrawChildren)
    painter.end()
    image.save(str(DOCS / "teclado.png"))


def cards_page() -> None:
    page = GesturesPage(Config())
    page.setStyleSheet(theme.style())
    page.resize(1090, 640)
    image, painter = canvas(1130, 680)
    back(painter, 1130, 680)
    page.render(painter, QPoint(20, 20), page.rect(), QWidget.RenderFlag.DrawChildren)
    painter.end()
    image.save(str(DOCS / "meus-gestos.png"))


def ring_page() -> None:
    mine = Mine()
    mine.add_macro("Bom dia", ("key:ctrl+t",))
    mine.set_slot("actions", 4, "macro:1")
    mine.set_slot("actions", 1, "key:win+shift+s")
    page = RingPage(mine)
    page.setStyleSheet(theme.style())
    page.show_menu("actions")
    page.canvas.choose(4)
    page.resize(900, 500)
    image, painter = canvas(940, 540)
    back(painter, 940, 540)
    page.render(painter, QPoint(20, 20), page.rect(), QWidget.RenderFlag.DrawChildren)
    painter.end()
    image.save(str(DOCS / "personalizar.png"))


def scenes() -> None:
    """A central, as janelas no espaço e o visualizador, com conteúdo inventado."""
    window = StageWindow(QApplication.primaryScreen())
    names = ("Projeto", "Vídeo", "Relatório", "Músicas", "Arquivos", "Notas")
    windows = [Option(f"win:{i}", n, window=i + 1) for i, n in enumerate(names)]
    tray = [Option("tray:1", "Endereço do cliente", "text"), Option("tray:2", "Papel", "image")]
    rows = (
        Row("timer", "Timer", "04:12"),
        Row("bell", "Ligar para a Ana", "15:30"),
        Row("play", "Noite azul", "Banda de Teste"),
    )
    card = Card("14:32", "quinta, 12 de março", rows)
    window.scenes.hub = lambda: HubInfo(card, Load(0.18, 0.46, 0.63))
    levels = {"volume": 0.61, "brightness": 0.8}
    hub = Hub(lambda: windows, lambda: tray, levels.get, lambda name, value: None)
    hub.take(MoveTo(0.27, 0.25), 0.0)
    width, height = 1440, 810
    space = Space(windows, cards(len(windows)), width / height)
    for step in range(40):
        x, y = 0.17 - step * 0.0022, 0.37 + step * 0.004
        command = MoveTo(x, y) if step else ButtonDown(x, y)
        space.take(command, step * 0.05)
    space.take(ReleaseAll(), 2.0)
    space.let_go()
    space.take(MoveTo(0.61, 0.38), 2.0)
    space.take(Zoom(2.0, -11.0), 2.0)
    model = reactor()
    window.scenes.model = model
    viewer = Viewer(lambda: Model(model.name, model.parts), width / height)
    viewer.step(0.0)
    viewer.take(Resize(1.75, 1.0), 0.0)
    for step in range(1, 40):
        viewer.step(step * 0.1)
    window.resize(width, height)
    for name, scene in (("central", hub), ("espaco", space), ("visualizador", viewer)):
        window.set_view(scene.view)
        for index in range(len(windows)):
            window.set_thumb(index + 1, mini(index))
        for _ in range(40):
            time.sleep(0.01)
            window.scenes.follow(scene.view)
        image = QImage(width, height, QImage.Format.Format_RGB32)
        image.fill(QColor("#24465c"))
        painter = QPainter(image)
        window.render(painter, QPoint(0, 0), window.rect(), QWidget.RenderFlag.DrawChildren)
        painter.end()
        image.save(str(DOCS / f"{name}.png"))
    window.close()


def objects() -> None:
    page = np.full((400, 300, 3), 246, np.uint8)
    for line in range(8):
        page[50 + line * 38 : 58 + line * 38, 36 : 200 + (line * 53) % 70] = 70
    tray = Tray()
    tray.add(text_item("https://github.com/alexzjss/airken"))
    tray.add(files_item(["Relatório.docx"]))
    tray.add(image_item(png(page), "Papel"))
    tray.add(text_item("Reunião na quinta, 15h"))
    window = TrayWindow(QApplication.primaryScreen())
    window.show_items(tray.items, tray.items[0])
    image, painter = canvas(window.width(), window.height())
    window.render(painter, QPoint(0, 0), window.rect(), QWidget.RenderFlag(0))
    painter.end()
    image.save(str(DOCS / "bandeja.png"))
    window.close()


def mini(index: int) -> QImage:
    image = QImage(480, 300, QImage.Format.Format_RGB32)
    light = index % 2 == 0
    image.fill(QColor("#eef2f5" if light else "#1b2530"))
    painter = QPainter(image)
    painter.fillRect(0, 0, 480, 34, QColor("#d3dce3" if light else "#111a23"))
    for line in range(6):
        long = 180 + (line * 97 + index * 61) % 220
        painter.fillRect(32, 66 + line * 34, long, 12, QColor("#a9b8c3" if light else "#3b5060"))
    painter.end()
    return image


def main() -> None:
    app = QApplication(sys.argv)
    np.random.seed(0)
    DOCS.mkdir(exist_ok=True)
    tile(512).save(str(DOCS / "icon.png"))
    # O celular recorta os próprios cantos: aqui o azulejo vai até a borda
    for size, name in ((180, "icon.png"), (512, "icon-512.png")):
        tile(size, round_corners=False).convertToFormat(QImage.Format.Format_RGB888).save(
            str(WEB / name)
        )
    banner()
    gestures()
    screens()
    scenes()
    panel()
    objects()
    cards_page()
    ring_page()
    keyboard()
    del app


if __name__ == "__main__":
    main()
