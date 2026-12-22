"""O álbum, a mesa em volta e os formulários."""

from __future__ import annotations

import json
import math
import os

import pytest

from airken import sorting
from airken.around import Around, Pin, side_of
from airken.config import BigConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.pipeline import Pipeline
from airken.stage import Stage
from airken.stage.album import Folder
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    Context,
    GrabEnd,
    GrabStart,
    MoveTo,
    Scene,
    Shortcut,
)
from test_assist import held, thumb
from test_scenes import Rig as SceneRig
from test_stage import Rig as StageRig


class Album(SceneRig):
    def __init__(self, count=4):
        StageRig.__init__(self)
        self.asked = []
        self.stage.on_object = self.asked.append
        files = tuple(f"C:/Fotos/{n}.jpg" for n in range(count))
        folders = (("Viagem", "C:/Fotos/Viagem"), ("Guardar", "C:/Fotos/Guardar"))
        self.stage.album = Folder("Fotos", files, *folders)
        self.stage.show("album")
        self.do()

    @property
    def current(self):
        return self.view.options[self.view.selected].label

    def leave(self):
        self.do(GrabStart(0.5, 0.5))
        self.do(GrabEnd(0.5, 0.5), after=0.2)


def test_sweeping_leafs_and_stops_at_the_ends():
    rig = Album()
    rig.do(Shortcut(Action.PREV_WINDOW))
    assert rig.current == "0.jpg"
    for _ in range(5):
        rig.do(Shortcut(Action.NEXT_WINDOW))
    assert rig.current == "3.jpg" and rig.view.title == "Fotos · 4 de 4"
    rig.leave()
    assert rig.asked == [] and rig.view.kind == ""  # folhear não muda nada


@pytest.mark.parametrize("seconds", [0.12, 1.2])  # jogado ou levado até lá
def test_throwing_only_takes_effect_on_leaving(seconds):
    rig = Album()
    rig.drag((0.5, 0.5), (0.92, 0.5), seconds)
    assert rig.current == "1.jpg" and rig.asked == []
    rig.drag((0.5, 0.5), (0.5, 0.95), seconds)
    rig.drag((0.5, 0.5), (0.06, 0.5), seconds)
    rig.leave()
    assert json.loads(rig.asked[0].removeprefix("sort:")) == [
        ["C:/Fotos/0.jpg", "C:/Fotos/Guardar"],
        ["C:/Fotos/1.jpg", ""],
        ["C:/Fotos/2.jpg", "C:/Fotos/Viagem"],
    ]


def test_undo_brings_the_last_one_back_and_emergency_changes_nothing():
    rig = Album()
    rig.drag((0.5, 0.5), (0.5, 0.95), 0.12)
    assert rig.stage.undo_scene() and rig.current == "0.jpg"
    rig.drag((0.5, 0.5), (0.5, 0.95), 0.12)
    rig.stage.reset()
    assert rig.asked == [] and rig.view.kind == ""
    assert not rig.stage.undo_scene()


def test_a_card_let_go_in_the_middle_stays():
    rig = Album()
    rig.drag((0.5, 0.5), (0.62, 0.5), 1.5)
    assert rig.current == "0.jpg" and rig.view.poses[0][:2] == (0, 0)
    rig.leave()
    assert rig.asked == []


@pytest.mark.parametrize("how", ["pull", "tap"])
def test_pulling_or_tapping_opens(how):
    rig = Album()
    if how == "pull":
        rig.stage.gesture("pull")
        rig.do()
    else:
        rig.do(MoveTo(0.5, 0.5), ButtonDown(0.5, 0.5))
        rig.do(ButtonUp(0.5, 0.5))
    assert rig.asked == ["open:C:/Fotos/0.jpg"] and rig.view.kind == ""


def test_an_empty_folder_is_explained():
    assert Album(0).view.title == "Nenhum arquivo"


# --- no disco ---


def test_files_move_without_overwriting_and_come_back(tmp_path):
    for n, name in enumerate(("a.txt", "b.txt", "c.txt", ".oculto", "x.part")):
        (tmp_path / name).write_text(name)
        os.utime(tmp_path / name, (n + 1, n + 1))
    (tmp_path / "Notas").mkdir()
    (tmp_path / "Notas" / "a.txt").write_text("outro")
    folder = sorting.read(tmp_path)
    assert [os.path.basename(f) for f in folder.files] == ["c.txt", "b.txt", "a.txt"]
    assert (folder.left[0], folder.right[0]) == ("Notas", "Depois")
    binned = []
    plan = [
        (str(tmp_path / "a.txt"), folder.left[1]),
        (str(tmp_path / "b.txt"), folder.right[1]),
        (str(tmp_path / "c.txt"), ""),
        (str(tmp_path / "sumiu.txt"), folder.left[1]),
    ]
    moved, trashed, failed = sorting.apply(plan, lambda paths: binned.extend(paths) or True)
    assert (len(moved), trashed, failed) == (2, 1, 1) and binned == [str(tmp_path / "c.txt")]
    assert (tmp_path / "Notas" / "a.txt").read_text() == "outro"
    assert (tmp_path / "Notas" / "a (2).txt").read_text() == "a.txt"
    assert sorting.put_back(moved) == 2 and (tmp_path / "b.txt").read_text() == "b.txt"


def test_a_failed_recycle_is_counted(tmp_path):
    (tmp_path / "a.txt").write_text("a")
    plan = [(str(tmp_path / "a.txt"), "")]
    assert sorting.apply(plan, lambda paths: False) == ([], 0, 1)
    assert (tmp_path / "a.txt").exists()


