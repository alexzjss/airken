"""O que a pessoa cria: gestos próprios, regras por programa, teclado no ar e apresentação."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication

import gesture_hands as sim
from airken import handmodel as model
from airken.config import BigConfig, Config, GestureConfig, StageConfig
from airken.desktop.shell import KEYS, App, NullShell, chord
from airken.gestures import own
from airken.gestures.poses import HOLD, Poses
from airken.handmodel import Pose, joints
from airken.mine import MOST, Mine
from airken.pipeline import Pipeline
from airken.stage import Stage
from airken.stage.keyboard import REPEAT_AFTER, AirKeyboard
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    Context,
    EngineState,
    Flick,
    GrabEnd,
    GrabStart,
    HandFrame,
    Mode,
    MoveTo,
    RingEnd,
    RingMove,
    RingStart,
    Scene,
    Shortcut,
)
from airken.ui.actions import ActionBox, ListDialog, chord_of, name_of
from airken.ui.panel import ControlPanel
from airken.words import suggest

PHONE = Pose((1, 1, 1, 0), (-0.09, -0.05, -0.01))  # polegar e mínimo
FOUR = Pose((0, 0, 0, 0), (0, 0, -0.02), 13)  # quatro dedos, polegar na palma
STATE = EngineState(Mode.POINTING, (0.5, 0.5))


def seen(pose, t=0.0, rng=None, **view):
    view = {"noise": 1.5 / 720 if rng is not None else 0, **view}
    hand = sim.render(joints(pose), (0.5, 0.5), sim.View(**view), rng)
    return HandFrame(0, t, 16 / 9, (hand,))


def shape(pose):
    frame = seen(pose)
    return own.describe(frame.hands[0], frame.aspect)


# --- reconhecer e aprender ---


@pytest.mark.parametrize("pose", [PHONE, FOUR])
@pytest.mark.parametrize(
    "view", [{}, dict(yaw=20), dict(roll=-20), dict(side="left"), dict(scale=0.9)]
)
def test_a_taught_pose_is_found_again_from_other_places(pose, view):
    rng, poses, fired = np.random.default_rng(3), Poses(), []
    for i in range(round(30 * (HOLD + 0.4))):
        frame = seen(pose, i / 30, rng, **view)
        fired.append(poses.update(frame, frozenset(), [("own:1", shape(pose))])[0])
    assert [f for f in fired if f] == ["own:1"]


def test_everyday_hands_never_fire_a_taught_pose():
    known = [("own:1", shape(PHONE)), ("own:2", shape(FOUR))]
    rng = np.random.default_rng(5)
    for poses in own.EVERYDAY.values():
        for pose in poses:
            for _ in range(20):
                frame = seen(pose, rng=rng)
                assert own.recognise(own.describe(frame.hands[0], frame.aspect), known) == ""


@pytest.mark.parametrize(
    ("pose", "name"),
    [(model.PINCH, "Pinça"), (model.FIST, "Mão fechada"), (model.LOOSE, "Mão relaxada")],
)
def test_poses_that_already_mean_something_are_refused(pose, name):
    assert own.clash(shape(pose)) == name


def teach(teacher, *poses):
    t = 0.0
    for pose in poses:
        for _ in range(27):
            t += 1 / 30
            hands = seen(pose, t) if pose else HandFrame(0, t, 16 / 9)
            teacher.update(hands)
    return teacher.state


def test_three_times_teach_a_pose():
    teacher = own.Teacher()
    assert teach(teacher, PHONE).shots == 1
    assert teach(teacher, PHONE).shots == 1  # a mesma vez, segurada por mais tempo
    state = teach(own.Teacher(), PHONE, None, PHONE, model.LOOSE, PHONE)
    assert state.shots == 3 and own.distance(state.shape, shape(PHONE)) < 0.2
    assert len(state.points) == 21


def test_teaching_starts_over_if_the_pose_changes_and_names_the_clash():
    state = teach(own.Teacher(), PHONE, None, FOUR)
    assert state.shots == 0 and "diferente" in state.text
    state = teach(own.Teacher([("Telefone", shape(PHONE))]), PHONE)
    assert state.clash == "Telefone"


# --- guardar ---


def test_everything_made_survives_a_restart(tmp_path):
    path = tmp_path / "mine.json"
    mine = Mine(path)
    made = mine.add("Telefone", shape(PHONE), ((0.0, 0.1),) * 21, "key:ctrl+t")
    mine.add_app("Chrome.exe", "Chrome")
    mine.set_rule("chrome.exe", made.id, "key:f5")
    mine.name_action("app:x", "Xadrez")
    again = Mine(path, lambda: "chrome.exe")
    assert again.gestures == mine.gestures and again.apps == mine.apps
    assert again.own_action(made.id) == "key:f5" and again.labels == {"app:x": "Xadrez"}
    path.write_text('{"gestures": [{"id": 1}]}')
    assert Mine(path).gestures == ()


def test_rules_follow_the_program_in_front():
    front = ["code.exe"]
    mine = Mine(front=lambda: front[0])
    mine.add_app("chrome.exe", "Chrome")
    mine.set_rule("chrome.exe", "three", "")
    assert mine.action("three", "obj:take") == "obj:take"
    front[0] = "chrome.exe"
    assert mine.action("three", "obj:take") == "" and mine.action("horns", "x") == "x"
    mine.set_rule("chrome.exe", "three", None)
    assert mine.action("three", "obj:take") == "obj:take"


def test_a_removed_gesture_takes_its_rules_along():
    mine = Mine()
    mine.add_app("a.exe", "A")
    first = mine.add("Um", shape(PHONE), action="key:a")
    mine.set_rule("a.exe", first.id, "key:b")
    mine.remove(first.id)
    assert mine.add("Dois", shape(FOUR)).id == first.id and mine.apps[0].actions == {}
    for _ in range(MOST - 1):
        mine.add("x", shape(FOUR))
    assert len({g.id for g in mine.gestures}) == MOST


def test_the_pipeline_runs_own_gestures_by_program():
    class Quiet:
        cursor = None

        def execute(self, command): ...

        def release_all(self): ...

    front, ran = ["a.exe"], []
    mine = Mine(front=lambda: front[0])
    gesture = mine.add("Telefone", shape(PHONE), action="key:f5")
    mine.add_app("b.exe", "B")
    mine.set_rule("b.exe", gesture.id, "key:f6")
    mine.set_rule("b.exe", "three", "key:f7")
    rig = sim.Sim(fps=30)
    pipe = Pipeline(
        None, None, Quiet(), GestureConfig(), big=BigConfig(),
        stage=Stage(NullShell(), None, StageConfig()), on_pose=ran.append, mine=mine,
    )  # fmt: skip
    pipe._publish(ready=True)
    pipe.set_enabled(True)

    class Engine:
        config = rig.config

        def _state(self):
            return pipe.snapshot().state

        def process(self, frame):
            return pipe._apply(lambda: pipe._advance(frame))

    rig.engine = Engine()
    rig.pose = sim.OPEN
    rig.hold(1.0)
    from airken.catalog import THREE

    for exe, pose in (("a.exe", PHONE), ("b.exe", PHONE), ("b.exe", THREE), ("a.exe", THREE)):
        front[0] = exe
        rig.go(sim.LOOSE, secs=0.2)
        rig.hold(0.4)
        rig.go(pose, secs=0.2)
        rig.hold(0.8)
    assert ran == ["key:f5", "key:f6", "key:f7", "obj:take"]


# --- teclado no ar ---


class Recorder(NullShell):
    def __init__(self):
        self.ran = []

    def run(self, option_id):
        self.ran.append(option_id)

    @property
    def text(self):
        out = ""
        for item in self.ran:
            kind, _, value = item.partition(":")
            if kind == "text":
                out += value
            elif item == "key:back":
                out = out[:-1]
            elif item == "key:enter":
                out += "\n"
            elif kind == "retype":
                count, _, value = value.partition(":")
                out = out[: len(out) - int(count)] + value
        return out


class Board:
    def __init__(self, context=None):
        self.shell, self.t = Recorder(), 1.0
        self.context = context or Context()
        self.stage = Stage(self.shell, None, StageConfig())
        self.do()
        self.stage.show("keys")

    def do(self, *commands, after=0.05):
        self.t += after
        return self.stage.map(commands, STATE, self.t, self.context)

    def spot(self, name):
        view = self.stage.view
        index = next(i for i, o in enumerate(view.options) if name in (o.id, o.label))
        box = view.boxes[index]
        return (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2

    def tap(self, *names):
        for name in names:
            x, y = self.spot(name)
            out = self.do(MoveTo(x, y)) + self.do(ButtonDown(x, y)) + self.do(ButtonUp(x, y))
            assert all(isinstance(c, MoveTo) for c in out)  # nada clica no programa


def test_typing_accents_capitals_and_symbols():
    board = Board()
    board.tap("shift", "O", "l", "a", "´", "space", "shift")
    board.tap("shift", "A", "B", "shift", "c", "layer", "@", "layer", "2")
    assert board.shell.text == "Olá ABc@2"
    board.tap("back", "enter")
    assert board.shell.text == "Olá ABc@\n"
    c, ce = Board(), "ç"
    c.tap("c", "~", ce)  # til em c não existe: sai o próprio til
    assert c.shell.text == "c~ç"


def test_suggestions_complete_the_word_with_its_accents():
    board = Board()
    board.tap("shift", "V", "o", "c")
    assert "Você" in [o.label for o in board.stage.view.options[:4]]
    board.tap("Você")
    assert board.shell.text == "Você "
    assert suggest("amanha")[0] == "amanhã" and suggest("") == () and suggest("xqz") == ()


def test_passwords_show_nothing_and_are_never_recorded():
    board = Board(Context(secret=True))
    board.do()
    board.tap("v", "o", "c")
    view = board.stage.view
    assert view.reading == "" and not any(o.id for o in view.options[:4])
    board.context = Context()  # Enter levou a um campo comum
    board.do()
    board.tap("e", "l")
    assert board.stage.view.reading == "el"

    class Log:
        active = True

        def __init__(self):
            self.lines = []

        def record(self, *args):
            self.lines.append(args)

        event = record

    log = Log()

    class Tracker:
        delegate = "CPU"

        def process(self, frame):
            return seen(sim.OPEN, frame.t_recv)

        def set_num_hands(self, count): ...

    from airken.types import Frame

    class Quiet:
        def release_all(self): ...

    pipe = Pipeline(None, None, Quiet(), GestureConfig(), log, stage=board.stage)
    pipe._step(Tracker(), Frame(np.zeros((9, 16, 3), np.uint8), 1, 1.0))
    assert log.lines == []
    board.stage.close()
    pipe._step(Tracker(), Frame(np.zeros((9, 16, 3), np.uint8), 2, 2.0))
    assert log.lines


def test_the_aim_sticks_and_the_edges_do_not_type():
    board = Board()
    x, y = board.spot("g")
    board.do(MoveTo(x, y))
    held = board.stage.view.selected
    box = board.stage.view.boxes[held]
    board.do(MoveTo(box.x1 + 0.006, y))
    assert board.stage.view.selected == held
    board.do(MoveTo(box.x1 + 0.03, y))
    assert board.stage.view.selected == held + 1
    board.do(MoveTo(0.5, 0.2), ButtonDown(0.5, 0.2), ButtonUp(0.5, 0.2))
    assert board.shell.ran == [] and board.stage.view.kind == "keys"


def test_holding_erase_repeats_and_middle_tap_erases():
    board = Board()
    board.tap("a", "b", "c", "d", "e", "f")
    x, y = board.spot("back")
    board.do(MoveTo(x, y), ButtonDown(x, y))
    for _ in range(round((REPEAT_AFTER + 0.25) / 0.05)):
        board.do()
    board.do(ButtonUp(x, y))
    left = board.shell.text
    assert 0 < len(left) < 5
    board.do(ButtonDown(0.5, 0.5, "right"), ButtonUp(0.5, 0.5, "right"))
    assert board.shell.text == left[:-1]


def test_the_keyboard_opens_where_text_is_not_and_a_fist_closes_it():
    board = Board()
    assert board.stage.view.boxes[0].y0 > 0.4
    assert AirKeyboard(top=True).boxes[-1].y1 < 0.55
    board.do(GrabStart(0.5, 0.5))
    assert board.stage.view.kind == ""
    assert board.do(GrabEnd(0.5, 0.5)) == ()
    # Com um campo de texto em foco, ele está nas Ações
    from airken.stage.menus import action_menu

    assert "Teclado" in [o.label for o in action_menu(Context(editing=True))]
    assert "Teclado" not in [o.label for o in action_menu(Context())]


# --- apresentação ---


class Talk(Board):
    def __init__(self, **config):
        self.shell, self.t = Recorder(), 1.0
        self.context = Context(Scene.SLIDES)
        self.stage = Stage(self.shell, None, StageConfig(**config))
        self.do()

    @property
    def view(self):
        return self.stage.view


def test_slides_turn_the_mode_on_and_leaving_them_turns_it_off():
    talk = Talk()
    assert talk.view.kind == "present" and talk.stage.can_flick
    talk.context = Context()
    talk.do()
    assert talk.view.kind == "" and not talk.stage.presenting
    assert Talk(present=False).view.kind == ""


def test_flicks_change_slides_and_nothing_clicks():
    talk = Talk()
    assert talk.do(Flick(0.5, 0.5, -0.04, 0, 0, 0)) == (Shortcut(Action.NEXT_SLIDE),)
    assert talk.do(Flick(0.5, 0.5, 0.04, 0, 0, 0)) == (Shortcut(Action.PREV_SLIDE),)
    assert talk.do(ButtonDown(0.3, 0.4), ButtonUp(0.3, 0.4)) == ()


def test_a_tap_zooms_and_a_drag_draws():
    talk = Talk()
    talk.do(ButtonDown(0.3, 0.4), ButtonUp(0.3, 0.4))
    assert talk.view.progress > 1 and talk.view.center == (0.3, 0.4) and talk.stage.ink.empty
    talk.do(ButtonDown(0.3, 0.4), ButtonUp(0.3, 0.4))
    assert talk.view.progress == 0
    talk.do(ButtonDown(0.3, 0.4), MoveTo(0.4, 0.4), MoveTo(0.5, 0.5), ButtonUp(0.5, 0.5))
    assert len(talk.stage.ink.done) == 1 and talk.view.progress == 0
    talk.do(Flick(0.5, 0.5, -0.04, 0, 0, 0))
    assert talk.stage.ink.empty
    talk.do(ButtonDown(0.3, 0.4), MoveTo(0.4, 0.4), ButtonUp(0.4, 0.4))
    talk.do(GrabStart(0.4, 0.4), GrabEnd(0.4, 0.4))
    assert talk.stage.ink.empty and talk.stage.presenting


def pick(talk, dx, dy):
    talk.do(RingStart(0.5, 0.5))
    talk.do(RingMove(dx, dy))
    talk.do(RingEnd(dx, dy))


def test_the_stage_ring_has_a_clock_and_the_way_out():
    talk = Talk()
    pick(talk, 0.02, -0.02)
    for _ in range(26):
        talk.do(after=2.5)
    assert talk.view.kind == "present" and talk.view.title == "1:05"
    pick(talk, 0, -0.03)
    assert talk.shell.ran == ["key:b"]
    pick(talk, 0, 0.03)
    talk.do()
    assert not talk.stage.presenting and talk.view.kind == ""  # não volta nestes slides
    talk.context = Context()
    talk.do()
    talk.context = Context(Scene.SLIDES)
    talk.do()
    assert talk.stage.presenting


# --- telas ---


class Programs(NullShell):
    def programs(self):
        return [App("Calculadora", "calc"), App("Édito", "C:\\x\\edito.exe")]

    def running(self):
        return [("chrome.exe", "Chrome")]


@pytest.fixture
def panel():
    QApplication.instance() or QApplication([])
    widget = ControlPanel(Config(), Mine(), Programs())
    widget.show()
    widget.show_gestures()
    yield widget
    widget.close()


def test_shortcuts_typed_by_the_person_become_windows_keys():
    for text, expected in {
        "Ctrl+Shift+T": "ctrl+shift+t", "Meta+E": "win+e", "F5": "f5", "Ctrl++": "ctrl+plus",
        "Ctrl+-": "ctrl+minus", "Alt+PgUp": "alt+pageup", "Del": "delete", "Ctrl+Ç": "",
    }.items():  # fmt: skip
        assert chord_of(QKeySequence(text)) == expected
        assert not expected or (chord(expected) and set(expected.split("+")) <= set(KEYS))
    assert name_of("key:ctrl+shift+t") == "Ctrl + Shift + T"


def test_choosing_a_program_or_shortcut(panel, monkeypatch):
    mine = panel.gestures_page.mine
    box = ActionBox(mine, Programs())
    chosen = []
    box.chosen.connect(chosen.append)
    monkeypatch.setattr(box, "_pick_keys", lambda: "key:ctrl+shift+t")
    box._on_activated(box.findData("?keys"))
    assert box.currentText() == "Ctrl + Shift + T"
    dialog = ListDialog("x", [(a.name, a.launch) for a in Programs().programs()])
    dialog.search.setText("edi")
    dialog.accept()
    assert dialog.picked == ("Édito", "C:\\x\\edito.exe")
    mine.name_action("app:calc", "Calculadora")
    monkeypatch.setattr(box, "_pick_app", lambda: "app:calc")
    box._on_activated(box.findData("?app"))
    assert box.currentText() == "Abrir Calculadora"
    monkeypatch.setattr(box, "_pick_app", lambda: "")
    box._on_activated(box.findData("?app"))
    assert box.action == "app:calc" and chosen == ["key:ctrl+shift+t", "app:calc"]


def test_a_gesture_can_differ_in_one_program(panel):
    page = panel.gestures_page
    page.mine.add_app("chrome.exe", "Chrome")
    page.app = "chrome.exe"
    page.reload()
    assert not page.cards["click"].isVisible() and page.cards["three"].isVisible()
    box = page.cards["three"].combos["three"]
    assert box.action is None
    box._on_activated(box.findData("key:f11"))
    assert page.mine.rules("chrome.exe").actions == {"three": "key:f11"}
    assert panel.config.stage.three == "obj:take"
    page.forget_app.click()
    assert page.app == "" and page.cards["click"].isVisible()
    assert page.cards["three"].combos["three"].action == "obj:take"


def test_teaching_from_the_screen(panel):
    from airken.types import CaptureStatus

    page = panel.gestures_page
    page.teach_button.click()
    assert not page.teaching  # sem celular não há como
    panel.set_capture_status(CaptureStatus("streaming", "https://x", "", 1280, 720, 60.0))
    page.teach_button.click()
    assert page.teaching
    t, image = 0.0, np.zeros((36, 64, 3), np.uint8)
    for pose in (PHONE, None, PHONE, None, PHONE):
        for _ in range(27):
            t += 1 / 30
            panel.set_preview(image, seen(pose, t) if pose else HandFrame(0, t, 16 / 9))
            page.teach.grab()
    view = page.teach
    assert view.name.isVisible() and not view.save_button.isEnabled()
    view.name.setText("Telefone")
    view.action._on_activated(view.action.findData("key:mute"))
    view.save_button.click()
    assert not page.teaching and [g.name for g in page.mine.gestures] == ["Telefone"]
    card = page.own_cards["own:1"]
    assert card.isVisible() and card.combos["own:1"].action == "key:mute"
    card.combos["own:1"]._on_activated(card.combos["own:1"].findData("obj:take"))
    assert page.mine.gestures[0].action == "obj:take" and "Três dedos" in card.note.text()
    card.removed.emit("own:1")
    assert page.mine.gestures == () and page.own_cards == {}
