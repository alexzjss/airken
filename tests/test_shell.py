from __future__ import annotations

import threading
import time
from dataclasses import replace

import cv2
import numpy as np
import pytest

from airken.config import DesktopConfig
from airken.desktop.api import KeyEvent, Rect, Show
from airken.desktop.picture import find_boxes
from airken.desktop.shell import (
    HALF_LIFE,
    App,
    AppWindow,
    DesktopShell,
    Memory,
    best_match,
    chord,
    typed,
)
from airken.desktop.wide import SEEN, WideFinder, WideSource
from test_desktop_controller import LEFT, MAIN, maximized, window
from test_desktop_targets import APP, SCREEN, FakeReader, box

WORD, ZEN, MUSIC = "C:\\Office\\WINWORD.EXE", "C:\\zen\\zen.exe", "C:\\Spotify\\Spotify.exe"


class System:
    def __init__(self):
        self.open = [
            AppWindow(window(10), "Relatório - Word", WORD),
            AppWindow(window(20), "Notícias - Zen", ZEN),
        ]
        self.screens = [MAIN, LEFT]
        self.front, self.under = 10, 20
        self.light, self.silent = 0.5, False
        self.sent, self.launched, self.placed, self.active, self.closed = [], [], [], [], []

    def windows(self):
        return list(self.open)

    def monitors(self):
        return self.screens

    def foreground(self):
        return self.front

    def under_cursor(self):
        return self.under

    def pinned(self):
        return [App("Spotify", "spotify.lnk", MUSIC)]

    def installed(self):
        return [App("Calculadora", "shell:AppsFolder\\calc"), App("Spotify", "x")]

    def launch(self, target):
        self.launched.append(target)

    def activate(self, hwnd, minimized):
        self.active.append(hwnd)

    def place(self, hwnd, show, rect):
        self.placed.append((hwnd, show, rect))
        return True

    def close_window(self, hwnd):
        self.closed.append(hwnd)

    def keys(self, events):
        self.sent += events

    def set_volume(self, percent):
        self.sent.append(percent)
        return True

    def volume(self):
        return 0.3

    def brightness(self, area):
        assert area == MAIN.rect
        return self.light

    def quiet(self):
        return self.silent

    def set_quiet(self, on):
        self.silent = on
        return True

    def set_brightness(self, area, value):
        self.light = value
        return True

    def close(self):
        pass


@pytest.fixture
def rig(tmp_path):
    system = System()
    shell = DesktopShell(lambda: system, DesktopConfig(), tmp_path / "menus.json")
    shell.said = []
    shell.on_message = shell.said.append
    shell.start()
    wait(lambda: shell.apps() and shell._installed)
    yield shell, system
    shell.close()


def wait(condition):
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end, "tempo esgotado"
        time.sleep(0.005)


def done(shell):
    """Tudo o que foi pedido até aqui já rodou."""
    flag = []
    shell._jobs.put(lambda system: flag.append(1))
    wait(lambda: flag)


def test_open_app_is_brought_forward_and_a_closed_one_launched(rig):
    shell, system = rig
    shell.run(f"app:{ZEN}")
    shell.run(f"app:{MUSIC}")
    done(shell)
    assert system.active == [20] and system.launched == ["spotify.lnk"]


@pytest.mark.parametrize(
    ("said", "check"),
    [
        ("word", lambda s: s.active == [10]),
        ("o spotify", lambda s: s.launched == ["spotify.lnk"]),
        ("calculadora", lambda s: s.launched == ["shell:AppsFolder\\calc"]),
        ("notícias", lambda s: s.active == [20]),
    ],
)
def test_open_by_name(rig, said, check):
    shell, system = rig
    assert shell.open(said)
    done(shell)
    assert check(system)


def test_unknown_name_opens_nothing(rig):
    shell, system = rig
    assert shell.open("photoshop") == ""


