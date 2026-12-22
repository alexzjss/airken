"""Descobre os elementos clicáveis em volta do cursor pela acessibilidade do Windows (UIA).

Privacidade: aqui só se leem geometria, tipo e estado dos elementos. Nomes, valores e textos nunca
são pedidos ao Windows, nem para diagnóstico.

Duas estratégias, por janela:

- ``scan``: uma única busca na janela inteira. Rápida em programas nativos, com até centenas
  de elementos.
- ``probe``: pergunta o que há em alguns pontos de uma grade em volta do cursor. Navegadores
  sempre usam esta: varrer uma página enorme travaria a interface deles por centenas de ms. Uma
  janela que se mostra lenta em ``scan`` também passa para ela.
"""

from __future__ import annotations

import logging
import math
import sys
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any, NamedTuple, Protocol

from airken.config import DesktopConfig
from airken.desktop.api import Monitor, Rect
from airken.types import Target, TargetSet

log = logging.getLogger(__name__)

MIN_PX = 6
MAX_AREA = 0.15  # fração do monitor; acima disso é um contêiner, não um alvo
MAX_TARGETS = 64
SAME_CLICK = 0.4  # um filho que ocupa mais que isto do pai representa os dois
# Ganham "clicável" por ter um ouvinte de clique; quase sempre só embrulham os alvos de verdade
WRAPPERS = frozenset({"group", "custom", "image"})

BUDGET = 0.060  # tempo de leitura por ciclo
SCAN_LIMIT = 0.080  # busca mais lenta que isto condena a janela a ``probe``
SCAN_TTL = 0.6
PROBE_TTL = 0.8
# Grade a 96 dpi. Linhas mais juntas que colunas: um link de texto é largo, mas baixo
PROBE_ROW, PROBE_COLUMN = 16, 40
MAX_PROBES = 80
REST = 0.030  # pausa mínima entre ciclos
BACKOFF, BACKOFF_MAX = 1.0, 16.0
START_WAIT = 3.0  # na primeira execução o comtypes gera os módulos da UIA

BROWSER_CLASSES = ("Chrome_", "Mozilla")  # Chrome, Edge, Electron; Firefox, Zen


class Found(NamedTuple):
    rect: Rect  # px físicos
    kind: str


class Window(NamedTuple):
    hwnd: int
    class_name: str
    rect: Rect
    dpi: int


class AppTimeout(Exception):
    """O programa não respondeu no prazo."""


class Reader(Protocol):
    """Leituras cruas do sistema, sem decisões. Usado só pela thread da fonte."""

    def hwnd_at(self, x: int, y: int) -> int:
        """Janela de topo no ponto; 0 se não há, se é nossa ou se não responde."""
        ...

    def window(self, hwnd: int) -> Window | None: ...

    def scan(self, hwnd: int) -> list[Found]: ...

    def probe(self, x: int, y: int) -> Found | None:
        """O elemento no ponto, ou o ancestral clicável mais próximo dele."""
        ...

    def close(self) -> None: ...


# --- Lógica pura ---


def _clip(a: Rect, b: Rect) -> Rect:
    return Rect(
        max(a.left, b.left), max(a.top, b.top), min(a.right, b.right), min(a.bottom, b.bottom)
    )


def _area(rect: Rect) -> int:
    return rect.width * rect.height


def distance(rect: Rect, x: int, y: int) -> float:
    dx = max(rect.left - x, 0, x - rect.right + 1)
    dy = max(rect.top - y, 0, y - rect.bottom + 1)
    return math.hypot(dx, dy)


def select(found: Iterable[Found], screen: Rect, x: int, y: int, reach: float) -> list[Found]:
    """Filtra e ordena por distância ao ponto."""
    near = []
    for rect, kind in found:
        rect = _clip(rect, screen)
        if (
            rect.width >= MIN_PX
            and rect.height >= MIN_PX
            and _area(rect) <= MAX_AREA * _area(screen)
            and distance(rect, x, y) <= reach
        ):
            near.append(Found(rect, kind))
    near.sort(key=lambda item: _area(item.rect))
    kept: list[Found] = []
    for outer in near:
        # Uma aba não some por causa do "x" dela: sem a aba, o ímã puxaria para fechar
        if not any(
            outer.rect.covers(inner.rect)
            and (outer.kind in WRAPPERS or _area(inner.rect) >= SAME_CLICK * _area(outer.rect))
            for inner in kept
        ):
            kept.append(outer)
    kept.sort(key=lambda item: distance(item.rect, x, y))
    return kept


