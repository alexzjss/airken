"""O que ocupa a tela toda: a central, as janelas no espaço e o visualizador 3D."""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt
from PySide6.QtGui import (
    QImage,
    QImageReader,
    QPainter,
    QPainterPath,
    QPixmap,
    QPolygonF,
    QTransform,
)

from airken.companion import Card, Row
from airken.desktop.machine import Load
from airken.objects.solid import Solid, project
from airken.stage.album import CARD as CENTRE
from airken.stage.hub import AREAS, LEVELS, track
from airken.stage.space import CARD
from airken.types import Option, StageView, Target

from . import holo, icons, theme

EASE = 0.06  # s: os cartões e o objeto chegam suaves aonde o gesto mandou
NEAR = 0.0008
PHOTO = 1100  # px do maior lado
GRID = 0.5  # o objeto é calculado nesta fração da tela; ampliado, o brilho fica macio


@dataclass(frozen=True, slots=True)
class HubInfo:
    card: Card = Card("", "")
    load: Load = Load()


class Glide:
    """Aproxima números do que foi pedido, um por chave. Novas chaves nascem onde se mandar."""

    def __init__(self, clock: Callable[[], float] = time.perf_counter) -> None:
        self._clock = clock
        self._now: dict[object, tuple[float, ...]] = {}
        self._t = clock()

    def step(self, goal: dict, born: Callable[[tuple], tuple] = lambda pose: pose) -> bool:
        """Verdadeiro enquanto ainda falta chegar."""
        now = self._clock()
        near = 1 - math.exp(-min(now - self._t, 0.1) / EASE) if theme.MOTION != "none" else 1.0
        self._t = now
        moving = False
        fresh = {}
        for key, pose in goal.items():
            here = self._now.get(key) or born(pose)
            there = tuple(a + (b - a) * near for a, b in zip(here, pose, strict=True))
            if all(abs(a - b) < NEAR for a, b in zip(there, pose, strict=True)):
                there = pose
            else:
                moving = True
            fresh[key] = there
        self._now = fresh
        return moving

    def __getitem__(self, key: object) -> tuple[float, ...]:
        return self._now[key]

    def __contains__(self, key: object) -> bool:
        return key in self._now


