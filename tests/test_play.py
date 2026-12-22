"""Cola na tela, estatísticas de uso e jogos de treino."""

import math
import os
import random
from dataclasses import replace
from datetime import date, timedelta

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import gesture_hands as sim
from airken import cheat
from airken.catalog import BY_ID
from airken.config import Config, GestureConfig, StageConfig
from airken.games import AGAIN, GAMES, SIZES, Aim, Fit, Flicks
from airken.mine import Mine, OwnGesture
from airken.stage import Stage
from airken.types import (
    ButtonDown,
    ButtonUp,
    Context,
    EngineState,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    Mode,
    Option,
    RingEnd,
    RingMove,
    RingStart,
    Scene,
    ScrollStart,
    StageView,
)
from airken.ui.game import GameWindow
from airken.ui.panel import ControlPanel
from airken.ui.stage import StageWindow
from airken.usage import Usage
from airken.voice.commands import understand
from gesture_hands import Sim

POINTING = EngineState(Mode.POINTING, (0.5, 0.5))

# --- cola ---


def shown(context, config=None, own=(), presenting=False, act=None):
    config = config or Config()
    action = act or (lambda gesture: getattr(config.stage, gesture, "own"))
    return cheat.cheat(context, config, action, lambda a: f"<{a}>", own, presenting)


@pytest.mark.parametrize("scene", Scene)
def test_every_program_gets_a_short_list_of_known_gestures(scene):
    for context in (Context(scene), Context(scene, editing=True)):
        for presenting in (False, True):
            found = shown(context, presenting=presenting)
            ids = [option.id for option in found]
            assert 4 <= len(ids) <= 8 and len(set(ids)) == len(ids)
            assert all(gesture in BY_ID for gesture in ids)
            assert cheat.title(context, presenting)


def test_the_list_follows_the_program_and_what_is_on():
    assert "volume" in shown(Context(Scene.VIDEO))[0].label
    assert shown(Context(editing=True))[1].label == "Dita o texto"
    config = Config()
    config.big.palm = config.stage.ring = False
    ids = {o.id for o in shown(Context(Scene.VIDEO), config)}
    assert not ids & {"arm", "palm", "ring"}
    config.big.context = False  # dois dedos só rolam
    assert shown(Context(Scene.VIDEO), config)[0].label == "Rola a página"


def test_chosen_poses_show_the_action_of_this_program():
    own = (OwnGesture("own:1", "Joinha", "key:f5", ()),)
    act = {"horns": "", "three": "key:ctrl+c", "pinky": "", "own:1": "key:f5"}.get
    found = {o.id: o.label for o in shown(Context(), own=own, act=act)}
    assert found["three"] == "<key:ctrl+c>" and found["own:1"] == "<key:f5>"
    assert "horns" not in found


class NoShell:
    def __init__(self):
        self.ran = []

    def apps(self):
        return [Option("app:a", "A")]

    def windows(self):
        return []

    def layouts(self):
        return []

    def run(self, option_id):
        self.ran.append(option_id)

    def ask_levels(self):
        pass

    def level(self, name):
        return None

    def set_level(self, name, value):
        pass


def staged(**config):
    stage = Stage(NoShell(), config=StageConfig(**config))
    stage.cheat = lambda context, presenting: ("Aqui", (Option("click", "Clica"),))
    return stage


def wait(stage, start, end):
    for i in range(round((end - start) * 10) + 1):
        stage.map([], POINTING, start + i / 10)


def test_holding_the_ring_still_shows_the_list_and_moving_goes_back():
    stage = staged()
    stage.map([RingStart(0.5, 0.5)], POINTING, 1.0)
    wait(stage, 1.0, 2.5)
    assert stage.view.kind == "ring"
    stage.map([RingMove(0.003, 0.0)], POINTING, 2.9)
    assert stage.view.kind == "help" and stage.view.options[0].id == "click"
    stage.map([RingMove(0.03, 0.0)], POINTING, 3.1)  # para a direita: o primeiro programa
    assert stage.view.kind == "ring" and stage.view.options[stage.view.selected].id == "app:a"
    stage.map([RingEnd(0.03, 0.0)], POINTING, 3.2)
    assert stage._shell.ran == ["app:a"]


def test_letting_go_of_the_list_closes_it_and_runs_nothing():
    stage = staged()
    stage.map([RingStart(0.5, 0.5)], POINTING, 1.0)
    wait(stage, 1.0, 3.0)
    assert stage.view.kind == "help"
    stage.map([RingEnd(0.0, 0.0)], POINTING, 3.4)
    assert stage.view.kind == "" and stage._shell.ran == []
    quiet = staged(help=False)
    quiet.map([RingStart(0.5, 0.5)], POINTING, 1.0)
    wait(quiet, 1.0, 6.0)
    assert quiet.view.kind == "ring"


