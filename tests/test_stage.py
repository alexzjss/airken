from __future__ import annotations

import math

import pytest

from airken.config import StageConfig
from airken.gestures.poses import HOLD, POSES, Poses
from airken.stage import Stage, cards, fingers, hop
from airken.stage.reach import Reach
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    Context,
    EngineState,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    HandFrame,
    Mode,
    MoveTo,
    Option,
    ReleaseAll,
    RingEnd,
    RingMove,
    RingStart,
    Shortcut,
    StageView,
    Target,
    TargetSet,
    Zoom,
)
from airken.zones import zone_at
from gesture_hands import OPEN, POINT, TWO, Pose, View, joints, render

STATE = EngineState(Mode.POINTING, (0.5, 0.5))
UP, DOWN, LEFT, RIGHT = (0.0, -0.03), (0.0, 0.03), (-0.03, 0.0), (0.03, 0.0)


class Shell:
    def __init__(self):
        self.ran = []
        self.names = []

    def apps(self):
        return [Option("app:zen", "Zen"), Option("app:spotify", "Spotify")]

    def windows(self):
        return [Option(f"win:{n}", f"Janela {n}") for n in (1, 2, 3)]

    def layouts(self):
        return self.names

    def run(self, option_id):
        self.ran.append(option_id)

    def ask_levels(self):
        self.asked = True

    def level(self, name):
        return {"volume": 0.4}.get(name)

    def set_level(self, name, value):
        self.ran.append((name, round(value, 2)))


class Screen:
    """Botões conhecidos da tela inteira."""

    def __init__(self, *targets):
        self.found = TargetSet(0.0, targets)
        self.asked = 0

    def everywhere(self):
        return self.found

    def look_everywhere(self):
        self.asked += 1


class Rig:
    def __init__(self, *targets, **config):
        self.shell, self.screen = Shell(), Screen(*targets)
        self.stage = Stage(self.shell, self.screen, StageConfig(**config))
        self.heard, self.t = [], 1.0
        self.stage.on_listen = self.heard.append
        self.screen.found = TargetSet(self.t, targets)

    def do(self, *commands, after=0.05):
        self.t += after
        return list(self.stage.map(commands, STATE, self.t))

    def hold(self, seconds):
        out = []
        for _ in range(round(seconds / 0.05)):
            out += self.do()
        return out

    @property
    def view(self):
        return self.stage.view


def button(x, y, w=0.04, h=0.03):
    return Target(x - w / 2, y - h / 2, x + w / 2, y + h / 2)


def test_ring_runs_what_lies_in_the_direction_of_the_hand():
    rig = Rig()
    assert rig.do(RingStart(0.5, 0.5)) == []
    assert rig.view.kind == "ring" and rig.view.selected == -1
    rig.do(RingMove(*RIGHT))
    assert rig.view.options[rig.view.selected].label == "Zen"
    rig.do(RingEnd(*RIGHT))
    assert rig.shell.ran == ["app:zen"] and rig.view.kind == ""


def test_ring_stays_inside_the_screen():
    rig = Rig()
    rig.do(RingStart(0.99, 0.99))
    x, y = rig.view.center
    assert x < 0.9 and y < 0.8


def test_losing_the_hand_cancels_a_held_ring():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingMove(*RIGHT))
    assert rig.do(ReleaseAll()) == [ReleaseAll()]
    assert rig.view.kind == "" and rig.shell.ran == []


def test_quick_up_returns_to_the_previous_window():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5))
    rig.do(RingEnd(*UP))
    assert rig.shell.ran == ["win:2"]


def test_waiting_on_windows_opens_the_cards_and_the_hand_steps_through_them():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingMove(*UP))
    rig.hold(0.45)
    assert rig.view.kind == "grid" and rig.view.selected == 1
    rig.do(RingMove(UP[0] + 0.024, UP[1]))
    assert rig.view.selected == 2
    rig.do(RingEnd(UP[0] + 0.024, UP[1]))
    assert rig.shell.ran == ["win:3"]


def test_released_in_the_middle_the_ring_waits_for_a_click():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5))
    rig.do(RingEnd(0.0, 0.0))
    assert rig.view.sticky and rig.stage.moved_to == rig.view.center
    x, y = rig.view.center[0] + 0.14 / rig.stage.aspect, rig.view.center[1]
    rig.do(MoveTo(x, y))
    # O clique é do menu: nada chega ao Windows, nem o soltar
    assert rig.do(ButtonDown(x, y)) == [] and rig.do(ButtonUp(x, y)) == []
    assert rig.shell.ran == ["app:zen"]
    assert rig.do(ButtonDown(x, y)) == [ButtonDown(x, y)]


