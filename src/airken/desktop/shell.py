"""O que os menus e a voz pedem ao Windows: programas, janelas, atalhos e arranjos.

Nomes de programas e títulos de janelas são lidos aqui para serem mostrados na sua tela e
reconhecidos pela sua fala. Ficam na memória; só o hábito de uso (qual programa, quantas vezes) e
os arranjos vão para o disco, em ``%LOCALAPPDATA%\\airken\\menus.json``. Nada disso entra nas
gravações.
"""

from __future__ import annotations

import json
import logging
import queue
import re
import sys
import threading
import time
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Protocol

import numpy as np

from airken.config import DesktopConfig
from airken.desktop.api import KeyEvent, Monitor, Rect, Show, WindowInfo
from airken.types import Action, Option

log = logging.getLogger(__name__)

REFRESH = 1.0  # s entre leituras das janelas abertas
MAX_APPS = 5
MAX_WINDOWS = 24
PICTURE_WIDTH = 480  # px
HALF_LIFE = 7 * 24 * 3600.0  # s; o hábito da semana passada vale metade
SAVE_EVERY = 30.0
FRONT_SECONDS = 0.6  # s para uma janela chegar à frente antes de colar nela
TERMINALS = {"terminal", "cmd", "powershell", "pwsh", "conhost", "wsl", "bash", "mintty"}
OPEN_SECONDS = 30.0  # s esperando os programas de uma rotina abrirem
CLOSE_ENOUGH = 0.72  # semelhança mínima entre o nome falado e o do programa

KEYS = {
    "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "tab": 0x09, "enter": 0x0D,
    "esc": 0x1B, "space": 0x20, "back": 0x08, "delete": 0x2E, "insert": 0x2D,
    "home": 0x24, "end": 0x23,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "pageup": 0x21, "pagedown": 0x22,
    "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "media_next": 0xB0, "media_prev": 0xB1,
    "play_pause": 0xB3, "printscreen": 0x2C, "plus": 0xBB, "minus": 0xBD,
}  # fmt: skip
KEYS |= {f"f{n}": 0x6F + n for n in range(1, 13)}
KEYS |= {chr(code).lower(): code for code in (*range(0x30, 0x3A), *range(0x41, 0x5B))}


@dataclass(frozen=True, slots=True)
class AppWindow:
    info: WindowInfo
    title: str
    path: str  # do programa


@dataclass(frozen=True, slots=True)
class App:
    """Um programa instalado ou fixado. ``launch`` é o que se entrega ao Windows para abri-lo."""

    name: str
    launch: str
    path: str = ""


class System(Protocol):
    """Chamadas cruas do Windows. Usado só pela thread do ``Shell``."""

    def windows(self) -> list[AppWindow]:
        """As que aparecem no Alt+Tab, da frente para o fundo."""
        ...

    def monitors(self) -> list[Monitor]: ...

    def foreground(self) -> int: ...

    def pinned(self) -> list[App]: ...

    def installed(self) -> list[App]:
        """Todo o menu Iniciar; pode levar segundos."""
        ...

    def launch(self, target: str) -> None: ...

    def activate(self, hwnd: int, minimized: bool) -> None: ...

    def place(self, hwnd: int, show: Show, rect: Rect) -> bool: ...

    def close_window(self, hwnd: int) -> None: ...

    def keys(self, events: Sequence[KeyEvent]) -> None: ...

    def under_cursor(self) -> int: ...

    def set_volume(self, percent: int) -> bool: ...

    def volume(self) -> float | None: ...

    def brightness(self, area: Rect) -> float | None:
        """Do monitor nesta área; ``None`` se ele não deixa ler."""
        ...

    def set_brightness(self, area: Rect, value: float) -> bool: ...

    def picture(self, hwnd: int, width: int) -> np.ndarray | None:
        """A janela em BGRA, reduzida. De qualquer thread."""
        ...

    def folder(self) -> str:
        """A pasta aberta no Explorador em primeiro plano; vazio se não há."""
        ...

    def quiet(self) -> bool | None:
        """O Não perturbe está ligado?"""
        ...

    def set_quiet(self, on: bool) -> bool: ...

    def close(self) -> None: ...