def test_the_list_can_be_asked_for_and_waits_to_be_read():
    assert understand("o que eu posso fazer").value == "help"
    stage = staged()
    stage.map([], POINTING, 1.0)
    stage.show("help")
    wait(stage, 1.0, 20.0)
    assert stage.view.kind == "help" and stage.view.sticky
    stage.map([ButtonDown(0.5, 0.5, "left"), ButtonUp(0.5, 0.5, "left")], POINTING, 20.5)
    assert stage.view.kind == ""
    stage.show("help")
    stage.show("help")
    assert stage.view.kind == ""


def test_the_list_is_painted_with_hands():
    app = QApplication.instance() or QApplication([])
    window = StageWindow(app.primaryScreen())
    window.set_view(StageView("help", "Aqui", options=shown(Context())))
    assert window._timer.isActive()
    full = window.grab().toImage()
    window.set_view(StageView("help"))
    assert window.grab().toImage() != full
    window.set_view(StageView())
    assert not window._timer.isActive()
    window.close()


# --- uso ---


def used(path=None, day=date(2026, 5, 10)):
    clock = [day]
    return Usage(path, lambda: clock[0]), clock


def test_counts_gestures_and_only_the_time_in_control(tmp_path):
    usage, clock = used(tmp_path / "usage.json")
    for i in range(61):
        usage.update((), POINTING, "", i / 30)
    for i in range(61, 200):
        usage.update((), EngineState(), "", i / 30)
    usage.update((ButtonDown(0, 0, "left"), ButtonDown(0, 0, "right")), POINTING, "", 50.0)
    usage.update((ScrollStart(),), POINTING, "", 50.01)
    for kind in ("dial", "dial", ""):
        usage.update((), POINTING, kind, 50.02)
    usage.count("own:3")
    total = usage.total(1)
    assert total.pop("seconds") == pytest.approx(2.0, abs=0.1)
    assert total == {"click": 1, "right": 1, "scroll": 1, "dial": 1, "own": 1}
    assert "flick" in usage.never() and "click" not in usage.never()
    clock[0] += timedelta(days=1)
    usage.count("palm")
    assert [day.get("palm", 0) for _, day in usage.days(3)] == [0, 0, 1]


def test_usage_stays_small_and_survives_a_bad_file(tmp_path):
    path = tmp_path / "usage.json"
    usage, clock = used(path)
    usage.count("click")
    usage.set_best("aim", 900)
    clock[0] += timedelta(days=95)
    usage.count("ring")
    usage.save()
    assert "2026-05-10" not in path.read_text()  # 90 dias, e só contagens
    again = Usage(path, lambda: clock[0])
    assert again.total(5) == {"ring": 1} and again.best("aim") == 900
    assert not again.set_best("aim", 900) and again.set_best("aim", 901)
    again.forget()
    assert Usage(path).best("aim") == 0
    path.write_text('{"days": {"ontem": 3}, "best": {}}')
    assert Usage(path).total(90) == {}


def test_nothing_is_counted_when_off():
    usage, _ = used()
    usage.enabled = False
    usage.update((ButtonDown(0, 0, "left"),), POINTING, "", 1.0)
    usage.count("palm")
    assert usage.total(1) == {}


# --- jogos ---


class Player:
    """Joga com um cursor perfeito, ou com os defeitos que o jogo deve notar."""

    def __init__(self, kind, **bad):
        self.game = GAMES[kind](16 / 9, random.Random(5))
        self.t, self.cursor, self.bad = 0.0, (0.5, 0.5), bad
        self.step()
        while self.game.view.phase != "play":
            self.step()

    def step(self, *commands, cursor=None, pinch=0.0):
        self.t += 1 / 30
        self.cursor = cursor or self.cursor
        shake = self.bad.get("shake", 0) * (-1) ** round(self.t * 30)
        seen = (self.cursor[0] + shake, self.cursor[1])
        self.game.feed(commands, EngineState(Mode.POINTING, seen, pinch=pinch), self.t)

    def travel(self, goal, frames=12):
        start = self.cursor
        for i in range(1, frames + 1):
            u = i / frames
            u = u * u * (3 - 2 * u)
            self.step(cursor=tuple(a + (b - a) * u for a, b in zip(start, goal, strict=True)))

    def rest(self):
        while self.game.view.phase == "play" and self.game.view.spot is None:
            self.step()

    def aim(self):
        while self.game.view.phase == "play":
            start, goal = self.cursor, self.game.view.spot
            along = self.bad.get("over", 1.0)
            parts = self.bad.get("parts", 1)
            for i in range(1, parts + 1):
                u = along * i / parts
                self.travel(tuple(a + (b - a) * u for a, b in zip(start, goal, strict=True)))
                for _ in range(6):
                    self.step()
            self.travel(goal, 8)
            for _ in range(8):
                self.step()
            for _ in range(self.bad.get("almost", 0)):
                for pinch in (0.3, 0.8, 0.2):
                    self.step(pinch=pinch)
            self.step(ButtonDown(*self.cursor, "left"), pinch=1.0)
            self.rest()
        return self.game