def test_a_loose_menu_accepts_a_flick_and_closes_alone():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingEnd(0.0, 0.0))
    assert rig.stage.can_flick
    rig.do(Flick(0.5, 0.5, *RIGHT, 0.6, 0.5))
    assert rig.shell.ran == ["app:zen"]
    rig.do(RingStart(0.5, 0.5), RingEnd(0.0, 0.0))
    rig.hold(7.5)
    assert rig.view.kind == ""


def test_volume_repeats_while_the_hand_stays():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingMove(*DOWN))
    rig.hold(0.4)  # Ações
    corner = (DOWN[0] - 0.022, DOWN[1] - 0.022)
    rig.do(RingMove(*corner))
    rig.hold(0.4)
    assert rig.view.title == "Central"
    rig.do(RingMove(corner[0], corner[1] - 0.03))
    rig.hold(1.0)
    ups = rig.shell.ran.count("act:volume_up")
    assert 3 <= ups <= 6
    rig.do(RingEnd(corner[0], corner[1] - 0.03))
    assert rig.shell.ran.count("act:volume_up") == ups  # soltar não soma mais um


def test_switched_off_the_ring_is_a_right_click():
    rig = Rig(ring=False)
    out = rig.do(RingStart(0.3, 0.4))
    assert out == [ButtonDown(0.3, 0.4, "right"), ButtonUp(0.3, 0.4, "right")]


def test_talking_starts_and_ends_with_the_fingers():
    rig = Rig()
    rig.stage.can_listen = True
    rig.do(RingStart(0.5, 0.5), RingMove(*LEFT))
    rig.hold(0.4)
    assert rig.view.kind == "listen" and rig.heard == ["start"]
    rig.do(RingEnd(*LEFT))
    assert rig.heard == ["start", "stop"] and rig.view.kind == ""


def test_a_fist_gives_up_talking():
    rig = Rig()
    rig.stage.can_listen = True
    rig.do(RingStart(0.5, 0.5), RingEnd(*LEFT))
    assert rig.view.sticky and rig.view.kind == "listen"
    assert rig.do(GrabStart(0.5, 0.5)) == [] and rig.do(GrabEnd(0.5, 0.5)) == []
    assert rig.heard == ["start", "discard"]


def test_speech_that_ends_while_holding_swallows_the_release():
    rig = Rig()
    rig.stage.can_listen = True
    rig.do(RingStart(0.5, 0.5), RingMove(*LEFT))
    rig.hold(0.4)
    rig.stage.heard()
    assert rig.view.kind == "" and rig.heard == ["start"]
    assert rig.do(RingMove(*RIGHT)) == [] and rig.do(RingEnd(*RIGHT)) == []
    assert rig.shell.ran == [] and rig.do(RingStart(0.5, 0.5)) == []
    assert rig.view.kind == "ring"


# --- perguntas ---


def asked(rig):
    answers = []
    rig.stage.ask("Enviar?", answers.append)
    return answers


def test_a_question_needs_a_held_pinch():
    rig = Rig()
    answers = asked(rig)
    assert rig.do(ButtonDown(0.5, 0.5)) == []
    rig.hold(0.2)
    rig.do(ButtonUp(0.5, 0.5))
    rig.hold(0.6)
    assert answers == []  # um toque não aprova
    rig.do(ButtonDown(0.5, 0.5))
    rig.hold(0.6)
    assert answers == [True]
    assert rig.do(ButtonUp(0.5, 0.5)) == []


def test_push_never_approves_and_pull_or_fist_refuse():
    rig = Rig()
    answers = asked(rig)
    rig.stage.gesture("push")
    assert answers == []
    rig.stage.gesture("pull")
    assert answers == [False]
    answers = asked(rig)
    rig.do(GrabStart(0.5, 0.5))
    assert answers == [False]


@pytest.mark.parametrize("end", ["time", "reset", "another"])
def test_a_question_left_alone_is_a_no(end):
    rig = Rig()
    answers = asked(rig)
    if end == "time":
        rig.hold(16)
    elif end == "reset":
        rig.stage.reset()
    else:
        asked(rig)
    assert answers == [False]


# --- saltos e etiquetas ---

ROW = [button(x, 0.5) for x in (0.2, 0.3, 0.4, 0.8)]


def test_short_flick_goes_to_the_next_and_a_long_one_lands_far():
    rig = Rig(*ROW)
    rig.do()
    assert rig.stage.can_flick
    out = rig.do(Flick(0.2, 0.5, 0.03, 0.0, 0.27, 0.5))
    assert out == [MoveTo(pytest.approx(0.3), pytest.approx(0.5), exact=True)]
    assert rig.stage.moved_to == (pytest.approx(0.3), pytest.approx(0.5))
    out = rig.do(Flick(0.2, 0.5, 0.10, 0.0, 0.76, 0.52))
    assert out[0].x == pytest.approx(0.8)


