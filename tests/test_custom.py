"""Personalizar: aparência, lugares do anel e macros."""

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from airken.config import Config, LookConfig
from airken.desktop.keys import KeyWatcher, Listener
from airken.desktop.shell import KEYS, NullShell
from airken.macro import OPENING, Press, Recording, Runner, seconds
from airken.mine import MOST_MACROS, MOST_STEPS, Macro, Mine
from airken.stage import Stage, menus
from airken.types import EngineState, Mode, Option, RingEnd, RingMove, RingStart
from airken.ui import theme
from airken.ui.actions import name_of
from airken.ui.macros import step_name
from airken.ui.panel import ControlPanel
from airken.ui.ring_editor import pack, unpack
from airken.voice.commands import understand

STATE = EngineState(Mode.CHOOSING, (0.5, 0.5))


class Shell(NullShell):
    def __init__(self):
        self.ran = []

    def apps(self):
        return [Option("app:C:\\zen.exe", "Zen", path="C:\\zen.exe"), Option("app:music", "Música")]

    def run(self, option_id):
        self.ran.append(option_id)


@pytest.fixture(autouse=True)
def look():
    QApplication.instance() or QApplication([])
    yield
    theme.apply(LookConfig())


@pytest.fixture
def panel(tmp_path):
    panel = ControlPanel(Config(), Mine(tmp_path / "mine.json"), Shell())
    panel.show()
    panel.show_custom()
    yield panel
    panel.close()


# --- aparência ---


def contrast(a, b):
    def light(code):
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                 for c in QColor(code).getRgbF()[:3]]  # fmt: skip
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("accent", [*theme.ACCENTS, "#1020ff", "#000000", "#300000", "#ffff00"])
def test_any_accent_stays_readable_and_apart_from_warnings(accent):
    theme.apply(LookConfig(accent=accent))
    assert contrast(theme.ACCENT, theme.BG) > 4.5
    assert contrast(theme.INK, theme.ACCENT) > 4.5  # texto sobre o botão cheio
    assert contrast(theme.TEXT, theme.PRESSED) > 4.5 and contrast(theme.TEXT, theme.ON) > 4.5
    assert len({theme.ACCENT, theme.WARN, theme.RECORD}) == 3
    assert theme.ACCENT in theme.style()


def test_the_arrow_of_the_lists_is_shipped():
    from pathlib import Path

    assert Path(theme.ARROW).is_file()
    recipe = Path(__file__).parents[1] / "tools/windows/airken.spec"
    assert "ui/arrow.svg" in recipe.read_text("utf-8")


def test_strange_values_in_the_file_do_not_break_the_look():
    theme.apply(LookConfig(accent="red; } QWidget {", size=9.0, glass=0.0, motion="?"))
    assert theme.ACCENT == theme.ACCENTS["blue"][1]
    assert (theme.SCALE, theme.GLASS, theme.MOTION) == (1.5, 0.5, "full")
    assert theme.apply(LookConfig()) and not theme.apply(LookConfig())


def test_the_page_changes_everything_at_once(panel):
    page, told = panel.custom_page.look, []
    panel.look_changed.connect(lambda: told.append(theme.ACCENT))
    gold = next(swatch for swatch in page.swatches if swatch.accent == "gold")
    gold.click()
    assert panel.config.look.accent == "gold" and told == [theme.ACCENTS["gold"][1]]
    assert theme.ACCENTS["gold"][1] in panel.styleSheet()
    page.size.setValue(130)
    page.motion.setCurrentIndex(page.motion.findData("none"))
    page.motion.activated.emit(page.motion.currentIndex())
    assert (theme.SCALE, theme.MOTION) == (1.3, "none")
    page.reset.click()
    assert panel.config.look == LookConfig() and theme.SCALE == 1.0
    assert page.size.value() == 100 and page.swatches[0].isChecked()


def test_own_colour_gets_its_swatch(panel):
    page = panel.custom_page.look
    assert page.custom.isHidden()
    page._on_colour("#8040c0")
    assert not page.custom.isHidden() and page.custom.isChecked()


# --- anel ---