def test_a_good_player_is_left_alone():
    game = Player("aim").aim()
    assert game.view.phase == "done" and game.view.score > 100 * len(SIZES)
    assert game.tuned(GestureConfig()) == ({}, ())


@pytest.mark.parametrize(
    ("bad", "name", "sign"),
    [
        ({"over": 1.3}, "pointer_speed", -1),
        ({"parts": 4}, "pointer_speed", 1),
        ({"shake": 0.0025}, "steady", 1),
        ({"almost": 1}, "ease", 1),
    ],
)
def test_the_game_notices_what_gets_in_the_way(bad, name, sign):
    config = GestureConfig()
    changes, why = Player("aim", **bad).aim().tuned(config)
    assert set(changes) == {name} and len(why) == 1
    assert (changes[name] - getattr(config, name)) * sign > 0


def test_tuning_stops_at_the_limits():
    game = Player("aim", over=1.3, shake=0.0025, almost=1).aim()
    config = GestureConfig(pointer_speed=0.4, steady=0.9, ease=0.9)
    assert game.tuned(config) == ({}, ())


def test_a_miss_does_not_advance():
    player = Player("aim")
    player.step(ButtonDown(0.02, 0.02, "left"))
    view = player.game.view
    assert view.index == 0 and view.gained == -1 and view.score == 0


def flick(side, size=0.03):
    return Flick(0.5, 0.5, side[0] * size, side[1] * size, 0.5, 0.5)


def test_flicks_go_by_direction_and_forgive_the_hand_coming_back():
    player = Player("flick")
    side = player.game.view.arrow
    player.step(flick((-side[0], -side[1])))  # logo no começo: é a volta
    assert player.game.view.index == 0
    player.step(flick(side))
    assert player.game.view.index == 1 and player.game.view.score > 100
    while player.game.view.arrow is None:
        player.step()
    side = player.game.view.arrow
    player.step(flick((side[1], side[0])))
    assert player.game.view.index == 2 and player.game.view.combo == 0
    while player.game.view.phase == "play":
        player.step()  # parado: o tempo de cada seta acaba
    assert "rápido" in player.game.view.advice[0]


def test_blocks_must_be_grabbed_and_fit():
    player = Player("grab")
    view = player.game.view
    player.step(GrabStart(0.01, 0.01), GrabEnd(0.01, 0.01))
    assert not player.game.view.held
    x, y = view.spot[0] + 0.02, view.spot[1]
    player.step(GrabStart(x, y))
    assert player.game.view.held
    player.step(GrabMove(x + 0.1, y), GrabEnd(x + 0.1, y))
    assert player.game.view.index == 0  # soltou no meio do caminho
    x, y = player.game.view.spot
    sx, sy = view.slot
    player.step(GrabStart(x, y), GrabMove(sx, sy), GrabEnd(sx, sy))
    assert player.game.view.index == 1 and player.game.view.score > 0
    while player.game.view.phase == "play":
        player.rest()
        if player.game.view.phase == "play":
            (x, y), (sx, sy) = player.game.view.spot, player.game.view.slot
            player.step(GrabStart(x, y), GrabMove(sx, sy), GrabEnd(sx, sy))
    assert player.game.view.phase == "done"


def test_the_game_waits_for_a_hand_and_ends_with_a_choice():
    game = Aim(16 / 9)
    for i in range(100):
        game.feed((), EngineState(), i / 30)
    assert game.view.phase == "wait"
    player = Player("aim")
    player.aim()
    spot = ((AGAIN[0] + AGAIN[2]) / 2, (AGAIN[1] + AGAIN[3]) / 2)
    player.step(cursor=spot)
    assert player.game.view.hover == "again" and not player.game.view.choice
    player.step(ButtonDown(*spot, "left"))
    assert player.game.view.choice == "again"