def fold(text: str) -> str:
    """Sem acento, caixa nem pontuação, para comparar fala com nome."""
    plain = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", plain).strip()


def best_match(spoken: str, names: Sequence[str]) -> int:
    """Índice do nome que a pessoa quis dizer; -1 se nenhum convence."""
    said = fold(spoken)
    if not said:
        return -1
    best, score = -1, CLOSE_ENOUGH
    for index, name in enumerate(names):
        known = fold(name)
        if not known:
            continue
        ratio = SequenceMatcher(None, said, known).ratio()
        words = known.split()
        if said == known:
            ratio = 2.0
        elif known.startswith(said) or all(word in words for word in said.split()):
            ratio = 1.2 - 0.004 * len(known)  # "word" é o Word, não o "WordPad antigo"
        elif said.replace(" ", "") in known.replace(" ", "") and len(said) >= 4:
            ratio = max(ratio, 1.0 - 0.004 * len(known))
        if ratio > score:
            best, score = index, ratio
    return best


def chord(text: str) -> list[KeyEvent]:
    """``ctrl+shift+t`` em eventos, soltos na ordem inversa. Vazia se há tecla desconhecida."""
    codes = [KEYS.get(part) for part in text.split("+")]
    if not codes or None in codes:
        return []
    return [KeyEvent(k, True) for k in codes] + [KeyEvent(k, False) for k in reversed(codes)]


def typed(text: str) -> list[KeyEvent]:
    """Texto como digitação, com qualquer acento ou símbolo, sem depender do teclado."""
    events = []
    for char in text:
        if char == "\n":
            events += [KeyEvent(KEYS["enter"], True), KeyEvent(KEYS["enter"], False)]
            continue
        data = char.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i : i + 2], "little")
            events += [KeyEvent(unit, True, True), KeyEvent(unit, False, True)]
    return events


@dataclass
class Memory:
    """O que persiste: hábito e arranjos."""

    path: Path | None = None
    used: dict[str, tuple[float, float]] = field(default_factory=dict)  # programa: pontos, quando
    layouts: dict[str, dict] = field(default_factory=dict)  # janelas e, nas rotinas, o resto
    dirty: bool = False

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text("utf-8"))
            self.used = {
                str(k): (float(v[0]), float(v[1])) for k, v in data.get("used", {}).items()
            }
            self.layouts = {
                str(k): dict(v) if isinstance(v, dict) else {"windows": list(v)}
                for k, v in data.get("layouts", {}).items()
            }
        except (OSError, ValueError, TypeError, AttributeError, IndexError):
            log.warning("Menus salvos ilegíveis; começando do zero")

    def save(self) -> None:
        if self.path is None or not self.dirty:
            return
        data = {"used": self.used, "layouts": self.layouts}
        try:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
            temporary.replace(self.path)
            self.dirty = False
        except OSError:
            log.warning("Não foi possível salvar os menus", exc_info=True)

    def touch(self, path: str, now: float) -> None:
        self.used[path] = (self.score(path, now) + 1.0, now)
        self.dirty = True

    def score(self, path: str, now: float) -> float:
        points, when = self.used.get(path, (0.0, now))
        return points * 0.5 ** (max(now - when, 0.0) / HALF_LIFE)