def test_here_acts_on_the_window_under_the_cursor(rig):
    shell, system = rig
    shell.run("here:close")
    shell.run("front:left")
    shell.run("front:screen-other")
    done(shell)
    assert system.closed == [20]
    hwnd, show, rect = system.placed[0]
    assert (hwnd, show) == (10, Show.RESTORE) and rect == Rect(-7, 0, 967, 1047)
    assert system.placed[1][2].left < 0  # foi para o monitor da esquerda


def test_place_moves_one_window_wherever_it_is(rig):
    shell, system = rig
    shell.run("place:20:right")
    shell.run("place:20:minimize")
    shell.run("place:999:left")  # fechou nesse meio tempo
    done(shell)
    assert [(p[0], p[1]) for p in system.placed] == [(20, Show.RESTORE), (20, Show.MINIMIZE)]


def test_missing_screen_is_explained(rig):
    shell, system = rig
    system.screens = [MAIN]
    shell.run("front:screen-other")
    done(shell)
    assert shell.said == ["Não há outro monitor"] and system.placed == []


def test_keys_release_in_reverse_and_unknown_ones_do_nothing(rig):
    shell, system = rig
    shell.run("key:ctrl+shift+t")
    shell.run("key:ctrl+nada")
    done(shell)
    assert system.sent == [
        *(KeyEvent(k, True) for k in (0x11, 0x10, 0x54)),
        *(KeyEvent(k, False) for k in (0x54, 0x10, 0x11)),
    ]
    assert chord("") == []


def test_text_is_typed_as_unicode():
    events = typed("ã😀")
    downs = [e.key for e in events if e.down]
    assert all(e.char for e in events)
    assert b"".join(k.to_bytes(2, "little") for k in downs).decode("utf-16-le") == "ã😀"
    assert typed("\n") == [KeyEvent(0x0D, True), KeyEvent(0x0D, False)]


def test_retype_erases_then_writes(rig):
    shell, system = rig
    shell.run("retype:3:a:b")
    done(shell)
    assert [e.key for e in system.sent if e.down] == [8, 8, 8, *map(ord, "a:b")]


def test_layout_comes_back_after_restart(rig, tmp_path):
    shell, system = rig
    system.open[0] = AppWindow(maximized(hwnd=10), "Relatório", WORD)
    shell.run("do:save-layout")
    done(shell)
    assert shell.layouts() == ["Arranjo 1"]
    again = DesktopShell(lambda: system, DesktopConfig(), tmp_path / "menus.json")
    assert again.layouts() == ["Arranjo 1"]
    system.open = system.open[:1]
    shell.run("layout:Arranjo 1")
    done(shell)
    assert system.launched == [ZEN]
    assert [(h, s) for h, s, _ in system.placed] == [(10, Show.RESTORE), (10, Show.MAXIMIZE)]


def test_titles_never_reach_the_disk(rig, tmp_path):
    shell, _ = rig
    shell.run("do:save-layout")
    done(shell)
    shell.close()
    saved = (tmp_path / "menus.json").read_text("utf-8")
    assert "Relat" not in saved and "Not\\u00edcias" not in saved and "WINWORD" in saved


def test_broken_memory_is_ignored(tmp_path):
    for text in ("{", "[]", '{"used": {"a": 3}}', '{"used": 4}'):
        path = tmp_path / "menus.json"
        path.write_text(text)
        memory = Memory(path)
        memory.load()
        assert memory.used == {}


def test_habit_fades():
    memory = Memory()
    for _ in range(4):
        memory.touch("a", 0.0)
    assert memory.score("a", HALF_LIFE) == pytest.approx(2.0)


def test_apps_keep_their_place_while_chosen(rig):
    shell, system = rig
    before = [o.path for o in shell.apps()]
    for _ in range(5):
        shell._memory.touch(before[-1], shell._clock())
    done(shell)
    shell._refresh(system)
    assert [o.path for o in shell.apps()] == before


def test_best_match():
    names = ["WordPad antigo", "Word", "Visual Studio Code", "Spotify"]
    assert names[best_match("word", names)] == "Word"
    assert names[best_match("spotfy", names)] == "Spotify"
    assert names[best_match("studio code", names)] == "Visual Studio Code"
    assert best_match("banco", names) == -1 and best_match("", names) == -1