def test_old_or_missing_targets_leave_the_cursor_alone():
    rig = Rig(*ROW[:2])
    rig.do()
    assert not rig.stage.can_flick
    rig = Rig(*ROW)
    rig.hold(4)
    assert not rig.stage.can_flick and rig.screen.asked >= 3


def test_a_click_makes_what_was_seen_stale():
    rig = Rig(*ROW)
    rig.do(ButtonDown(0.5, 0.5), ButtonUp(0.5, 0.5))
    assert not rig.stage.can_flick


def test_number_clicks_its_button():
    rig = Rig(*ROW)
    rig.do()
    rig.stage.show("labels")
    assert rig.view.kind == "labels" and len(rig.view.boxes) == 4
    assert not rig.stage.choose_label(9)
    assert rig.stage.choose_label(4)
    out = rig.do()
    assert [type(c) for c in out] == [MoveTo, ButtonDown, ButtonUp]
    assert out[1].x == pytest.approx(0.8)


def test_press_clicks_where_the_cursor_is():
    rig = Rig()
    rig.do()
    rig.stage.press("left", 2)
    assert rig.do() == [ButtonDown(0.5, 0.5), ButtonUp(0.5, 0.5)] * 2


def test_neighbour_prefers_what_is_ahead():
    items = [button(0.5, 0.5), button(0.6, 0.52), button(0.55, 0.9), button(0.3, 0.5)]
    assert hop.neighbour(items, 0.5, 0.5, 1, 0, 1.78) == 1
    assert hop.neighbour(items, 0.5, 0.5, -1, 0, 1.78) == 3
    assert hop.neighbour(items, 0.5, 0.5, 0, 1, 1.78) == 2
    assert hop.neighbour(items, 0.5, 0.5, 0, -1, 1.78) == -1


# --- encaixes ---


def test_zone_shows_where_the_window_will_land():
    rig = Rig()
    rig.do(GrabStart(0.5, 0.5))
    rig.do(GrabMove(0.02, 0.5))
    assert rig.view.kind == "zone" and rig.view.title == "Metade esquerda"
    assert rig.do(GrabEnd(0.02, 0.5)) == [GrabEnd(0.02, 0.5, zone="left")]
    assert rig.view.kind == ""


def test_a_window_taken_at_the_top_is_not_maximized_until_it_leaves():
    rig = Rig()
    rig.do(GrabStart(0.5, 0.05), GrabMove(0.6, 0.0))
    assert rig.do(GrabEnd(0.6, 0.0))[0].zone == ""
    rig.do(GrabStart(0.5, 0.05), GrabMove(0.5, 0.4), GrabMove(0.5, 0.0))
    assert rig.do(GrabEnd(0.5, 0.0))[0].zone == "full"


def test_waiting_at_the_edge_offers_the_other_screen_only_if_there_is_one():
    for sides, zone in ((frozenset(), "left"), (frozenset({"left"}), "screen-left")):
        rig = Rig()
        rig.stage.neighbours = sides
        rig.do(GrabStart(0.5, 0.5))
        for _ in range(25):
            rig.do(GrabMove(0.02, 0.5))
        assert rig.do(GrabEnd(0.02, 0.5))[0].zone == zone


def test_middle_and_close_corner_are_free():
    assert zone_at(0.5, 0.5) == "" and zone_at(0.99, 0.01) == ""
    assert zone_at(0.5, 0.02) == "full" and zone_at(0.98, 0.95) == "bottom-right"


@pytest.mark.parametrize("count", range(1, 13))
def test_cards_fit_the_screen_without_touching(count):
    found = cards(count)
    assert len(found) == count
    for i, a in enumerate(found):
        assert 0 <= a.x0 < a.x1 <= 1 and 0 <= a.y0 < a.y1 <= 1
        for b in found[i + 1 :]:
            assert a.x1 < b.x0 or b.x1 < a.x0 or a.y1 < b.y0 or b.y1 < a.y0


# --- mão ---


def frames(pose, seconds, scale=lambda s: 1.6, start=10.0):
    for i in range(round(seconds * 30)):
        view = View(scale=scale(i / 30))
        yield HandFrame(i, start + i / 30, view.aspect, (render(joints(pose), (0.5, 0.5), view),))