@pytest.mark.parametrize("game", [Flicks, Fit])
def test_real_hands_can_play(game):
    """Os gestos que o motor reconhece são os que o jogo espera."""
    game, hand = game(16 / 9, random.Random(2)), Sim(noise=0.0008)
    done = [0]

    def feed():
        for t, command in hand.log[done[0] :]:
            game.feed((command,), replace(POINTING, cursor=hand.cursor), t)
        done[0] = len(hand.log)
        game.feed((), replace(POINTING, cursor=hand.cursor), hand.t)

    hand.arm()
    hand.go(sim.POINT, secs=0.3)
    hand.engine.can_flick = game.flicks
    while game.view.phase != "play":
        hand.hold(0.1)
        feed()
    for _ in range(3):
        before = game.view.index
        while game.view.arrow is None and game.view.spot is None:
            hand.hold(0.1)
            feed()
        if game.flicks:
            x, y = game.view.arrow
            hand.go(to=(hand.at[0] + 0.05 * x, hand.at[1] + 0.05 * y), secs=0.12)
            hand.hold(0.25)
        else:
            x, y = game.view.spot
            hand.engine.jump(x, y)
            hand.hold(0.2)
            hand.go(sim.FIST, secs=0.12)
            hand.hold(0.2)
            hand.engine.jump(*game.view.slot)
            hand.hold(0.1)
            assert any(isinstance(c, GrabStart) for _, c in hand.log)
            break
        feed()
        assert game.view.index == before + 1
    if game.flicks:
        assert game.view.score > 150


# --- telas ---


@pytest.fixture
def panel(tmp_path):
    QApplication.instance() or QApplication([])
    panel = ControlPanel(Config(), Mine(tmp_path / "mine.json"))
    panel.show()
    panel.show_custom()
    yield panel
    panel.close()


def test_the_page_shows_and_erases_the_usage(panel):
    page = panel.custom_page.progress
    page.usage = usage = Usage()
    panel.custom_page.tabs.setCurrentWidget(page)
    assert "Nada" in page.headline.text() and not page.forget_button.isEnabled()
    for i in range(200):
        usage.update((ButtonDown(0, 0, "left"),) if i % 50 == 0 else (), POINTING, "", i * 0.4)
    usage.set_best("flick", 1234)
    page.reload()
    assert page.headline.text() == "1 min" and page.top.rows == [("Clique", 4)]
    assert "1.234" in page._bests["flick"].text() and "hoje" not in page.tries.text()
    assert page.bars.accessibleDescription().endswith("1 min")
    page.bars.grab(), page.top.grab()
    page.forget_button.click()
    assert usage.total(14) == {} and "Nada" in page.headline.text()
    page.keep.click()
    assert panel.config.stage.usage is False


def test_games_need_the_phone_and_tuning_can_be_undone(panel):
    page, asked = panel.custom_page.progress, []
    page.play_requested.connect(asked.append)
    panel._update_enabled()
    page.play_buttons["aim"].click()
    page.set_ready(True)
    page.play_buttons["aim"].click()
    assert asked == ["aim"]
    panel.config.gestures.pointer_speed = 0.88
    page.set_tuned({"pointer_speed": 1.0}, ("Cursor mais lento",))
    page.undo_button.click()
    assert panel.config.gestures.pointer_speed == 1.0 and page.undo_button.isHidden()


@pytest.mark.parametrize("kind", GAMES)
def test_the_game_screen_paints_every_moment(kind):
    QApplication.instance() or QApplication([])
    window, left = GameWindow(), []
    window.resize(640, 360)
    window.left.connect(lambda: left.append(1))
    game = GAMES[kind](16 / 9)
    window.play(game, 100)
    pictures = [window.grab().toImage()]
    for i in range(80):
        game.feed((), POINTING, 1 + i / 30)
    window._tick()
    pictures.append(window.grab().toImage())
    game._show(phase="done", score=300, advice=("Assim",))
    window._tick()
    pictures.append(window.grab().toImage())
    assert pictures[0] != pictures[1] != pictures[2]
    QTest.keyClick(window, Qt.Key.Key_Escape)
    assert left == [1] and not window._timer.isActive()
    window.close()


def test_difficulty_is_worth_points():
    assert SIZES[0] > SIZES[-1] and math.isclose(SIZES[-1], 0.02)


def test_the_diary_shows_what_goes_wrong_often_and_offers_a_fix(panel):
    page, asked = panel.custom_page.progress, []
    page.usage = usage = Usage()
    page.fix_requested.connect(asked.append)
    for _ in range(6):
        usage.count("slip-click")
    usage.count("slip-ring")
    page.reload()
    line, text, button = page.slip_rows["slip-click"]
    assert not line.isHidden() and text.text().startswith("6 cliques")
    assert page.slip_rows["slip-ring"][0].isHidden()
    button.click()
    assert asked == ["slip-click"] and not button.isEnabled()