def normalise(item: Found, screen: Rect) -> Target:
    """Inverso de ``to_pixel``: as bordas são o primeiro e o último pixel do elemento."""
    width, height = max(screen.width - 1, 1), max(screen.height - 1, 1)
    rect = item.rect
    return Target(
        (rect.left - screen.left) / width,
        (rect.top - screen.top) / height,
        (rect.right - 1 - screen.left) / width,
        (rect.bottom - 1 - screen.top) / height,
        item.kind,
    )


def lattice(x: int, y: int, reach: float, scale: float) -> list[tuple[int, int]]:
    """Pontos no alcance, do centro para fora.

    A grade é fixa na tela, não no cursor, para que as leituras de um ciclo sirvam ao próximo.
    """
    fit = reach * math.sqrt(math.pi / (MAX_PROBES * PROBE_ROW * PROBE_COLUMN))
    height = round(PROBE_ROW * max(scale, fit))
    width = round(PROBE_COLUMN * max(scale, fit))
    points = []
    for row in range(math.floor((y - reach) / height), math.ceil((y + reach) / height) + 1):
        shift = width // 2 if row % 2 else 0
        for column in range(
            math.floor((x - reach) / width) - 1, math.ceil((x + reach) / width) + 1
        ):
            px, py = column * width + shift, row * height
            if (gap := math.hypot(px - x, py - y)) <= reach:
                points.append((gap, px, py))
    points.sort()
    return [(px, py) for _, px, py in points]


@dataclass(slots=True)
class _WindowState:
    info: Window
    seen: float
    probing: bool
    failures: int = 0
    retry_at: float = 0.0
    scanned_at: float = -math.inf
    scanned: list[Found] = field(default_factory=list)
    probes: dict[tuple[int, int], tuple[float, Found | None]] = field(default_factory=dict)

    def failed(self, now: float) -> None:
        self.retry_at = now + min(BACKOFF * 2**self.failures, BACKOFF_MAX)
        self.failures += 1

    def forget_old(self, now: float) -> None:
        self.probes = {k: v for k, v in self.probes.items() if now - v[0] < PROBE_TTL}

    def moved_under(self, x: int, y: int, fresh: Found | None) -> bool:
        """O que está sob o ponto desmente a memória: a página rolou ou mudou."""
        known = [f.rect for _, f in self.probes.values() if f and f.rect.contains(x, y)]
        if not known:
            return False
        return fresh is None or not min(known, key=_area).inflated(2).covers(fresh.rect)