class Scenes:
    """Pinta para o ``StageWindow``, que empresta tamanho, ícones e miniaturas."""

    def __init__(self, icon: Callable, thumbs: dict[int, QPixmap]) -> None:
        self._icon, self._thumbs = icon, thumbs
        self.hub: Callable[[], HubInfo] = HubInfo
        self.model: Solid | QImage | None = None
        self._photos: dict[str, QPixmap | None] = {}
        self._glide = Glide()
        self._kind = ""
        self._drawn: tuple[tuple, QImage] | None = None

    def follow(self, view: StageView) -> bool:
        """Um passo da animação; falso quando tudo chegou."""
        if view.kind != self._kind:
            self._kind, self._glide, self._drawn = view.kind, Glide(), None
            self._photos.clear()
        if view.kind == "space":
            goal = {o.window: p for o, p in zip(view.options, view.poses, strict=True)}
            return self._glide.step(goal, lambda p: (0.5, 0.5, 0.3, p[3]))
        if view.kind == "model":
            yaw, pitch, size, opened = view.poses[0]
            if 0 in self._glide:  # dar a volta não pode passar pelo caminho longo
                yaw += 360 * round((self._glide[0][0] - yaw) / 360)
            return self._glide.step({0: (yaw, pitch, size, opened)})
        return False

    def paint(self, painter: QPainter, view: StageView, area: QRectF) -> None:
        alpha = theme.glass(205 if view.kind == "space" else 236)
        painter.fillRect(area, theme.color(theme.BG, alpha))
        getattr(self, f"_{view.kind}")(painter, view, area)

    # --- janelas no espaço ---

    def _space(self, painter: QPainter, view: StageView, area: QRectF) -> None:
        _floor(painter, area)
        for box in view.boxes:
            rect = _box(box, area).adjusted(10, 10, -10, -10)
            painter.setPen(holo.pen(theme.ACCENT, 1.4, 150))
            painter.setBrush(theme.color(theme.ACCENT, 34))
            painter.drawRoundedRect(rect, 16, 16)
            holo.write(painter, QRectF(rect.left(), rect.bottom() - 60, rect.width(), 30),
                       view.title, 18)  # fmt: skip
        if not view.options:
            holo.write(painter, area, view.title, 20, theme.MUTED)
        for index, option in enumerate(view.options):
            if option.window not in self._glide:
                continue
            x, y, scale, turn = self._glide[option.window]
            self._window(painter, option, area, (x, y), scale, turn, index == view.selected)
        _help(painter, area, "Pinça pega · jogue para um lado, para cima ou para baixo · "
              "solte sobre outra para empilhar · mão fechada sai")  # fmt: skip

    def _window(self, painter, option: Option, area, at, scale, turn, on: bool) -> None:
        width, height = CARD[0] * area.width(), CARD[1] * area.height()
        painter.save()
        painter.translate(at[0] * area.width(), at[1] * area.height())
        painter.rotate(turn)
        painter.scale(scale, scale)
        rect = QRectF(-width / 2, -height / 2, width, height)
        if on:
            holo.glow(painter, QPointF(0, 0), width * 0.7, theme.ACCENT, 80)
        self._picture(painter, option, rect, on)
        painter.restore()

    def _picture(self, painter, option: Option, rect: QRectF, on: bool) -> None:
        holo.glass(painter, rect, radius=12, alpha=248, on=on)
        room = rect.adjusted(8, 8, -8, -34)
        picture = self._thumbs.get(option.window)
        if picture is not None and not picture.isNull():
            ratio = min(room.width() / picture.width(), room.height() / picture.height())
            place = QRectF(0, 0, picture.width() * ratio, picture.height() * ratio)
            place.moveCenter(room.center())
            painter.setOpacity(1.0 if on else 0.8)
            painter.drawPixmap(place, picture, QRectF(picture.rect()))
            painter.setOpacity(1.0)
        else:
            side = min(room.height() * 0.6, 56)
            icon = QRectF(0, 0, side, side)
            icon.moveCenter(room.center())
            self._icon(painter, option, icon, on)
        name = QRectF(rect.left() + 12, rect.bottom() - 30, rect.width() - 24, 24)
        holo.write(painter, name, option.label, 13, theme.TEXT if on else theme.MUTED)

    # --- arquivos ---

    def _album(self, painter: QPainter, view: StageView, area: QRectF) -> None:
        _floor(painter, area)
        *names, where, done = view.reading.split("|")
        for box, name in zip(view.boxes, names, strict=True):
            rect, on = _box(box, area).adjusted(14, 10, -14, -10), box.kind == where
            holo.glass(painter, rect, radius=18, alpha=200, on=on)
            holo.write(painter, rect.adjusted(6, 0, -6, 0), name, 18 if on else 15,
                       theme.TEXT if on else theme.MUTED)  # fmt: skip
        top = QRectF(area.left(), area.top() + 26, area.width(), 34)
        holo.write(painter, top, view.title, 20)
        help_ = "Varra para folhear · puxe ou toque para abrir · jogue para separar"
        if int(done):
            many = "arquivo separado" if done == "1" else "arquivos separados"
            help_ = f"{done} {many} · balance a mão para desfazer · mão fechada confirma e sai"
        holo.write(painter, top.translated(0, 32), help_, 14, theme.MUTED)
        dx, dy = view.poses[0][0] * area.width(), view.poses[0][1] * area.height()
        main = _box(CENTRE, area)
        for index, option in sorted(
            enumerate(view.options), key=lambda pair: pair[0] == view.selected
        ):
            if index == view.selected:
                # Longe do centro encolhe, para não tapar o destino
                small = 1 - 0.62 * min(math.hypot(view.poses[0][0], view.poses[0][1]) / 0.32, 1.0)
                rect = QRectF(0, 0, main.width() * small, main.height() * small)
                rect.moveCenter(main.center() + QPointF(dx, dy))
            else:  # as vizinhas espiam por trás
                rect = main.adjusted(*(main.width() * 0.2 * s for s in (1, 0.4, -1, -0.4)))
                rect.translate((index - view.selected) * main.width() * 0.48, 0)
            painter.setOpacity(1.0 if index == view.selected else 0.45)
            self._file(painter, option, rect, index == view.selected)
        painter.setOpacity(1.0)

    def _file(self, painter: QPainter, option: Option, rect: QRectF, on: bool) -> None:
        holo.glass(painter, rect, radius=16, alpha=250, on=on)
        room = rect.adjusted(14, 14, -14, -52)
        picture = self._photo_of(option.path)
        if picture is not None:
            size = QSizeF(picture.size()).scaled(room.size(), Qt.AspectRatioMode.KeepAspectRatio)
            place = QRectF(QPointF(), size)
            place.moveCenter(room.center())
            painter.drawPixmap(place, picture, QRectF(picture.rect()))
        else:
            side = min(room.height() * 0.4, 96)
            icon = QRectF(0, 0, side, side)
            icon.moveCenter(room.center())
            self._icon(painter, Option(option.id, option.label, "file"), icon, on)
        name = QRectF(rect.left() + 14, rect.bottom() - 44, rect.width() - 28, 34)
        holo.write(painter, name, option.label, 15)

    def _photo_of(self, path: str) -> QPixmap | None:
        """A imagem reduzida, ou ``None``. Só as últimas ficam na memória."""
        if path not in self._photos:
            reader = QImageReader(path)
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                room = QSize(PHOTO, PHOTO)
                if size.width() > PHOTO or size.height() > PHOTO:
                    reader.setScaledSize(size.scaled(room, Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read() if size.isValid() else QImage()
            if len(self._photos) >= 6:
                self._photos.pop(next(iter(self._photos)))
            self._photos[path] = None if image.isNull() else QPixmap.fromImage(image)
        return self._photos[path]

    # --- visualizador ---

    def _model(self, painter: QPainter, view: StageView, area: QRectF) -> None:
        _floor(painter, area)
        if 0 in self._glide and self.model is not None:
            pose = self._glide[0]
            if isinstance(self.model, QImage):
                self._photo(painter, pose, area)
            else:
                self._cloud(painter, pose, area)
        top = QRectF(area.left(), area.top() + 34, area.width(), 34)
        holo.write(painter, top, view.title, 22)
        holo.write(painter, top.translated(0, 32), view.reading, 14, theme.MUTED)
        for index, (option, box) in enumerate(zip(view.options, view.boxes, strict=True)):
            _button(painter, option, _box(box, area), index == view.selected)
        hint = "Pinça gira · duas pinças aproximam"
        if view.reading:
            hint += " · dois punhos desmontam"
        _help(painter, area, hint, 0.865)

    def _cloud(self, painter: QPainter, pose, area: QRectF) -> None:
        width, height = round(area.width() * GRID), round(area.height() * GRID)
        key = (id(self.model), pose, width, height)
        if self._drawn is None or self._drawn[0] != key:
            light = project(self.model, *pose, width, height)
            tint = np.array(theme.color(theme.ACCENT).getRgb()[2::-1], np.float32) / 255  # BGR
            pixels = np.empty((height, width, 4), np.uint8)
            strong = light.astype(np.float32)[..., None]
            # As quinas vão a quase branco; o resto fica na cor
            white = np.clip((strong - 170) / 85, 0, 1) * 0.6
            pixels[..., :3] = strong * (tint + (1 - tint) * white)
            pixels[..., 3] = light
            image = QImage(
                pixels.data, width, height, 4 * width, QImage.Format.Format_ARGB32_Premultiplied
            )
            self._drawn = key, image.copy()
        painter.drawImage(area, self._drawn[1])

    def _photo(self, painter: QPainter, pose, area: QRectF) -> None:
        yaw, pitch, size, _ = pose
        width, height = self.model.width(), self.model.height()
        reach = 0.38 * min(area.width() / max(width, 1), area.height() / max(height, 1)) * size
        a, b = math.radians(yaw), math.radians(pitch)
        far = 2.6 * max(width, height)
        corners = []
        for x, y in ((-width, -height), (width, -height), (width, height), (-width, height)):
            across, depth = x * math.cos(a), x * math.sin(a)
            down = y * math.cos(b) - depth * math.sin(b)
            depth = y * math.sin(b) + depth * math.cos(b)
            near = far / (far + depth)
            corners.append(area.center() + QPointF(across, down) * reach * near)
        flat = QPolygonF([QPointF(0, 0), QPointF(width, 0), QPointF(width, height),
                          QPointF(0, height)])  # fmt: skip
        shape = QTransform()
        if QTransform.quadToQuad(flat, QPolygonF(corners), shape):
            painter.save()
            painter.setTransform(shape, True)
            painter.drawImage(0, 0, self.model)
            painter.restore()
        path = QPainterPath()
        path.addPolygon(QPolygonF([*corners, corners[0]]))
        holo.stroke(painter, lambda: painter.drawPath(path), theme.ACCENT, 1.6, 200)

    # --- central ---

    def _hub(self, painter: QPainter, view: StageView, area: QRectF) -> None:
        info = self.hub()
        for name, title in (("windows", "JANELAS"), ("music", "TOCANDO"), ("levels", ""),
                            ("reminders", "LEMBRETES"), ("machine", "ESTE PC"),
                            ("tray", "BANDEJA")):  # fmt: skip
            rect = _box(AREAS[name], area)
            holo.glass(painter, rect, radius=16, alpha=190)
            holo.write(painter, QRectF(rect.left() + 18, rect.top() + 12, rect.width() - 36, 20),
                       title, 12, theme.MUTED, left=True, spacing=1.6)  # fmt: skip
        clock = _box(AREAS["clock"], area)
        holo.write(painter, clock.adjusted(0, 0, 0, -clock.height() * 0.32), info.card.clock,
                   clock.height() * 0.5, number=True)  # fmt: skip
        holo.write(painter, clock.adjusted(0, clock.height() * 0.62, 0, 0), info.card.date, 16,
                   theme.MUTED)  # fmt: skip
        self._rows(painter, info, area)
        self._machine(painter, info.load, _box(AREAS["machine"], area))
        for index, (option, box) in enumerate(zip(view.options, view.boxes, strict=True)):
            rect, on = _box(box, area), index == view.selected
            kind = option.id.partition(":")[0]
            if kind == "win":
                self._picture(painter, option, rect, on)
            elif kind == "level":
                self._level(painter, option, box, area, view, on)
            elif kind == "tray":
                _row(painter, rect, option.glyph, option.label, "", on)
            else:
                _button(painter, option, rect, on, wide=kind != "key")
        kinds = {option.id.partition(":")[0] for option in view.options}
        for kind, name, text in (("win", "windows", "Nenhuma janela aberta"),
                                 ("tray", "tray", "Nada na bandeja")):  # fmt: skip
            if kind not in kinds:
                holo.write(painter, _box(AREAS[name], area), text, 14, theme.MUTED)

    def _rows(self, painter: QPainter, info: HubInfo, area: QRectF) -> None:
        music = [row for row in info.card.rows if row.icon in ("play", "pause")]
        rest = [row for row in info.card.rows if row.icon in ("bell", "timer")]
        box = _box(AREAS["music"], area)
        row = music[0] if music else Row("play", "Nada tocando")
        line = QRectF(box.left() + 18, box.top() + box.height() * 0.2, box.width() - 36, 28)
        holo.write(painter, line, row.text, 18, theme.TEXT if music else theme.MUTED)
        holo.write(painter, line.translated(0, 26), row.detail, 14, theme.MUTED)
        box = _box(AREAS["reminders"], area)
        if not rest:
            holo.write(painter, box, "Nenhum lembrete", 14, theme.MUTED)
        height = (box.height() - 44) / 3
        for n, row in enumerate(rest[:3]):
            place = QRectF(box.left() + 10, box.top() + 38 + n * height, box.width() - 20, height)
            _row(painter, place, row.icon, row.text, row.detail, False)

    def _machine(self, painter: QPainter, load: Load, box: QRectF) -> None:
        # Largura igual para os três, mesmo sem leitura: nada pula quando ela chega
        for n, (name, value) in enumerate((("Processador", load.cpu), ("Memória", load.memory),
                                           ("Disco", load.disk))):  # fmt: skip
            width = box.width() / 3
            radius = min(width * 0.32, (box.height() - 70) / 2)
            center = QPointF(box.left() + (n + 0.5) * width, box.top() + 36 + radius)
            holo.arc(painter, radius, 225, -270, theme.LINE, 4, center=center)
            if value is not None:
                tone = theme.WARN if value >= 0.9 else theme.ACCENT
                holo.arc(painter, radius, 225, -270 * value, tone, 4, center=center)
            text = "–" if value is None else f"{value:.0%}"
            middle = QRectF(center.x() - radius, center.y() - 16, 2 * radius, 32)
            holo.write(painter, middle, text, max(radius * 0.46, 13), number=True)
            under = QRectF(center.x() - width / 2, center.y() + radius, width, 22)
            holo.write(painter, under, name, 13, theme.MUTED)

    def _level(self, painter, option: Option, box: Target, area, view: StageView, on) -> None:
        value = view.poses[LEVELS.index(option)][0]
        rect = _box(box, area)
        left, width = track(box)
        bar = QRectF(left * area.width(), rect.center().y() - 5, width * area.width(), 10)
        tone = theme.MUTED if value < 0 else theme.ACCENT if on else theme.TEXT
        side = 22
        icon = QRectF(bar.left() - 34, rect.center().y() - side / 2, side, side)
        icons.paint(painter, option.glyph, icon, tone)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.BORDER))
        painter.drawRoundedRect(bar, 5, 5)
        text = "–"
        if value >= 0:
            text = f"{value:.0%}"
            filled = QRectF(bar.left(), bar.top(), max(bar.width() * value, 10), 10)
            painter.setBrush(theme.color(theme.ACCENT))
            painter.drawRoundedRect(filled, 5, 5)
            tip = QPointF(filled.right() - 5, filled.center().y())
            if on:
                holo.glow(painter, tip, 24, theme.ACCENT, 150)
            painter.setBrush(theme.color(theme.TEXT))
            painter.drawEllipse(tip, 8, 8)
        number = QRectF(bar.right() + 8, rect.top(), rect.right() - bar.right() - 8, rect.height())
        holo.write(painter, number, text, 15, tone, number=True)