@pytest.mark.parametrize(("end", "name"), [(2.4, "push"), (1.1, "pull"), (1.7, "")])
def test_reach_reads_the_hand_growing_or_shrinking(end, name):
    def scale(s):
        return 1.6 + (end - 1.6) * min(max((s - 0.8) / 0.3, 0), 1)

    reach = Reach()
    found = [g for f in frames(POINT, 2, scale) if (g := reach.update(f))]
    assert found == ([name] if name else [])


HORNS = Pose((0.0, 0.95, 0.95, 0.0), (0.0, 0.0, -0.014), 10)


def test_free_pose_fires_once_after_holding():
    poses = Poses()
    out = [poses.update(f, frozenset(POSES)) for f in frames(HORNS, 1.5)]
    fired = [i / 30 for i, (name, _) in enumerate(out) if name]
    assert len(fired) == 1 and math.isclose(fired[0], HOLD, abs_tol=0.05)
    assert out[-1] == ("", True)


@pytest.mark.parametrize("pose", [OPEN, POINT, TWO])
def test_everyday_poses_are_not_free_poses(pose):
    poses = Poses()
    assert not any(any(poses.update(f, frozenset(POSES))) for f in frames(pose, 1.0))


def test_unwanted_pose_is_left_to_the_engine():
    poses = Poses()
    assert not any(any(poses.update(f, frozenset({"pinky"}))) for f in frames(HORNS, 1.0))


def test_context_changes_the_actions():
    from airken.types import Scene

    rig = Rig()
    rig.t += 0.05
    rig.stage.map((RingStart(0.5, 0.5), RingEnd(*DOWN)), STATE, rig.t, Context(Scene.BROWSER))
    assert "Nova aba" in [o.label for o in rig.view.options]


def test_what_opens_while_control_was_off_still_gets_its_time():
    rig = Rig()
    rig.stage.show("windows")
    rig.do(after=600)
    assert rig.view.kind == "grid"
    rig.stage.close()
    answers = asked(rig)
    rig.do(after=600)
    assert answers == [] and rig.view.kind == "ask"


def test_turning_the_hand_changes_the_volume_from_where_it_was():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingMove(0, 0, 8))
    assert rig.view.kind == "ring"
    rig.do(RingMove(0.004, 0, 22))
    assert rig.view.kind == "dial" and rig.view.title == "Volume"
    rig.do(RingMove(0.004, 0, 22))
    assert rig.shell.ran == [] and rig.view.reading == "40%"
    rig.do(RingMove(0.004, 0, 52))
    assert rig.shell.ran == [("volume", 0.61)] and rig.view.reading == "61%"
    rig.do(RingMove(0.004, 0, 200))
    rig.do(RingMove(0.004, 0, 180))  # passou do fim: voltar responde na hora
    assert rig.view.reading == "86%"
    assert rig.do(RingEnd(0.004, 0)) == [] and rig.view.kind == ""


def test_moving_aside_switches_the_knob_and_steps_reach_windows():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingMove(0, 0, -21))
    rig.do(RingMove(0.045, 0, -21))
    assert rig.view.title == "Brilho" and rig.view.reading == "–"
    rig.do(RingMove(0.09, 0, -21))
    assert rig.view.title == "Zoom"
    assert rig.do(RingMove(0.09, 0, 8)) == [Zoom(2.0)]
    assert rig.do(RingMove(0.09, 0, -6)) == [Zoom(-1.0)]
    rig.do(RingMove(0.135, 0, -6))
    assert rig.view.title == "Tempo"
    out = rig.do(RingMove(0.135, 0, -31), after=0.2)
    out += rig.do(RingMove(0.135, 0, -31), after=0.2)
    assert out == [Shortcut(Action.SEEK_BACK)] * 2
    rig.stage.gesture("pull")
    assert rig.view.kind == "dial"
    rig.do(ReleaseAll())
    assert rig.view.kind == ""


def test_a_hand_already_choosing_does_not_open_the_dial():
    rig = Rig()
    rig.do(RingStart(0.5, 0.5), RingMove(0.04, 0, 30))
    assert rig.view.kind == "ring"
    off = Rig(dial=False)
    off.do(RingStart(0.5, 0.5), RingMove(0, 0, 40))
    assert off.view.kind == "ring"


# --- objetos e desenho ---


def test_a_flick_throws_what_is_in_the_hand():
    rig = Rig(button(0.6, 0.5), button(0.7, 0.5), button(0.8, 0.5))
    asked = []
    rig.stage.on_object = asked.append
    throw = Flick(0.5, 0.5, 0.06, 0.01, 0.9, 0.55)
    rig.do(throw)
    assert asked == []  # de mãos vazias, é um pulo comum
    rig.stage.carrying = True
    out = rig.do(throw)
    assert asked == ["right"] and out == [MoveTo(0.5, 0.5, exact=True)]
    rig.do(Flick(0.5, 0.5, 0.01, -0.06, 0.5, 0.2))
    rig.do(Flick(0.5, 0.5, -0.02, 0.0, 0.4, 0.5))  # curto: só mirando
    assert asked == ["right", "up"]