class DesktopShell:
    """Implementa ``Shell``. Quem chama só lê o que já foi preparado ou deixa um pedido."""

    def __init__(
        self,
        system: Callable[[], System],
        config: DesktopConfig,
        memory: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._make_system = system
        self._config = config
        self._clock = clock
        self._memory = Memory(memory)
        self._memory.load()
        self._jobs: queue.Queue[Callable[[System], None] | None] = queue.Queue()
        self._windows: tuple[AppWindow, ...] = ()
        self._apps: tuple[Option, ...] = ()
        self._pinned: tuple[App, ...] = ()
        self._installed: tuple[App, ...] = ()
        self._front = ""
        self._front_box: tuple[str, tuple[float, float, float, float]] | None = None
        self._levels: dict[str, float | None] = {}
        self._wanted: dict[str, float] = {}  # só o último valor pedido importa
        self._waiting: _Waiting | None = None  # programas de uma rotina que ainda vão abrir
        self._system: System | None = None
        self._saved_at = 0.0
        self.on_message: Callable[[str], None] = lambda text: None
        self.on_macro: Callable[[str], None] = lambda macro: None
        self.on_ran: Callable[[str], None] = lambda action: None  # tudo o que se pediu
        self._thread = threading.Thread(target=self._run, name="airken-shell", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        if self._thread.is_alive():
            self._jobs.put(None)
            self._thread.join(timeout=2)
        self._memory.save()

    # --- Shell, de qualquer thread ---

    def apps(self) -> Sequence[Option]:
        return self._apps

    def windows(self) -> Sequence[Option]:
        return [
            Option(f"win:{w.info.hwnd}", w.title, path=w.path, window=w.info.hwnd)
            for w in self._windows
        ]

    def layouts(self) -> Sequence[str]:
        return list(self._memory.layouts)

    def front_exe(self) -> str:
        """Programa em primeiro plano, em minúsculas, como ``chrome.exe``."""
        return _exe_name(self._front)

    def front_path(self) -> str:
        return self._front

    def programs(self) -> Sequence[App]:
        """Tudo o que se pode abrir: os fixados e depois o menu Iniciar, sem repetir."""
        found = {app.name.lower(): app for app in (*self._installed, *self._pinned)}
        return sorted(found.values(), key=lambda app: fold(app.name))

    def running(self) -> Sequence[tuple[str, str]]:
        """Programas com janela aberta ou usados há pouco: ``(chrome.exe, Chrome)``."""
        names = {app.path: app.name for app in self._pinned if app.path}
        paths = [w.path for w in self._windows if w.path] + [o.path for o in self._apps if o.path]
        found = {_exe_name(path): names.get(path) or _app_name(path) for path in paths}
        return sorted(found.items(), key=lambda pair: fold(pair[1]))

    def save_layout(self, name: str) -> None:
        """Guarda como está agora: janelas, volume e Não perturbe."""
        self._jobs.put(lambda system: self._save_layout(system, name.strip()[:30]))

    def forget_layout(self, name: str) -> None:
        self._jobs.put(lambda system: self._forget_layout(name))

    def front(self) -> tuple[str, tuple[float, float, float, float]] | None:
        """Nome do programa em primeiro plano e a janela dele, em frações do monitor controlado."""
        return self._front_box

    def run(self, option_id: str) -> None:
        self.on_ran(option_id)
        if option_id.startswith("macro:"):
            self.on_macro(option_id)
            return
        self._jobs.put(lambda system: self._do(system, option_id))

    def ask_levels(self) -> None:
        self._jobs.put(self._read_levels)

    def level(self, name: str) -> float | None:
        return self._levels.get(name)

    def set_level(self, name: str, value: float) -> None:
        fresh = name not in self._wanted
        self._wanted[name] = self._levels[name] = value
        if fresh:
            self._jobs.put(lambda system: self._set_level(system, name))

    def _read_levels(self, system: System) -> None:
        self._levels["volume"] = system.volume()
        # O brilho de monitores externos leva até uns 100 ms para responder
        if "brightness" not in self._wanted and (area := self._area(system)):
            self._levels["brightness"] = system.brightness(area)

    def _set_level(self, system: System, name: str) -> None:
        value = self._wanted.pop(name)
        if name == "volume":
            system.set_volume(round(value * 100))
        elif area := self._area(system):
            system.set_brightness(area, value)

    def _area(self, system: System) -> Rect | None:
        """O monitor controlado."""
        monitors = system.monitors()
        index = self._config.monitor
        if not monitors:
            return None
        return monitors[index if 0 <= index < len(monitors) else 0].rect

    def picture(self, windows: Sequence[int], done: Callable[[int, np.ndarray], None]) -> None:
        """Copia cada janela para uma miniatura. Só para mostrar: nada é guardado."""

        def copy() -> None:
            for hwnd in windows:
                self._guard(lambda hwnd=hwnd: self._picture(hwnd, done))

        threading.Thread(target=copy, name="airken-pictures", daemon=True).start()

    def _picture(self, hwnd: int, done: Callable[[int, np.ndarray], None]) -> None:
        system = self._system
        pixels = system.picture(hwnd, PICTURE_WIDTH) if system is not None else None
        if pixels is not None:
            done(hwnd, pixels)

    def folder(self, done: Callable[[str], None]) -> None:
        """Entrega a pasta aberta no Explorador; ``done`` roda na thread daqui."""

        def ask(system: System) -> None:
            found = ""
            try:
                found = system.folder()
            finally:
                done(found)

        self._jobs.put(ask)

    def open(self, spoken: str) -> str:
        """Nome do programa ou janela que será aberto; vazio se nada corresponde."""
        windows = self._windows
        found = best_match(spoken, [_app_name(w.path) for w in windows])
        if found >= 0:
            self.run(f"win:{windows[found].info.hwnd}")
            return _app_name(windows[found].path)
        apps = (*self._pinned, *self._installed)
        found = best_match(spoken, [app.name for app in apps])
        if found >= 0:
            self.run(f"app:{apps[found].launch}")
            return apps[found].name
        found = best_match(spoken, [w.title for w in windows])
        if found >= 0:
            self.run(f"win:{windows[found].info.hwnd}")
            return windows[found].title
        return ""

    # --- thread ---

    def _run(self) -> None:
        try:
            system = self._make_system()
        except Exception:
            log.warning("Menus sem acesso ao Windows", exc_info=True)
            return
        self._system = system
        self._guard(lambda: self._list_apps(system))
        try:
            while True:
                self._guard(lambda: self._refresh(system))
                try:
                    job = self._jobs.get(timeout=REFRESH)
                except queue.Empty:
                    continue
                if job is None:
                    return
                self._guard(lambda job=job: job(system))
        finally:
            system.close()

    def _guard(self, call: Callable[[], None]) -> None:
        try:
            call()
        except Exception:
            log.exception("Falha num pedido dos menus")

    def _list_apps(self, system: System) -> None:
        self._pinned = tuple(system.pinned())
        self._refresh(system)

        def list_all() -> None:
            self._guard(lambda: setattr(self, "_installed", tuple(system.installed())))

        # Leva segundos, e só a voz precisa: não pode segurar o primeiro anel
        threading.Thread(target=list_all, name="airken-apps", daemon=True).start()

    def _refresh(self, system: System) -> None:
        self._windows = tuple(system.windows()[:MAX_WINDOWS])
        if self._waiting is not None:
            self._place_late(system)
        now, front = self._clock(), system.foreground()
        path = next((w.path for w in self._windows if w.info.hwnd == front), "")
        if path and path != self._front:  # trocou de programa: é isso que o hábito conta
            self._memory.touch(path, now)
        self._front = path or self._front
        self._front_box = self._locate(system, front)
        self._apps = self._choose_apps(now)
        if self._memory.dirty and time.monotonic() - self._saved_at > SAVE_EVERY:
            self._saved_at = time.monotonic()
            self._memory.save()

    def _locate(self, system: System, front: int):
        window = next((w for w in self._windows if w.info.hwnd == front), None)
        area = self._area(system)
        if window is None or not window.path or area is None:
            return None
        frame = window.info.frame
        return _exe_name(window.path), (
            (frame.left - area.left) / area.width,
            (frame.top - area.top) / area.height,
            (frame.right - area.left) / area.width,
            (frame.bottom - area.top) / area.height,
        )

    def _choose_apps(self, now: float) -> tuple[Option, ...]:
        """Os mais usados. Cada um guarda o lugar enquanto continua entre os escolhidos."""
        open_paths = [w.path for w in self._windows if w.path]
        known = {app.path: app for app in self._pinned if app.path}
        candidates = dict.fromkeys([*open_paths, *known, *self._memory.used])
        order = list(candidates)
        ranked = sorted(
            order,
            key=lambda p: (-self._memory.score(p, now) - 0.5 * (p in open_paths), order.index(p)),
        )
        chosen = [p for p in ranked if p in open_paths or p in known or Path(p).exists()]
        chosen = chosen[:MAX_APPS]
        kept = [o.path for o in self._apps]
        slots: list[str] = [p if p in chosen else "" for p in kept]
        fresh = [p for p in chosen if p not in slots]
        slots = [p or (fresh.pop(0) if fresh else "") for p in slots] + fresh
        return tuple(
            Option(f"app:{path}", known[path].name if path in known else _app_name(path), path=path)
            for path in slots
            if path
        )

    def _do(self, system: System, option_id: str) -> None:
        kind, _, value = option_id.partition(":")
        match kind:
            case "app":
                self._open_app(system, value)
            case "win":
                self._activate(system, int(value))
            case "key":
                if events := chord(value):
                    system.keys(events)
            case "act":
                if value in ACTION_CHORDS:
                    system.keys(chord(ACTION_CHORDS[value]))
            case "volume":
                if not system.set_volume(int(value)):
                    self.on_message("Não consegui mudar o volume")
            case "layout":
                self._apply_layout(system, value)
            case "do" if value == "save-layout":
                self._save_layout(system)
            case "do" if value == "last-window":
                open_now = [w for w in system.windows() if not w.info.minimized]
                if len(open_now) > 1:
                    self._activate(system, open_now[1].info.hwnd)
            case "look":
                self._look(system, value)
            case "copy":
                # Num terminal, Ctrl+C sem seleção derrubaria o que está rodando
                name = _app_name(self._front).lower()
                system.keys(chord("ctrl+insert" if name in TERMINALS else "ctrl+c"))
            case "paste":
                self._paste(system, value)
            case "quiet":
                if system.set_quiet(value == "on"):
                    self.on_message(f"Não perturbe {'ligado' if value == 'on' else 'desligado'}")
                else:
                    self.on_message("O Windows não deixou mudar o Não perturbe")
            case "front":
                self._window(system, system.foreground(), value)
            case "place":  # janela e o que fazer com ela, como em ``front``
                hwnd, _, what = value.partition(":")
                self._window(system, int(hwnd), what)
            case "here":
                self._window(system, system.under_cursor(), value)
            case "text":
                system.keys(typed(value))
            case "retype":  # quantos caracteres apagar, e o que fica no lugar
                count, _, text = value.partition(":")
                erase = [KeyEvent(KEYS["back"], down) for down in (True, False)] * int(count)
                system.keys(erase + typed(text))

    def _paste(self, system: System, where: str) -> None:
        """Cola na janela da frente, na sob o cursor (``here``) ou na vizinha de um lado."""
        front = system.foreground()
        if where == "front":
            there = front
        elif where == "here":
            there = system.under_cursor()
        else:
            there = self._beside(system, front, where)
        if not there and where != "here":
            self.on_message("Não há janela desse lado. Ficou na bandeja")
            return
        if there and there != front and any(w.info.hwnd == there for w in system.windows()):
            self._activate(system, there)
            end = time.monotonic() + FRONT_SECONDS
            while system.foreground() != there:
                if time.monotonic() > end:
                    self.on_message("A janela não abriu. Ficou na bandeja")
                    return
                time.sleep(0.02)
        system.keys(chord("ctrl+v"))

    def _beside(self, system: System, front: int, side: str) -> int:
        """A janela à mostra mais próxima daquele lado, no mesmo monitor ou no vizinho."""
        seen = [w.info for w in system.windows() if not w.info.minimized]
        here = next((i for i in seen if i.hwnd == front), None)
        if here is None:
            return 0
        sign = 1 if side == "right" else -1

        def middle(info: WindowInfo) -> tuple[float, float]:
            frame = info.frame
            return (frame.left + frame.right) / 2, (frame.top + frame.bottom) / 2

        def on_top(info: WindowInfo) -> bool:
            x, y = middle(info)
            top = next(i for i in seen if i.frame.left <= x < i.frame.right
                       and i.frame.top <= y < i.frame.bottom)  # fmt: skip
            return top.hwnd == info.hwnd

        x, y = middle(here)
        found = [
            (abs(middle(i)[0] - x) + 0.5 * abs(middle(i)[1] - y), i.hwnd)
            for i in seen
            if (middle(i)[0] - x) * sign > 0.25 * here.frame.width and on_top(i)
        ]
        return min(found)[1] if found else 0

    def _look(self, system: System, where: str) -> None:
        """O rosto virou para um lado, ou para outro monitor (``screen``)."""
        from airken.desktop.controller import _overlap

        monitors, area = system.monitors(), self._area(system)
        seen = [w.info for w in system.windows() if not w.info.minimized]
        seen = [i for i in seen if (home := _home(i, monitors)) and home.rect == area]
        front = next((i for i in seen if i.hwnd == system.foreground()), None)
        if where == "screen":
            if seen and front is None:
                self._activate(system, seen[0].hwnd)
            return
        x = area.left + area.width * (0.25 if where == "left" else 0.75)
        y = (area.top + area.bottom) / 2
        found = next(
            (i for i in seen if i.frame.left <= x < i.frame.right
             and i.frame.top <= y < i.frame.bottom),
            None,
        )  # fmt: skip
        if found is None or front is None or found.hwnd == front.hwnd:
            return
        # Só entre janelas lado a lado: trazer à frente a que está atrás taparia a que se lê
        smaller = min(i.frame.width * i.frame.height for i in (found, front))
        if _overlap(found.frame, front.frame) < 0.15 * smaller:
            self._activate(system, found.hwnd)

    def _open_app(self, system: System, target: str) -> None:
        app = next((a for a in self._pinned if target in (a.path, a.launch)), None)
        path = (app.path if app else target).lower()
        mine = [w for w in self._windows if w.path.lower() == path]
        if not mine:
            system.launch(app.launch if app else target)
            return
        front = system.foreground()
        # De novo no mesmo programa: a próxima janela dele
        other = next((w for w in reversed(mine) if w.info.hwnd != front), mine[0])
        self._activate(system, other.info.hwnd if mine[0].info.hwnd == front else mine[0].info.hwnd)

    def _activate(self, system: System, hwnd: int) -> None:
        window = next((w for w in system.windows() if w.info.hwnd == hwnd), None)
        if window is not None:
            system.activate(hwnd, window.info.minimized)

    def _window(self, system: System, front: int, what: str) -> None:
        """Age numa janela; ``what`` é um verbo ou um encaixe de ``airken.zones``."""
        from airken.desktop.controller import part_of, with_borders
        from airken.zones import SCREENS, ZONES

        info = next((w.info for w in system.windows() if w.info.hwnd == front), None)
        if info is None:
            return
        normal = info.normal or info.rect
        monitors = system.monitors()
        here = _home(info, monitors)
        if what == "close":
            system.close_window(front)
        elif what == "minimize":
            system.place(front, Show.MINIMIZE, normal)
        elif what == "maximize" or what == "full":
            system.place(front, Show.MAXIMIZE, normal)
        elif what == "restore":
            system.place(front, Show.RESTORE, normal)
        elif what in ZONES and here:
            place = part_of(here.work, ZONES[what])
            rect = with_borders(place, info, measured=not info.maximized)
            system.place(front, Show.RESTORE, rect)
        elif here and (what in SCREENS or what == "screen-other"):
            self._to_screen(system, info, here, monitors, SCREENS.get(what, 0))

    def _to_screen(
        self, system: System, info: WindowInfo, here: Monitor, monitors: list[Monitor], side: int
    ) -> None:
        from airken.desktop.controller import fit_into

        others = [m for m in monitors if m.rect != here.rect]
        if side:
            others = [m for m in others if (m.rect.left - here.rect.left) * side > 0]
        if not others:
            self.on_message("Não há outro monitor desse lado" if side else "Não há outro monitor")
            return
        there = min(others, key=lambda m: abs(m.rect.left - here.rect.left))
        rect = fit_into(info.normal or info.rect, here.work, there.work)
        system.place(info.hwnd, Show.RESTORE, rect)
        if info.maximized:
            system.place(info.hwnd, Show.MAXIMIZE, rect)

    # --- arranjos ---

    def _save_layout(self, system: System, name: str = "") -> None:
        monitors = system.monitors()
        saved = []
        for window in system.windows():
            home = _home(window.info, monitors)
            if window.info.minimized or not window.path or home is None:
                continue
            work, frame = home.work, window.info.frame
            part = (
                (frame.left - work.left) / work.width,
                (frame.top - work.top) / work.height,
                (frame.right - work.left) / work.width,
                (frame.bottom - work.top) / work.height,
            )
            saved.append(
                {
                    "path": window.path,
                    "monitor": monitors.index(home),
                    "part": [round(v, 4) for v in part],
                    "maximized": window.info.maximized,
                }
            )
        if not saved:
            self.on_message("Nenhuma janela para guardar")
            return
        layouts = self._memory.layouts
        layout: dict = {"windows": saved[:12]}
        if name:  # uma rotina: além das janelas, o som e o silêncio de agora
            layout |= {"volume": system.volume(), "quiet": system.quiet()}
        else:
            free = (f"Arranjo {n}" for n in range(1, 7))
            name = next((n for n in free if n not in layouts), "Arranjo 6")
        layouts[name] = layout
        self._keep()
        self.on_message(f"{name} guardado" if name.startswith("Arranjo") else f"Guardei: {name}")

    def _forget_layout(self, name: str) -> None:
        if self._memory.layouts.pop(name, None) is not None:
            self._keep()

    def _keep(self) -> None:
        self._memory.dirty = True
        self._memory.save()

    def _apply_layout(self, system: System, name: str) -> None:
        layout = self._memory.layouts.get(name)
        if not layout or not system.monitors():
            return
        left = list(system.windows())
        late = []
        for spot in reversed(layout["windows"]):  # de trás para a frente: a ordem fica igual
            found = next((w for w in left if w.path.lower() == spot["path"].lower()), None)
            if found is None:
                late.append(spot)
                continue
            left.remove(found)
            self._put(system, found, spot)
        before = {w.info.hwnd for w in system.windows()}
        for spot in late:
            self._guard(lambda spot=spot: system.launch(self._launcher(spot["path"])))
        self._waiting = _Waiting(late, before, time.monotonic() + OPEN_SECONDS) if late else None
        if layout.get("volume") is not None:
            system.set_volume(round(layout["volume"] * 100))
        if layout.get("quiet") is not None and layout["quiet"] != system.quiet():
            system.set_quiet(layout["quiet"])
        if "quiet" in layout:  # rotina: a tela fica como foi mostrada, sem o que sobrou
            for window in left:
                if not window.info.minimized and window.path:
                    normal = window.info.normal or window.info.rect
                    system.place(window.info.hwnd, Show.MINIMIZE, normal)
        self.on_message(f"{name}: abrindo {len(late)}" if late else name)

    def _put(self, system: System, window: AppWindow, spot: dict) -> None:
        from airken.desktop.controller import part_of, with_borders

        monitors, info = system.monitors(), window.info
        index = spot["monitor"]
        work = monitors[index if 0 <= index < len(monitors) else 0].work
        measured = not (info.maximized or info.minimized)
        rect = with_borders(part_of(work, tuple(spot["part"])), info, measured=measured)
        system.place(info.hwnd, Show.RESTORE, rect)
        if spot["maximized"]:
            system.place(info.hwnd, Show.MAXIMIZE, rect)
        system.activate(info.hwnd, False)

    def _place_late(self, system: System) -> None:
        """Encaixa cada programa da rotina assim que a janela dele aparece."""
        waiting = self._waiting
        for spot in list(waiting.spots):
            path = spot["path"].lower()
            found = next(
                (w for w in self._windows
                 if w.path.lower() == path and w.info.hwnd not in waiting.known),
                None,
            )  # fmt: skip
            if found is None:
                continue
            # Só na segunda leitura: muitos programas se reposicionam logo ao abrir
            if found.info.hwnd not in waiting.met:
                waiting.met.add(found.info.hwnd)
                continue
            waiting.known.add(found.info.hwnd)
            waiting.spots.remove(spot)
            self._put(system, found, spot)
        if not waiting.spots or time.monotonic() > waiting.until:
            self._waiting = None

    def _launcher(self, path: str) -> str:
        """Programas da loja não abrem pelo caminho do arquivo, só pelo menu Iniciar."""
        pinned = next((a for a in self._pinned if a.path.lower() == path.lower()), None)
        if pinned is not None:
            return pinned.launch
        if "\\windowsapps\\" in path.lower():
            found = best_match(_app_name(path), [app.name for app in self._installed])
            if found >= 0:
                return self._installed[found].launch
        return path


@dataclass
class _Waiting:
    spots: list[dict]
    known: set[int]  # janelas que já existiam ou já foram encaixadas
    until: float
    met: set[int] = field(default_factory=set)


ACTION_CHORDS = {
    Action.NEXT_WINDOW.value: "alt+esc",
    Action.TASK_VIEW.value: "win+tab",
    Action.SHOW_DESKTOP.value: "win+d",
    Action.PLAY_PAUSE.value: "play_pause",
    Action.VOLUME_UP.value: "volume_up",
    Action.VOLUME_DOWN.value: "volume_down",
    Action.BACK.value: "alt+left",
    Action.FORWARD.value: "alt+right",
    Action.DICTATE.value: "win+h",
}


def _home(info: WindowInfo, monitors: list[Monitor]) -> Monitor | None:
    from airken.desktop.controller import _overlap

    if not monitors:
        return None
    return max(monitors, key=lambda monitor: _overlap(monitor.rect, info.frame))


def _exe_name(path: str) -> str:
    return path.replace("/", "\\").rsplit("\\", 1)[-1].lower()


def _app_name(path: str) -> str:
    name = path.replace("/", "\\").rsplit("\\", 1)[-1]
    name = re.sub(r"\.exe$", "", name, flags=re.IGNORECASE)
    return NAMES.get(name.lower(), name[:1].upper() + name[1:])


NAMES = {
    "msedge": "Edge",
    "chrome": "Chrome",
    "code": "VS Code",
    "winword": "Word",
    "powerpnt": "PowerPoint",
    "explorer": "Arquivos",
    "windowsterminal": "Terminal",
    "ms-teams": "Teams",
    "vlc": "VLC",
}


class NullShell:
    """Fora do Windows: os menus abrem, com o que não depende do sistema."""

    on_message: Callable[[str], None] = staticmethod(lambda text: None)
    on_macro: Callable[[str], None] = staticmethod(lambda macro: None)
    on_ran: Callable[[str], None] = staticmethod(lambda action: None)

    def start(self) -> None: ...

    def close(self) -> None: ...

    def apps(self) -> Sequence[Option]:
        return ()

    def windows(self) -> Sequence[Option]:
        return ()

    def layouts(self) -> Sequence[str]:
        return ()

    def front(self) -> None:
        return None

    def front_exe(self) -> str:
        return ""

    def front_path(self) -> str:
        return ""

    def programs(self) -> Sequence[App]:
        return ()

    def running(self) -> Sequence[tuple[str, str]]:
        return ()

    def picture(self, windows: Sequence[int], done: Callable) -> None: ...

    def folder(self, done: Callable[[str], None]) -> None:
        done("")

    def ask_levels(self) -> None: ...

    def level(self, name: str) -> float | None:
        return None

    def set_level(self, name: str, value: float) -> None: ...

    def save_layout(self, name: str) -> None: ...

    def forget_layout(self, name: str) -> None: ...

    def run(self, option_id: str) -> None:
        self.on_ran(option_id)
        if option_id.startswith("macro:"):
            self.on_macro(option_id)
        log.info("%s", option_id.partition(":")[0])

    def open(self, spoken: str) -> str:
        return ""


def create_shell(config: DesktopConfig, memory: Path | None) -> DesktopShell | NullShell:
    if sys.platform != "win32":
        return NullShell()

    def system() -> System:
        from airken.desktop._shell import WindowsSystem

        return WindowsSystem()

    return DesktopShell(system, config, memory)