# --- a tela inteira ---


def drawing(width=800, height=400):
    image = np.full((height, width, 4), 255, np.uint8)
    for x in (100, 300, 500):
        cv2.rectangle(image, (x, 100), (x + 90, 130), (90, 60, 30, 255), -1)
    cv2.putText(image, "Detalhes", (100, 250), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0, 255), 1)
    cv2.line(image, (0, 300), (width, 300), (0, 0, 0, 255), 1)
    return image


def test_picture_finds_buttons_and_words_but_not_lines():
    found = find_boxes(drawing())
    assert len(found) == 4
    assert abs(found[0].left - 100) <= 2 and abs(found[0].right - 191) <= 2
    assert find_boxes(np.zeros((0, 0, 4), np.uint8)) == []
    assert find_boxes(np.zeros((50, 50, 4), np.uint8)) == []


def test_picture_scales_with_the_screen():
    big = cv2.resize(drawing(), None, fx=2, fy=2, interpolation=cv2.INTER_NEAREST)
    found = find_boxes(big, 2.0)
    assert len(found) == 4 and abs(found[0].left - 200) <= 4


def whole(reader, image=None, **kwargs):
    pictures = []

    def capture(area):
        pictures.append(area)
        return image

    return WideFinder(reader, capture, reader.clock, **kwargs), pictures


def test_told_elements_do_not_need_the_picture():
    reader = FakeReader(elements=[box(x, 300) for x in (200, 400, 600)])
    finder, pictures = whole(reader)
    assert len(finder.find(SCREEN)) == 3 and pictures == [] and finder.told == 3


def test_silent_window_is_read_from_the_picture_except_around_the_cursor():
    rect = APP.rect
    reader = FakeReader()
    image = drawing(rect.width, rect.height) if rect.width >= 600 else drawing()
    finder, _ = whole(reader, image)
    found = finder.find(SCREEN)
    assert found and all(item.kind == SEEN for item in found)
    first = found[0].rect
    near, _ = whole(reader, image, cursor=lambda: (first.left + 5, first.top + 5))
    assert len(near.find(SCREEN)) == len(found) - 1


def test_slow_window_is_left_alone_for_longer_each_time():
    reader = FakeReader(elements=[box(x, 300) for x in (200, 400, 600)])
    reader.scan_cost = 0.5
    finder, _ = whole(reader)
    for _ in range(60):
        finder.find(SCREEN)
        reader.now += 1.0
    assert 2 <= reader.scans <= 4


def test_wide_source_answers_in_the_background():
    reader = FakeReader(elements=[box(x, 300) for x in (200, 400, 600)])
    monitor = replace(MAIN, rect=SCREEN) if hasattr(MAIN, "__dataclass_fields__") else MAIN
    source = WideSource(DesktopConfig(), lambda: reader, lambda area: None, lambda: [monitor])
    assert source.latest().targets == ()
    source.look()
    wait(lambda: len(source.latest().targets) == 3)
    source.close()
    assert reader.closed.is_set()


def test_levels_are_read_and_only_the_last_value_is_written(rig):
    shell, system = rig
    assert shell.level("volume") is None
    shell.ask_levels()
    done(shell)
    assert shell.level("volume") == 0.3 and shell.level("brightness") == 0.5
    gate = threading.Event()
    shell._jobs.put(lambda _: gate.wait(5))
    for value in (0.4, 0.5, 0.6):
        shell.set_level("volume", value)
        shell.set_level("brightness", value)
    assert shell.level("volume") == 0.6
    gate.set()
    done(shell)
    assert system.sent == [60] and system.light == 0.6


def test_looking_aside_focuses_the_window_there_only_side_by_side(rig):
    shell, system = rig
    system.open = [
        AppWindow(window(10, frame=(0, 0, 960, 1040)), "Word", WORD),
        AppWindow(window(20, frame=(960, 0, 1920, 1040)), "Zen", ZEN),
        AppWindow(window(30, frame=(-2000, 0, -900, 900)), "Spotify", MUSIC),
    ]
    shell.run("look:left")
    done(shell)
    assert system.active == []  # já está nela
    shell.run("look:right")
    done(shell)
    assert system.active == [20]
    # A de trás ocupa a tela inteira: trazê-la taparia a que se lê
    system.open[1] = AppWindow(maximized(hwnd=20), "Zen", ZEN)
    shell.run("look:right")
    done(shell)
    assert system.active == [20]
    system.front = 30
    shell.run("look:screen")
    done(shell)
    assert system.active == [20, 10]


