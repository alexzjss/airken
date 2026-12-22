"""Os elementos clicáveis da tela inteira, para saltar de um a outro.

Custa bem mais que olhar em volta do cursor, então roda numa thread própria, poucas vezes por
segundo, e desiste de perguntar a um programa que demora: dali em diante, o que há na janela é
reconhecido pela imagem.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from airken.config import DesktopConfig
from airken.desktop.api import Monitor, Rect
from airken.desktop.picture import find_boxes
from airken.desktop.targets import AppTimeout, Found, Reader, _clip, normalise, select
from airken.types import TargetSet

log = logging.getLogger(__name__)

GRID = (24, 14)  # pontos usados para descobrir quais janelas estão à vista
SLOW = 0.25  # s; uma leitura que passa disto trava quem está sendo lido
RETRY, RETRY_MAX = 8.0, 120.0
FEW = 3  # com menos que isto informado, a imagem completa
MAX_ITEMS = 240
SEEN = "seen"  # tipo do que só se vê na imagem
REST = 0.10

HALO = 46  # px a 96 dpi em volta do cursor, onde a imagem mostraria o nosso próprio desenho

Capture = Callable[[Rect], np.ndarray | None]
Cursor = Callable[[], tuple[int, int] | None]


@dataclass(slots=True)
class _Pace:
    retry_at: float = -math.inf
    wait: float = RETRY
    seen: float = 0.0


class WideFinder:
    def __init__(
        self,
        reader: Reader,
        capture: Capture,
        clock: Callable[[], float] = time.perf_counter,
        cursor: Cursor = lambda: None,
    ) -> None:
        self._reader = reader
        self._capture = capture
        self._clock = clock
        self._cursor = cursor
        self._paces: dict[int, _Pace] = {}
        self.told = self.pictured = 0  # para diagnóstico: informados e vistos na imagem

    def find(self, screen: Rect) -> list[Found]:
        self.told = self.pictured = 0
        found: list[Found] = []
        for hwnd in self._windows(screen):
            info = self._reader.window(hwnd)
            if info is None:
                continue
            area = _clip(info.rect, screen)
            if area.width <= 0 or area.height <= 0:
                continue
            middle = (area.left + area.right) // 2, (area.top + area.bottom) // 2
            items = select(self._ask(hwnd), area, *middle, math.inf)[:MAX_ITEMS]
            items = [item for item in items if self._visible(hwnd, item)]
            self.told += len(items)
            if len(items) < FEW:
                seen = [i for i in self._look(area, info.dpi / 96) if self._visible(hwnd, i)]
                self.pictured += len(seen)
                items += seen
            found += items
        found.sort(key=lambda item: (item.rect.top // 24, item.rect.left))
        return found[:MAX_ITEMS]

    def _windows(self, screen: Rect) -> list[int]:
        columns, rows = GRID
        hwnds: dict[int, None] = {}
        for row in range(rows):
            for column in range(columns):
                x = screen.left + (2 * column + 1) * screen.width // (2 * columns)
                # A última fileira rente à base: a barra de tarefas é estreita
                y = screen.top + (2 * row + 1) * screen.height // (2 * rows)
                y = screen.bottom - 12 if row == rows - 1 else y
                if hwnd := self._reader.hwnd_at(x, y):
                    hwnds[hwnd] = None
        now = self._clock()
        self._paces = {h: p for h, p in self._paces.items() if h in hwnds or now - p.seen < 60}
        return list(hwnds)

    def _ask(self, hwnd: int) -> list[Found]:
        now = self._clock()
        pace = self._paces.setdefault(hwnd, _Pace())
        pace.seen = now
        if now < pace.retry_at:
            return []
        try:
            items = self._reader.scan(hwnd)
            slow = self._clock() - now > SLOW
        except AppTimeout:
            items, slow = [], True
        if slow:
            pace.retry_at = self._clock() + pace.wait
            pace.wait = min(pace.wait * 2, RETRY_MAX)
        else:
            pace.wait = RETRY
        return items

    def _look(self, area: Rect, scale: float) -> list[Found]:
        image = self._capture(area)
        if image is None:
            return []
        found = (rect.moved(area.left, area.top) for rect in find_boxes(image, scale))
        cursor, halo = self._cursor(), HALO * scale
        return [
            Found(rect, SEEN)
            for rect in found
            if cursor is None
            or not (
                rect.left - halo < cursor[0] < rect.right + halo
                and rect.top - halo < cursor[1] < rect.bottom + halo
            )
        ]

    def _visible(self, hwnd: int, item: Found) -> bool:
        rect = item.rect
        x, y = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        return self._reader.hwnd_at(x, y) == hwnd


class WideSource:
    """A thread que atende ``look_everywhere``."""

    def __init__(
        self,
        config: DesktopConfig,
        reader: Callable[[], Reader],
        capture: Capture,
        monitors: Callable[[], list[Monitor]],
        cursor: Cursor = lambda: None,
    ) -> None:
        self._config = config
        self._make_reader = reader
        self._capture = capture
        self._monitors = monitors
        self._cursor = cursor
        self._wanted = threading.Event()
        self._closed = False
        self._latest = TargetSet()
        self.read_ms = 0.0
        self.told = self.pictured = 0
        self._thread = threading.Thread(target=self._run, name="airken-wide", daemon=True)
        self._thread.start()

    def look(self) -> None:
        self._wanted.set()

    def latest(self) -> TargetSet:
        return self._latest

    def close(self) -> None:
        self._closed = True
        self._wanted.set()
        self._thread.join(timeout=1.0)

    def _run(self) -> None:
        try:
            reader = self._make_reader()
        except Exception:
            log.warning("Sem a leitura da tela inteira", exc_info=True)
            return
        finder = WideFinder(reader, self._capture, cursor=self._cursor)
        warned = False
        try:
            while True:
                self._wanted.wait()
                self._wanted.clear()
                if self._closed:
                    return
                start = time.perf_counter()
                try:
                    self._latest = self._read(finder)
                except Exception:
                    if not warned:
                        log.exception("Falha ao ler a tela inteira")
                    warned = True
                elapsed = time.perf_counter() - start
                self.read_ms = elapsed * 1000
                self.told, self.pictured = finder.told, finder.pictured
                time.sleep(max(REST, elapsed))
        finally:
            reader.close()

    def _read(self, finder: WideFinder) -> TargetSet:
        # O instante é o do começo: o que mudou durante a leitura pode ter escapado dela
        start = time.perf_counter()
        monitors = self._monitors()
        if not monitors:
            return TargetSet(start)
        index = self._config.monitor
        screen = monitors[index if 0 <= index < len(monitors) else 0].rect
        return TargetSet(start, tuple(normalise(item, screen) for item in finder.find(screen)))