class Finder:
    """Escolhe o que ler em cada ciclo, dentro do orçamento de tempo."""

    def __init__(self, reader: Reader, clock: Callable[[], float] = time.perf_counter) -> None:
        self._reader = reader
        self._clock = clock
        self._windows: dict[int, _WindowState] = {}
        self.strategy = ""  # do que estava sob o ponto; só para diagnóstico

    def find(self, screen: Rect, x: int, y: int, reach: float) -> list[Found]:
        start = self._clock()
        self._windows = {h: s for h, s in self._windows.items() if start - s.seen < 60}
        center = self._reader.hwnd_at(x, y)
        info = self._reader.window(center) if center else None
        self.strategy = ""
        scale = (info.dpi if info else 96) / 96

        # Pontos por janela; a que está sob o cursor vem primeiro
        groups: dict[int, list[tuple[int, int]]] = {}
        for px, py in [(x, y), *lattice(x, y, reach, scale)]:
            if screen.contains(px, py) and (hwnd := self._reader.hwnd_at(px, py)):
                groups.setdefault(hwnd, []).append((px, py))

        found: list[Found] = []
        for hwnd, points in groups.items():
            state = self._state(hwnd)
            if state is None:
                continue
            if hwnd == center:
                self.strategy = "probe" if state.probing else "scan"
            if state.retry_at > self._clock():
                continue
            try:
                if not state.probing:
                    self._scan(state)
                if state.probing:
                    self._probe(state, points, start + BUDGET, (x, y))
            except AppTimeout:
                state.failed(self._clock())
            if state.probing:
                items = {f for _, f in state.probes.values() if f}
                found += items
            else:
                items = select(state.scanned, _clip(screen, state.info.rect), x, y, reach)
                found += [f for f in items[: 2 * MAX_TARGETS] if self._visible(hwnd, f, screen)]
        return select(found, screen, x, y, reach)[:MAX_TARGETS]

    def _state(self, hwnd: int) -> _WindowState | None:
        info = self._reader.window(hwnd)
        if info is None:
            return None
        now = self._clock()
        state = self._windows.get(hwnd)
        if state is None or state.info.class_name != info.class_name:
            probing = info.class_name.startswith(BROWSER_CLASSES)
            state = self._windows[hwnd] = _WindowState(info, now, probing)
        elif state.info.rect != info.rect:
            state.scanned_at = -math.inf
            state.scanned = []
            state.probes.clear()
        state.info, state.seen = info, now
        return state

    def _scan(self, state: _WindowState) -> None:
        start = self._clock()
        if start - state.scanned_at < SCAN_TTL:
            return
        try:
            state.scanned = self._reader.scan(state.info.hwnd)
        except AppTimeout:
            state.probing = True
            raise
        now = self._clock()
        state.scanned_at = now
        state.failures = 0
        state.probing = now - start > SCAN_LIMIT

    def _probe(
        self,
        state: _WindowState,
        points: list[tuple[int, int]],
        deadline: float,
        cursor: tuple[int, int],
    ) -> None:
        state.forget_old(self._clock())
        for point in points:
            if point in state.probes and point != cursor:
                continue
            if self._clock() > deadline:
                break  # o próximo ciclo continua de onde este parou
            fresh = self._reader.probe(*point)
            if point == cursor and state.moved_under(*point, fresh):
                state.probes.clear()
            state.probes[point] = self._clock(), fresh
            state.failures = 0

    def _visible(self, hwnd: int, item: Found, screen: Rect) -> bool:
        """``scan`` também devolve o que está tapado por outra janela."""
        rect = _clip(item.rect, screen)
        x, y = (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        return self._reader.hwnd_at(x, y) == hwnd


# --- Fonte ---


class UiaTargetSource:
    """Implementa ``TargetSource``. Toda a COM vive numa thread só, sem janelas (MTA)."""

    def __init__(
        self,
        config: DesktopConfig,
        reader: Callable[[], Reader],
        monitors: Callable[[], list[Monitor]],
        wide: Any = None,
    ) -> None:
        self._config = config
        self._wide = wide  # ``WideSource``, para a tela inteira
        self._make_reader = reader
        self._list_monitors = monitors
        self._cond = threading.Condition()
        self._request: tuple[float, float, float] | None = None
        self._closed = False
        self._latest = TargetSet()  # imutável; a troca de referência é atômica
        self._ready = threading.Event()
        self.failed = False
        self.read_ms = 0.0
        self.strategy = ""
        self._thread = threading.Thread(target=self._run, name="airken-targets", daemon=True)
        self._thread.start()

    def wait_ready(self, timeout: float) -> bool:
        """``False`` só se a UIA não pôde iniciar; ainda iniciando conta como pronta."""
        self._ready.wait(timeout)
        return not self.failed

    def look_at(self, x: float, y: float, radius: float) -> None:
        with self._cond:
            self._request = (x, y, radius)
            self._cond.notify()

    def latest(self) -> TargetSet:
        return self._latest

    def look_everywhere(self) -> None:
        if self._wide is not None:
            self._wide.look()

    def everywhere(self) -> TargetSet:
        return self._wide.latest() if self._wide is not None else TargetSet()

    def diagnosis(self) -> dict:
        """Só contagens e tempos: explica por que o ímã não achou nada."""
        wide = self._wide
        found = {"strategy": self.strategy, "ms": round(self.read_ms)}
        if wide is not None:
            found |= {"told": wide.told, "seen": wide.pictured, "wide_ms": round(wide.read_ms)}
        return found

    def close(self) -> None:
        if self._wide is not None:
            self._wide.close()
        with self._cond:
            self._closed = True
            self._cond.notify()
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)

    def _next(self) -> tuple[float, float, float] | None:
        with self._cond:
            while self._request is None and not self._closed:
                self._cond.wait()
            request, self._request = self._request, None
            return None if self._closed else request

    def _rest(self, seconds: float) -> None:
        deadline = time.perf_counter() + seconds
        with self._cond:
            while not self._closed and (left := deadline - time.perf_counter()) > 0:
                self._cond.wait(left)

    def _run(self) -> None:
        try:
            reader = self._make_reader()
        except Exception:
            log.warning("Alvos magnéticos indisponíveis: a UIA não iniciou", exc_info=True)
            self.failed = True
            return
        finally:
            self._ready.set()
        try:
            self._loop(Finder(reader))
        finally:
            reader.close()

    def _loop(self, finder: Finder) -> None:
        monitors: list[Monitor] = []
        listed_at = -math.inf
        warned = False
        while (request := self._next()) is not None:
            start = time.perf_counter()
            try:
                if start - listed_at > 1.0:
                    monitors = self._list_monitors() or monitors
                    listed_at = start
                self._latest = self._read(finder, monitors, *request)
            except Exception:
                if not warned:
                    log.exception("Falha ao procurar alvos")
                warned = True
                self._latest = TargetSet(time.perf_counter())
            elapsed = time.perf_counter() - start
            self.read_ms, self.strategy = elapsed * 1000, finder.strategy
            # Nunca ocupar mais que metade do tempo da interface do outro programa
            self._rest(max(REST, elapsed))

    def _read(
        self, finder: Finder, monitors: list[Monitor], x: float, y: float, radius: float
    ) -> TargetSet:
        from airken.desktop.controller import to_pixel

        if not monitors:
            return TargetSet(time.perf_counter())
        index = self._config.monitor
        screen = monitors[index if 0 <= index < len(monitors) else 0].rect
        found = finder.find(screen, *to_pixel(screen, x, y), radius * screen.height)
        targets = tuple(normalise(item, screen) for item in found)
        return TargetSet(time.perf_counter(), targets)