def test_last_window_skips_minimized_ones(rig):
    shell, system = rig
    system.open.insert(1, AppWindow(window(15, minimized=True), "Nada", MUSIC))
    shell.run("do:last-window")
    done(shell)
    assert system.active == [20]


def test_routine_opens_what_is_missing_and_puts_it_in_place(rig, monkeypatch, tmp_path):
    monkeypatch.setattr("airken.desktop.shell.REFRESH", 0.02)
    shell, system = rig
    word, zen = system.open
    system.silent = True
    shell.save_layout("Estudo")
    done(shell)
    assert shell.layouts() == ["Estudo"] and shell.said[-1] == "Guardei: Estudo"
    # Dias depois: o Word fechado, um programa a mais, som diferente
    game = AppWindow(window(30), "Jogo", "C:\\jogo.exe")
    system.open, system.silent, system.launched = [game, zen], False, []
    shell.run("layout:Estudo")
    done(shell)
    assert system.launched == [WORD] and system.silent and 30 in system.sent
    assert (30, Show.MINIMIZE) in [p[:2] for p in system.placed]
    assert 20 in [p[0] for p in system.placed] and 99 not in [p[0] for p in system.placed]
    system.open.insert(0, AppWindow(replace(word.info, hwnd=99), "Word", WORD))
    wait(lambda: 99 in [p[0] for p in system.placed])
    wait(lambda: shell._waiting is None)
    # Sobrevive a fechar o airken
    memory = Memory(tmp_path / "menus.json")
    memory.load()
    assert memory.layouts["Estudo"]["quiet"] is True
    shell.forget_layout("Estudo")
    done(shell)
    assert shell.layouts() == []


def test_layouts_saved_by_older_versions_still_open(tmp_path):
    path = tmp_path / "menus.json"
    path.write_text('{"used": {}, "layouts": {"Arranjo 1": [{"path": "a.exe"}]}}', "utf-8")
    memory = Memory(path)
    memory.load()
    assert memory.layouts == {"Arranjo 1": {"windows": [{"path": "a.exe"}]}}


def test_paste_goes_to_the_window_seen_on_that_side(rig):
    shell, system = rig
    bring = system.activate

    def activate(hwnd, minimized):
        bring(hwnd, minimized)
        system.front = hwnd

    system.activate = activate
    system.open = [
        AppWindow(window(10, frame=(0, 0, 960, 1040)), "Word", WORD),
        AppWindow(window(20, frame=(960, 0, 1920, 1040)), "Zen", ZEN),
        AppWindow(window(40, frame=(1000, 100, 1900, 900)), "Coberta", ZEN),
        AppWindow(window(30, frame=(-2000, 0, -900, 900)), "Spotify", MUSIC),
    ]
    shell.run("paste:right")
    done(shell)
    assert system.active == [20] and system.sent == chord("ctrl+v")
    system.front, system.sent = 10, []
    shell.run("paste:left")  # não há outra neste monitor: vale a do vizinho
    done(shell)
    assert system.active == [20, 30] and system.sent == chord("ctrl+v")
    system.sent = []
    shell.run("paste:left")
    done(shell)
    assert system.sent == [] and "bandeja" in shell.said[-1]


def test_copy_never_interrupts_a_terminal(rig):
    shell, system = rig
    shell.run("copy:")
    done(shell)
    assert system.sent == chord("ctrl+c")
    system.open[0] = AppWindow(window(10), "Terminal", "C:\\x\\WindowsTerminal.exe")
    system.sent = []
    done(shell)
    shell.run("copy:")
    done(shell)
    assert system.sent == chord("ctrl+insert") != []