def _box(box: Target, area: QRectF) -> QRectF:
    return QRectF(area.left() + box.x0 * area.width(), area.top() + box.y0 * area.height(),
                  (box.x1 - box.x0) * area.width(), (box.y1 - box.y0) * area.height())  # fmt: skip


def _button(painter: QPainter, option: Option, rect: QRectF, on: bool, wide: bool = True) -> None:
    if on:
        holo.glow(painter, rect.center(), rect.height(), theme.ACCENT, 90)
    painter.setPen(holo.pen(theme.ACCENT if on else theme.BORDER, 2 if on else 1))
    painter.setBrush(theme.color(theme.PRESSED if on else theme.RAISED, 240))
    painter.drawRoundedRect(rect, 12, 12)
    tone, side = theme.ACCENT if on else theme.TEXT, min(rect.height() * 0.42, 28)
    icon = QRectF(rect.center().x() - side / 2, rect.center().y() - side / 2, side, side)
    if wide:
        icon.moveLeft(rect.left() + 18)
        name = QRectF(icon.right() + 10, rect.top(), rect.right() - icon.right() - 20,
                      rect.height())  # fmt: skip
        holo.write(painter, name, option.label, 15, tone, left=True)
    icons.paint(painter, option.glyph, icon, tone)


def _row(painter, rect: QRectF, glyph: str, text: str, detail: str, on: bool) -> None:
    if on:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.color(theme.ACCENT, 40))
        painter.drawRoundedRect(rect, 8, 8)
    tone = theme.ACCENT if on else theme.TEXT
    icon = QRectF(rect.left() + 8, rect.center().y() - 10, 20, 20)
    icons.paint(painter, glyph, icon, tone)
    room = rect.width() * (0.62 if detail else 1.0) - 44
    holo.write(painter, QRectF(icon.right() + 10, rect.top(), room, rect.height()), text, 15, tone,
               left=True)  # fmt: skip
    if detail:
        end = QRectF(rect.right() - rect.width() * 0.32, rect.top(), rect.width() * 0.3,
                     rect.height())  # fmt: skip
        holo.write(painter, end, detail, 14, theme.MUTED)


def _floor(painter: QPainter, area: QRectF) -> None:
    """Linhas em fuga embaixo: dão fundo à cena sem disputar atenção."""
    horizon, bottom = area.top() + area.height() * 0.70, area.bottom()
    middle = area.center().x()
    for n in range(1, 8):
        y = horizon + (bottom - horizon) * (n / 7) ** 2
        painter.setPen(holo.pen(theme.ACCENT, 1, 8 + 5 * n))
        painter.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
    painter.setPen(holo.pen(theme.ACCENT, 1, 22))
    for n in range(-9, 10):
        painter.drawLine(QPointF(middle + n * area.width() * 0.045, horizon),
                         QPointF(middle + n * area.width() * 0.16, bottom))  # fmt: skip


def _help(painter: QPainter, area: QRectF, text: str, y: float = 0.955) -> None:
    line = QRectF(area.left(), area.top() + area.height() * y, area.width(), 26)
    holo.write(painter, line, text, 14, theme.MUTED)