# --- mesa em volta ---


@pytest.mark.parametrize(
    ("turn", "now", "side"),
    [
        (None, "", ""),
        ((0, 0), "", ""),
        ((25, 0), "", "right"),
        ((-25, 5), "", "left"),
        ((3, 20), "", "up"),
        ((15, 0), "", ""),
        ((15, 0), "right", "right"),  # não pisca no limite
        ((70, 0), "", ""),
    ],
)
def test_where_the_face_points(turn, now, side):
    assert side_of(turn, now) == side


def test_pins_survive_a_restart_without_titles(tmp_path):
    path = tmp_path / "around.json"
    around = Around(path)
    around.leave("left", Pin("Extrato do banco", 7, "C:/zen.exe"))
    around.leave("up", Pin("um texto meu", item=3))
    assert "Extrato" not in path.read_text() and "texto" not in path.read_text()
    again = Around(path)
    assert again.get("left").path == "C:/zen.exe" and again.get("up") is None
    around.leave("right", Pin("Extrato do banco", 7, "C:/zen.exe"))
    assert around.get("left") is None and around.card("left").label == "Vazio"


class Pushed:
    """Uma palma que cresce ou encolhe na imagem, com o rosto virado."""

    def __init__(self, scale_to, turn, places=True, came=True):
        from airken.types import HandFrame
        from gesture_hands import OPEN, View, joints, render

        self.done, self.asked = [], []
        outer = self

        class Desk:
            cursor = None

            def execute(self, command):
                outer.done.append(command)

            def release_all(self): ...

        self.stage = Stage(NullShell(), config=StageConfig(hints=False, talk=False, places=places))
        pipe = Pipeline(
            None, None, Desk(), GestureConfig(), big=BigConfig(head=True), stage=self.stage
        )
        pipe._publish(ready=True)
        pipe.around, pipe.on_place = Around(), lambda *said: self.asked.append(said)
        pipe.set_enabled(True)
        now = [(0, 0)]
        type(pipe._big).turn, before = property(lambda self: now[0]), type(pipe._big).turn
        self.kinds = set()
        try:
            for i in range(60):
                now[0] = turn if i > 10 or not came else (0, 0)
                part = min(max(i - 40, 0) / 9, 1)
                scale = 1.6 * (scale_to if part else 1.0) ** part
                hand = render(joints(OPEN), (0.5, 0.5), View(scale=scale))
                frame = HandFrame(i, i / 30, 16 / 9, (hand,))
                pipe._apply(lambda frame=frame: pipe._advance(frame))
                self.kinds.add(self.stage.view.kind)
        finally:
            type(pipe._big).turn = before


@pytest.mark.parametrize(
    ("scale", "turn", "asked"),
    [
        (1.5, (25, 0), [("right", "push")]),
        (1 / 1.5, (-25, 0), [("left", "pull")]),
        (1.0, (25, 0), []),
        (1.5, (0, 0), []),
    ],
)
def test_facing_a_side_push_leaves_and_pull_brings(scale, turn, asked):
    rig = Pushed(scale, turn)
    assert rig.asked == asked
    assert ("place" in rig.kinds) is bool(turn[0])
    assert not [c for c in rig.done if isinstance(c, Shortcut)]


def test_the_sides_can_be_turned_off():
    rig = Pushed(1.5, (25, 0), places=False)
    assert rig.asked == [] and "place" not in rig.kinds


def test_a_face_that_was_already_aside_is_not_asking():
    rig = Pushed(1.5, (25, 0), came=False)
    assert rig.asked == [] and "place" not in rig.kinds


# --- formulários ---


class Form:
    def __init__(self, field, scene=Scene.BROWSER, walked=False, **more):
        self.done = done = []
        context = Context(scene, field == "edit", field=field, **more)

        class Desk:
            cursor = None

            def execute(self, command):
                done.append(command)

            def release_all(self): ...

        class Ctx:
            def latest(self):
                return context

        stage = Stage(NullShell(), config=StageConfig(hints=False, talk=False))
        self.pipe = Pipeline(
            None,
            None,
            Desk(),
            GestureConfig(),
            big=BigConfig(head=False),
            context=Ctx(),
            stage=stage,
        )
        self.pipe._publish(ready=True)
        self.pipe.set_enabled(True)
        self.pipe._apply(lambda: self.pipe._advance(next(held(thumb(), 0.1))))
        self.pipe._walked = 0.0 if walked else -math.inf

    def say(self, roll):
        for frame in held(thumb(roll), 2.0, 0.1):
            self.pipe._apply(lambda frame=frame: self.pipe._advance(frame))
        return [c.action for c in self.done if isinstance(c, Shortcut)]


@pytest.mark.parametrize(
    ("form", "roll", "actions"),
    [
        ({"field": "edit"}, 0, [Action.NEXT_FIELD]),
        ({"field": "edit"}, 180, [Action.PREV_FIELD]),
        ({"field": "button"}, 0, []),  # um botão qualquer, clicado antes
        ({"field": "button", "walked": True}, 0, [Action.PRESS]),
        ({"field": "edit", "scene": Scene.GENERAL}, 0, []),  # num editor, Tab escreveria
        ({"field": ""}, 0, []),
        ({"field": "edit", "dialog": True}, 0, [Action.CONFIRM]),
    ],
)
def test_the_thumb_walks_through_a_form(form, roll, actions):
    assert Form(**form).say(roll) == actions