def hold(stage, dx, dy, t=1.0):
    stage.map([RingStart(0.5, 0.5)], STATE, t)
    stage.map([RingMove(dx, dy)], STATE, t + 0.1)
    return stage.map([RingEnd(dx, dy)], STATE, t + 0.2)


def test_ring_follows_what_was_chosen_and_the_rest_stays_automatic():
    shell, mine, objects = Shell(), Mine(), []
    stage = Stage(shell)
    stage.on_object = objects.append
    stage.rings = lambda menu: {
        slot: menus.option_of(action, mine.names())
        for slot, action in mine.rings.get(menu, {}).items()
    }
    mine.add_macro("Bom dia", ("key:f5",))
    mine.set_slot("main", menus.LEFT, "macro:1")
    mine.set_slot("main", menus.UP, "")
    mine.set_slot("main", menus.UP_RIGHT, "do:panel")
    stage.map([RingStart(0.5, 0.5)], STATE, 0.0)
    ring = stage.view.options
    assert ring[menus.LEFT].label == "Bom dia" and ring[menus.LEFT].glyph == "macro"
    assert ring[menus.UP] == menus.EMPTY and ring[menus.RIGHT].label == "Zen"
    stage.reset()
    hold(stage, -0.03, 0.0)
    hold(stage, 0.0, -0.03, 5.0)  # vazio: não há o que escolher
    stage.close()
    hold(stage, 0.022, -0.022, 9.0)
    assert shell.ran == ["macro:1"] and objects == ["panel"]


def test_bigger_menus_still_fit_and_are_hit_where_drawn():
    stage = Stage(Shell())
    stage.size = 1.5
    stage.show("actions")
    stage.close()
    stage._pointer = (0.0, 0.0)
    stage.show("actions")
    x, y = stage.view.center
    assert y >= 0.3 and x * stage.aspect >= 0.3
    assert stage._under(x, y - 0.145 * 1.5) == menus.UP
    assert stage._under(x, y - 0.05) == -1  # perto do centro fecha, na mesma proporção


def test_every_action_offered_has_a_name_and_an_icon():
    from airken.ui import icons
    from airken.ui.actions import ACTIONS

    for text, action in ACTIONS[1:]:
        option = menus.option_of(action, {})
        assert option.label and option.glyph in icons.SHAPES, (text, option)


def test_dragging_puts_swaps_and_removes(panel):
    page = panel.custom_page.ring
    mine = page.mine
    page.drop(2, "key:ctrl+c", -1)
    assert mine.rings["main"] == {2: "key:ctrl+c"} and page.canvas.slot == 2
    page.drop(0, "key:ctrl+c", 2)  # troca com Janelas
    assert mine.rings["main"] == {2: "do:windows", 0: "key:ctrl+c"}
    page.drop(5, "app:music", 1)
    assert mine.labels["app:music"] == "Música"  # o nome segue o programa que virou fixo
    page.choices.taken.emit(0)
    assert mine.rings["main"][0] == ""
    page.box.chosen.emit(None)
    assert 0 not in mine.rings["main"]
    page.reset.click()
    assert "main" not in mine.rings and page.canvas.options[0].id == "do:windows"
    assert unpack(pack("text:a|b", 3)) == ("text:a|b", 3)


def test_the_ring_editor_works_by_keyboard_and_click(panel):
    page = panel.custom_page.ring
    panel.custom_page.tabs.setCurrentWidget(page)
    page.menu_buttons["actions"].click()
    canvas = page.canvas
    QTest.keyClick(canvas, Qt.Key.Key_Right)
    assert canvas.slot == 1 and page.where.text() == "EM CIMA À DIREITA"
    QTest.keyClick(canvas, Qt.Key.Key_Delete)
    assert page.mine.rings["actions"] == {1: ""}
    for slot in range(8):
        assert canvas.slot_at(canvas.spot(slot)) == slot
    assert canvas.slot_at(QPointF(canvas.width() / 2, canvas.height() / 2)) == -1


# --- macros ---