def create_target_source(config: DesktopConfig) -> UiaTargetSource | None:
    """``None`` fora do Windows ou se a UIA não puder iniciar."""
    if sys.platform != "win32":
        return None
    try:
        from airken.desktop import list_monitors

        def reader() -> Reader:
            from airken.desktop._uia import UiaReader

            return UiaReader()

        source = UiaTargetSource(config, reader, list_monitors)
        if source.wait_ready(START_WAIT):
            from airken.desktop._screen import capture, cursor
            from airken.desktop.wide import WideSource

            # Só agora: na primeira vez o comtypes gera os módulos, e dois ao mesmo tempo brigam
            source._wide = WideSource(config, reader, capture, list_monitors, cursor)
            return source
    except Exception:
        log.warning("Alvos magnéticos indisponíveis", exc_info=True)
    return None


def main() -> int:
    """Diagnóstico: quantos alvos há perto do mouse e quanto custa lê-los."""
    from airken.desktop import cursor_position, set_dpi_awareness

    logging.basicConfig(level=logging.INFO)
    set_dpi_awareness()
    config = DesktopConfig()
    source = create_target_source(config)
    if source is None:
        print("A leitura de alvos não está disponível neste computador.")
        return 1
    print("Passe o mouse sobre programas diferentes por 20 segundos.")
    print("Só são lidos posição, tipo e estado dos elementos; nenhum nome ou texto.")
    try:
        for _ in range(20):
            worst = 0.0
            for _ in range(20):  # a cadência do uso real
                if position := cursor_position(config):
                    source.look_at(*position, 0.12)
                time.sleep(0.05)
                worst = max(worst, source.read_ms)
            targets = source.latest().targets
            kinds: dict[str, int] = {}
            for target in targets:
                kinds[target.kind] = kinds.get(target.kind, 0) + 1
            detail = ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items()))
            print(
                f"{len(targets):3d} alvos  {source.read_ms:5.0f} ms (pior {worst:.0f} ms)  "
                f"{source.strategy or '-':5}  {detail}",
                flush=True,
            )
    except KeyboardInterrupt:
        pass
    finally:
        source.close()
    return 0


if __name__ == "__main__":
    # Com ``-m`` este arquivo é outro módulo, e o AppTimeout do leitor não seria reconhecido
    from airken.desktop import targets

    sys.exit(targets.main())