def test_tray_pastes_the_chosen_item():
    rig = Rig()
    asked = []
    rig.stage.on_object = asked.append
    rig.stage.show("tray")
    assert rig.view.title == "Bandeja vazia"
    rig.stage.tray = lambda: [Option("tray:7", "a", "text"), Option("tray:4", "b", "text")]
    rig.stage.show("tray")
    box = rig.view.boxes[1]
    at = ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2)
    rig.do(MoveTo(*at), ButtonDown(*at), ButtonUp(*at))
    assert asked == ["4"] and rig.view.kind == "" and rig.shell.ran == []


def test_drawing_keeps_everything_away_from_the_windows_below():
    rig = Rig()
    rig.stage.show("draw")
    ink = rig.stage.ink
    out = rig.do(ButtonDown(0.2, 0.2), MoveTo(0.3, 0.3), MoveTo(0.4, 0.3), ButtonUp(0.4, 0.3))
    assert out == [MoveTo(0.3, 0.3, exact=True), MoveTo(0.4, 0.3, exact=True)]
    assert [len(s) for s in ink.done] == [3] and rig.view.kind == "draw"
    assert not rig.stage.open  # as poses seguem valendo: é com uma que se sai
    before = rig.view
    rig.do(ButtonDown(0.5, 0.5), ButtonUp(0.5, 0.5))
    assert rig.view != before and len(ink.done) == 2
    rig.hold(20)
    assert rig.view.kind == "draw"  # pensar entre um risco e outro não fecha
    assert rig.do(GrabStart(0.5, 0.5), GrabMove(0.6, 0.5), GrabEnd(0.6, 0.5)) == []
    assert ink.empty and rig.view.kind == "draw"
    rig.do(ButtonDown(0.2, 0.2), ButtonUp(0.2, 0.2))
    rig.stage.show("draw")
    assert rig.view.kind == "" and ink.empty
    assert rig.do(ButtonDown(0.2, 0.2)) == [ButtonDown(0.2, 0.2)]


def test_emergency_stop_wipes_the_drawing():
    rig = Rig()
    rig.stage.show("draw")
    rig.do(ButtonDown(0.2, 0.2), MoveTo(0.3, 0.3))
    rig.stage.reset()
    assert rig.stage.ink.empty and rig.view.kind == ""


# --- foco que salta ---


def grid():
    return [button(x / 6, y / 4) for x in range(1, 6) for y in range(1, 4)]


def test_the_focus_walks_only_where_the_content_is_known():
    rig = Rig(*grid())
    rig.do()
    assert rig.stage.can_step
    bar = Rig(*[button(x / 20, 0.98, h=0.02) for x in range(1, 15)])
    bar.do()
    assert not bar.stage.can_step  # só a barra de tarefas: aparece o cursor


def test_after_a_click_the_focus_still_walks_while_the_screen_is_read():
    rig = Rig(*grid())
    rig.do()
    assert rig.stage.can_step
    rig.do(ButtonUp(2 / 6, 0.5))
    assert rig.stage.can_step
    rig.do(Flick(2 / 6, 0.5, 0.02, 0.0, 0.4, 0.5))
    assert rig.stage.moved_to == pytest.approx((3 / 6, 0.5))
    rig.hold(2.0)
    assert not rig.stage.can_step


def test_near_finds_the_element_where_the_face_points():
    rig = Rig(*grid())
    rig.do()
    assert rig.stage.near((0.8, 0.3)) == pytest.approx((5 / 6, 0.25))
    assert Rig().stage.near((0.8, 0.3)) == (0.8, 0.3)


def test_a_lent_view_gives_way_to_menus():
    rig = Rig()
    view = StageView("zone", "Segure para capturar", boxes=(button(0.5, 0.5),))
    rig.stage.lend(view)
    assert rig.view is view
    rig.stage.pick(Option("do:main", "Menu", menu="main"))
    assert rig.view.kind == "ring"
    rig.stage.close()
    rig.stage.lend(None)
    assert rig.view.kind == ""


def test_finger_cards_follow_the_order_of_the_hand():
    row, back = fingers(5, False), fingers(5, True)
    assert row[0].x0 < row[4].x0 and row == back[::-1] and 0 < row[0].x0 and row[4].x1 < 1