def test_macros_and_rings_survive_and_a_removed_one_leaves_nothing(tmp_path):
    mine = Mine(tmp_path / "mine.json")
    made = mine.add_macro("  Bom dia ", ("app:a", "wait:2"))
    mine.change_macro(made.id, name="Manhã", steps=("app:a", "text:olá\nvocê"))
    mine.set_slot("main", 3, made.id)
    gesture = mine.add("Telefone", (0.0,), action=made.id)
    mine.add_app("a.exe", "A")
    mine.set_rule("a.exe", gesture.id, made.id)
    again = Mine(tmp_path / "mine.json")
    assert again.macros == (Macro(made.id, "Manhã", ("app:a", "text:olá\nvocê")),)
    assert again.rings == {"main": {3: made.id}}
    again.remove_macro(made.id)
    assert again.rings == {"main": {}} and again.gestures[0].action == ""
    assert again.rules("a.exe").actions == {gesture.id: ""}
    while again.add_macro("x"):
        pass
    assert len(again.macros) == MOST_MACROS
    again.change_macro("macro:1", steps=("key:a",) * 100)
    assert len(again.macro("macro:1").steps) == MOST_STEPS


class Desk:
    """Um PC de mentira: o programa aberto leva um tempo para vir à frente."""

    def __init__(self):
        self.did, self.front = [], "antes.exe"

    def act(self, step):
        self.did.append((step, self.front))
        if step.startswith("app:"):
            threading.Timer(0.15, lambda: setattr(self, "front", "novo.exe")).start()


def finish(runner):
    end = time.monotonic() + 5
    while runner.running:
        assert time.monotonic() < end
        time.sleep(0.01)


def test_a_macro_waits_for_the_program_before_typing(monkeypatch):
    monkeypatch.setattr("airken.macro.SETTLED", 0.02)
    desk, said = Desk(), []
    runner = Runner(desk.act, lambda: desk.front, said.append)
    steps = ("app:novo", "text:oi", "macro:1", "wait:0.01", "key:enter")
    assert runner.run(Macro("macro:1", "Oi", steps))
    finish(runner)
    assert desk.did == [("app:novo", "antes.exe"), ("text:oi", "novo.exe"),
                        ("key:enter", "novo.exe")]  # fmt: skip
    assert said == ["Oi"] and OPENING > 1


def test_asking_again_or_the_emergency_key_stops_it():
    desk = Desk()
    runner = Runner(desk.act, lambda: desk.front)
    slow = Macro("macro:1", "Lenta", ("wait:30", "key:a"))
    assert runner.run(slow) and not runner.run(slow)
    finish(runner)
    runner.run(slow)
    runner.stop()
    finish(runner)
    assert desk.did == []


def test_a_step_that_fails_is_told():
    said = []
    runner = Runner(lambda step: 1 / 0, lambda: "", said.append)
    runner.run(Macro("macro:1", "Ruim", ("key:a", "key:b")))
    finish(runner)
    assert said[-1] == "A macro parou no meio"
    assert seconds("abc") == 0.0 and seconds("999") == 60.0


def type_all(recording, text, t=0.0, step=0.05):
    for char in text:
        t += step
        recording.press(Press(char if char in KEYS else "", text=char, t=t))
    return t


def test_recording_turns_keys_into_steps():
    recording = Recording()
    recording.press(Press("s", frozenset({"win"}), t=0.0))
    recording.press(Press("tab", frozenset({"alt"}), t=0.3))
    recording.opened("C:\\zen.exe")
    recording.press(Press("t", frozenset({"ctrl"}), t=2.0))
    t = type_all(recording, "ola")
    recording.press(Press("back", t=t + 0.1))
    recording.press(Press("", text="´", dead=True, t=t + 0.2))
    recording.press(Press("a", text="a", t=t + 0.3))
    recording.press(Press("2", frozenset({"ctrl", "alt"}), text="²", t=t + 0.4))  # AltGr
    recording.press(Press("enter", text="", t=t + 0.5))
    recording.press(Press("left", frozenset({"shift"}), t=t + 3.6))
    assert recording.finish() == (
        "key:win+s", "app:C:\\zen.exe", "key:ctrl+t", "text:olá²", "key:enter", "wait:3",
        "key:shift+left",
    )  # fmt: skip


@pytest.mark.parametrize(
    ("accent", "letter", "want"),
    [("~", "a", "ã"), ("^", "E", "Ê"), ("´", " ", "´"), ("~", "x", "~x"), ("¨", "u", "ü")],
)
def test_accents_are_joined_as_typed(accent, letter, want):
    recording = Recording()
    recording.press(Press("", text=accent, dead=True))
    recording.press(Press("", text=letter))
    assert recording.finish() == (f"text:{want}",)


def test_listener_knows_modifiers_and_leaves_airken_keys_out():
    seen = []
    listener = Listener(seen.append)
    listener.feed(0xA2, True, "", False, 0)  # Ctrl esquerdo
    listener.feed(KEYS["c"], True, "", False, 0)
    listener.feed(KEYS["c"], False, "", False, 0)
    listener.feed(0xA2, False, "", False, 0)
    listener.feed(KEYS["f8"], True, "", False, 0)
    listener.feed(0x5B, True, "", False, 0)
    listener.feed(0x5B, False, "", False, 0)
    listener.feed(0xBA, True, "ç", False, 0)
    assert [(p.name, set(p.held), p.text) for p in seen] == [
        ("c", {"ctrl"}, ""), ("win", set(), ""), ("", set(), "ç"),
    ]  # fmt: skip
    assert isinstance(KeyWatcher(seen.append).active, bool)


def test_macros_are_built_by_hand(panel, monkeypatch):
    page, mine = panel.custom_page.macros, panel.custom_page.macros.mine
    assert page.pages.currentIndex() == 0
    page.new_button.click()
    page.name.setText("Bom dia")
    page.name.editingFinished.emit()
    page.add_action.chosen.emit("key:ctrl+t")
    monkeypatch.setattr("airken.ui.macros.QInputDialog.getDouble", lambda *a: (1.5, True))
    page.add_wait.click()
    monkeypatch.setattr("airken.ui.macros.QInputDialog.getMultiLineText", lambda *a: ("oi", True))
    page.add_text.click()
    assert mine.macros == (Macro("macro:1", "Bom dia", ("key:ctrl+t", "wait:1.5", "text:oi")),)
    assert "senhas" in page.note.text() and page.list.item(0).text() == "Bom dia"
    monkeypatch.setattr("airken.ui.macros.QInputDialog.getDouble", lambda *a: (3.0, True))
    page._on_edit(page.steps.item(1))
    page.steps.setCurrentRow(0)
    page.drop_step.click()
    assert mine.macros[0].steps == ("wait:3", "text:oi")
    asked = []
    panel.macro_requested.connect(asked.append)
    page.test_button.click()
    panel.config.stage.horns = "macro:1"
    page.remove_button.click()
    assert asked == ["macro:1"] and mine.macros == () and panel.config.stage.horns == ""


def test_reordering_is_kept(panel):
    page = panel.custom_page.macros
    page.mine.add_macro("x", ("key:a", "key:b", "key:c"))
    page.reload()
    page.steps.model().moveRow(page.steps.rootIndex(), 2, page.steps.rootIndex(), 0)
    assert page.mine.macros[0].steps == ("key:c", "key:a", "key:b")


def test_names_of_steps():
    mine = Mine()
    mine.add_macro("Bom dia")
    mine.name_action("app:C:\\zen.exe", "Zen")
    assert step_name("app:C:\\zen.exe", mine) == "Abrir Zen"
    assert step_name("app:C:\\x\\Code.exe", mine) == "Abrir Code"
    assert step_name("wait:1.5", mine) == "Esperar 1,5 s"
    assert step_name("key:ctrl+t", mine) == "Apertar Ctrl + T"
    assert name_of("macro:1", mine) == "Macro “Bom dia”" and name_of("macro:9", mine)


@pytest.mark.parametrize("said", ["roda bom dia", "rode a macro Bom dia", "macro bom dia"])
def test_macros_by_voice(said):
    intent = understand(said)
    assert (intent.kind, intent.value) == ("macro", "bom dia")


def test_escape_and_the_back_button_leave_the_page(panel):
    assert panel.views.currentWidget() is panel.custom_page
    panel._escape()
    assert panel.views.currentWidget() is panel.body and not panel.custom_button.isChecked()
    panel.custom_button.click()
    panel.gestures_button.click()
    assert panel.views.currentWidget() is panel.gestures_page
    assert not panel.custom_button.isChecked()
