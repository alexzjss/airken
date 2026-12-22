"""Central, janelas no espaço, visualizador e o que os alimenta."""

from __future__ import annotations

import math
import struct

import numpy as np
import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from airken import handmodel
from airken.desktop.machine import Machine
from airken.objects import solid
from airken.stage.hub import track
from airken.stage.viewer import Model
from airken.types import (
    ButtonDown,
    ButtonUp,
    EngineState,
    GrabEnd,
    GrabStart,
    Mode,
    MoveTo,
    Option,
    ReleaseAll,
    Resize,
    ResizeStart,
    Zoom,
)
from airken.ui.overlay import Overlay
from airken.ui.stage import StageWindow
from test_stage import Rig as StageRig


class Rig(StageRig):
    def __init__(self, scene, windows=3, neighbours=()):
        super().__init__()
        self.shell.windows = lambda: [
            Option(f"win:{n}", f"Janela {n}", window=n) for n in range(1, windows + 1)
        ]
        self.stage.neighbours = frozenset(neighbours)
        self.stage.show(scene)
        self.do()

    def at(self, window):
        index = [o.window for o in self.view.options].index(window)
        return self.view.poses[index]

    def drag(self, start, end, seconds=0.5):
        steps = max(round(seconds / 0.02), 2)
        self.do(MoveTo(*start), ButtonDown(*start))
        for n in range(1, steps + 1):
            part = n / steps
            spot = [a + (b - a) * part for a, b in zip(start, end, strict=True)]
            self.do(MoveTo(*spot), after=seconds / steps)
        self.do(ButtonUp(*end), after=0.01)


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


# --- janelas no espaço ---


def test_a_tap_brings_the_window_forward_and_leaves():
    rig = Rig("space")
    x, y, *_ = rig.at(2)
    out = rig.do(MoveTo(x, y), ButtonDown(x, y))
    assert rig.shell.ran == [] and all(isinstance(c, MoveTo) for c in out)  # nada clica embaixo
    rig.do(ButtonUp(x, y))
    assert rig.shell.ran == ["win:2"] and rig.view.kind == ""


@pytest.mark.parametrize(
    "end, neighbours, where",
    [
        ((0.9, 0.5), (), "right"),
        ((0.9, 0.5), ("right",), "screen-right"),
        ((0.1, 0.5), ("right",), "left"),
        ((0.5, 0.05), (), "full"),
        ((0.5, 0.95), (), "minimize"),
    ],
)
def test_a_throw_decides_where_the_window_goes(end, neighbours, where):
    rig = Rig("space", neighbours=neighbours)
    rig.drag(rig.at(2)[:2], end, seconds=0.15)
    assert rig.shell.ran == [f"place:2:{where}"]
    rig.hold(0.4)
    assert [o.window for o in rig.view.options].count(2) == 0 and rig.view.kind == "space"


def test_slowly_to_an_edge_shows_the_place_before_letting_go():
    rig = Rig("space")
    rig.do(MoveTo(0.5, 0.5), ButtonDown(0.5, 0.5))
    for n in range(50):
        rig.do(MoveTo(0.5 + n * 0.009, 0.5))
    assert rig.view.title == "Metade direita" and rig.view.boxes[0].x0 == 0.5
    rig.do(MoveTo(0.945, 0.5), ButtonUp(0.945, 0.5), after=0.5)
    assert rig.shell.ran == ["place:2:right"]


def test_piled_windows_go_together_and_two_hands_spread_them():
    rig = Rig("space")
    rig.drag(rig.at(1)[:2], rig.at(2)[:2], seconds=1.5)
    assert math.dist(rig.at(1)[:2], rig.at(2)[:2]) < 0.05
    spot = rig.at(1)[:2]
    rig.do(MoveTo(*spot), Zoom(1.0))
    assert abs(rig.at(1)[0] - rig.at(2)[0]) > 0.15
    rig = Rig("space")
    rig.drag(rig.at(1)[:2], rig.at(2)[:2], seconds=1.5)
    rig.drag(rig.at(1)[:2], (0.5, 0.98), seconds=0.15)
    assert sorted(rig.shell.ran) == ["place:1:minimize", "place:2:minimize"]


def test_two_hands_turn_and_a_big_card_fills_the_screen():
    rig = Rig("space")
    rig.do(MoveTo(*rig.at(2)[:2]), Zoom(0.0, 20.0))
    assert rig.at(2)[3] == 20
    rig.hold(0.5)
    assert rig.shell.ran == []  # só girar não faz nada com a janela
    rig.do(MoveTo(*rig.at(2)[:2]), Zoom(5.0))
    rig.hold(0.5)
    assert rig.shell.ran == ["place:2:full"]


def test_a_lost_hand_drops_the_card_where_it_was():
    rig = Rig("space")
    spot = rig.at(2)[:2]
    rig.do(MoveTo(*spot), ButtonDown(*spot))
    rig.do(MoveTo(0.9, 0.5), after=0.02)
    rig.do(ReleaseAll())
    rig.do(MoveTo(0.2, 0.9))
    assert rig.at(2)[0] == pytest.approx(0.9, abs=0.01) and rig.shell.ran == []


def test_leaving_when_the_last_window_goes_and_empty_is_explained():
    rig = Rig("space", windows=1)
    rig.drag(rig.at(1)[:2], (0.5, 0.98), seconds=0.15)
    rig.hold(0.5)
    assert rig.view.kind == ""
    assert Rig("space", windows=0).view.title == "Nenhuma janela"


@pytest.mark.parametrize("scene", ["space", "hub", "model"])
def test_a_closed_hand_leaves_but_two_fists_do_not(scene):
    rig = Rig(scene)
    rig.do(GrabStart(0.5, 0.5))
    rig.do(ReleaseAll(), ResizeStart(0.5, 0.5), after=0.2)
    rig.hold(1.0)
    assert rig.view.kind == scene
    rig.do(GrabStart(0.5, 0.5))
    rig.do(GrabEnd(0.5, 0.5), after=0.2)
    assert rig.view.kind == ""
    rig = Rig(scene)
    rig.do(GrabStart(0.5, 0.5))
    rig.hold(0.6)
    assert rig.view.kind == ""
    assert rig.do(GrabEnd(0.5, 0.5)) == []  # o fim daquele punho não chega ao Windows


def test_turning_two_hands_outside_the_scenes_does_nothing():
    rig = StageRig()
    assert rig.do(Zoom(0.0, 12.0)) == []
    assert rig.do(Zoom(1.0, 12.0)) == [Zoom(1.0, 12.0)]


# --- visualizador ---


def model_rig(parts=3, flat=False):
    rig = Rig("model")
    assert rig.view.title == "Abrindo…"
    rig.stage.model = lambda: Model("peça", parts, flat)
    rig.do()
    return rig


def test_a_pinch_turns_the_object_and_it_keeps_spinning():
    rig = model_rig()
    yaw = rig.view.poses[0][0]
    rig.drag((0.5, 0.5), (0.6, 0.5), seconds=0.2)
    turned = rig.view.poses[0][0]
    assert turned > yaw + 30
    rig.do(after=0.1)
    assert rig.view.poses[0][0] > turned + 5
    rig.hold(6)
    still = rig.view.poses[0][0]
    rig.hold(0.5)
    assert rig.view.poses[0][0] == still


def test_two_hands_zoom_and_two_fists_take_it_apart():
    rig = model_rig()
    rig.do(Zoom(5.0))
    assert rig.view.poses[0][2] == pytest.approx(2.0)
    rig.do(ResizeStart(0.5, 0.5))
    rig.do(Resize(2.5, 1.0))
    rig.hold(2)
    assert rig.view.poses[0][3] == 1.0
    assert rig.view.options[0].label == "Montar"


def test_buttons_of_the_viewer():
    rig = model_rig()

    def click(label):
        index = [o.label for o in rig.view.options].index(label)
        box = rig.view.boxes[index]
        spot = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
        rig.do(MoveTo(*spot), ButtonDown(*spot))
        return rig.do(ButtonUp(*spot))

    click("Desmontar")
    rig.hold(2)
    assert rig.view.poses[0][3] == 1.0
    click("Recomeçar")
    rig.hold(2)
    assert rig.view.poses[0][3] == 0.0
    assert click("Fechar") == [] and rig.view.kind == ""
    picture = model_rig(parts=1, flat=True)
    assert [o.label for o in picture.view.options] == ["Recomeçar", "Fechar"]
    assert picture.view.poses[0][:2] == (0.0, 0.0)  # de frente


# --- central ---


def click_on(rig, option_id):
    index = [o.id for o in rig.view.options].index(option_id)
    box = rig.view.boxes[index]
    spot = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    rig.do(MoveTo(*spot), ButtonDown(*spot))
    rig.do(ButtonUp(*spot))


def test_the_hub_plays_changes_levels_and_opens_things():
    rig = Rig("hub")
    click_on(rig, "key:media_next")
    assert rig.shell.ran == ["key:media_next"] and rig.view.kind == "hub"
    rig.shell.ran.clear()
    box = rig.view.boxes[[o.id for o in rig.view.options].index("level:volume")]
    left, width = track(box)
    y = (box.y0 + box.y1) / 2
    rig.do(MoveTo(left, y), ButtonDown(left, y))
    rig.do(MoveTo(left + width / 2, y))
    rig.do(MoveTo(0.99, 0.1))  # saiu da barra segurando: vai até o fim
    rig.do(ButtonUp(0.99, 0.1))
    rig.do(MoveTo(0.1, 0.1))
    assert rig.shell.ran == [("volume", 0.0), ("volume", 0.5), ("volume", 1.0)]
    rig.shell.ran.clear()
    click_on(rig, "level:brightness")  # este monitor não deixa
    assert rig.shell.ran == []
    click_on(rig, "win:2")
    assert rig.shell.ran == ["win:2"] and rig.view.kind == ""


@pytest.mark.parametrize("button, kind", [("do:space", "space"), ("do:keys", "keys")])
def test_the_hub_leads_to_the_other_screens(button, kind):
    rig = Rig("hub")
    click_on(rig, button)
    assert rig.view.kind == kind


def test_the_hub_follows_what_opens_and_closes():
    opened = [Option("win:1", "Velha", window=1)]
    rig = StageRig()
    rig.shell.windows = lambda: opened
    rig.stage.show("hub")
    rig.do()
    opened[:] = [Option("win:9", "Nova", window=9)]
    rig.hold(1.2)
    ids = [o.id for o in rig.view.options]
    assert "win:9" in ids and "win:1" not in ids


def test_machine_measures_between_two_moments():
    now = [0.0]
    machine = Machine(lambda: now[0])
    first = machine.load()
    assert first.cpu is None and 0 < first.memory < 1 and 0 < first.disk <= 1
    assert machine.load() is first
    sum(n * n for n in range(2_000_000))
    now[0] = 2.0
    assert 0 <= machine.load().cpu <= 1


# --- arquivos 3D ---

CUBE = [(x, y, z) for x in (0, 10) for y in (0, 10) for z in (0, 10)]
QUADS = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]


def cube(shift=0.0):
    spots = np.array(CUBE, float) + (shift, 0, 0)
    return np.array(
        [spots[[a, b, c]] for q in QUADS for a, b, c in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]
    )


def test_stl_and_obj_say_the_same(tmp_path):
    faces = np.concatenate([cube(), cube(30)])
    binary, text, obj = (tmp_path / n for n in ("a.stl", "b.STL", "c.obj"))
    binary.write_bytes(
        b"solid mentira".ljust(80)
        + struct.pack("<I", len(faces))
        + b"".join(struct.pack("<12fH", 0, 0, 0, *face.ravel(), 0) for face in faces)
    )
    text.write_text(
        "solid x\n"
        + "".join(
            "facet normal 0 0 0\nouter loop\n"
            + "".join(f"vertex {x} {y} {z}\n" for x, y, z in face)
            + "endloop\nendfacet\n"
            for face in faces
        )
    )
    lines = [f"v {x + s} {y} {z}" for s in (0, 30) for x, y, z in CUBE]
    lines += ["f " + " ".join(f"{n + 1 + s}/1/1" for n in quad) for s in (0, 8) for quad in QUADS]
    obj.write_text("\n".join(lines))
    for path in (binary, text, obj):
        found = solid.load(path)
        assert found.parts == 2 and found.name == path.stem
        assert np.linalg.norm(found.points, axis=1).max() == pytest.approx(1, abs=0.02)
        assert found.away[0, 0] * found.away[1, 0] < 0  # um para cada lado


def test_obj_may_count_backwards(tmp_path):
    path = tmp_path / "a.obj"
    path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\n")
    assert solid.load(path).parts == 1


@pytest.mark.parametrize(
    "name, data",
    [
        ("a.stl", b""),
        ("a.stl", b"solid nada\nendsolid"),
        ("a.stl", b"\0" * 80 + struct.pack("<I", 9_999_999) + b"\0" * 60),
        ("a.obj", b"v 0 0 0\n"),
        ("a.obj", b"v 0 0 0\nf 1 2 3\n"),
        ("a.obj", b"v 0 0 0\nv nan 0 0\nv 1 1 1\nf 1 2 3\n"),
        ("a.obj", b"v 0 0 0\nv 0 0 0\nv 0 0 0\nf 1 2 3\n"),
        ("a.obj", b"v 0 0 0\nf x y z\n"),
    ],
)
def test_broken_files_are_refused_with_a_sentence(tmp_path, name, data):
    path = tmp_path / name
    path.write_bytes(data)
    with pytest.raises(solid.Unreadable):
        solid.load(path)


def test_a_soup_of_tiny_parts_is_limited():
    faces = np.concatenate([cube(20 * n) for n in range(60)])
    assert solid.build("x", faces).parts == solid.MOST_PARTS


def test_opened_parts_take_more_room_and_the_drawing_fits():
    reactor = solid.reactor()
    closed = solid.project(reactor, 20, 30, 1, 0, 300, 200)
    opened = solid.project(reactor, 20, 30, 1, 1, 300, 200)
    assert closed.shape == (200, 300)

    def tall(image):
        rows = np.flatnonzero(image.any(axis=1))
        return rows[-1] - rows[0]

    assert tall(opened) > tall(closed)
    assert solid.project(reactor, 20, 30, 5, 1, 300, 200).any()


# --- desenho ---


def test_every_scene_can_be_painted(app):
    window = StageWindow(app.primaryScreen())
    window.resize(800, 450)
    for scene, thing in (
        ("space", None),
        ("hub", None),
        ("model", None),
        ("model", solid.reactor()),
        ("model", QImage(64, 40, QImage.Format.Format_RGB32)),
    ):
        rig = Rig(scene)
        window.scenes.model = thing
        window.set_view(rig.view)
        image = QImage(800, 450, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        window.render(image, QPoint())
        assert image.pixelColor(400, 5).alpha() > 150
        window.set_view(StageRig().view)
        assert not window._timer.isActive()
    window.close()


def test_the_hand_outline_follows_and_a_throw_leaves_a_streak(app):
    overlay = Overlay(app.primaryScreen())
    points = handmodel.joints(handmodel.LOOSE)[:, :2] + 0.5
    overlay.set_hand(points)
    assert not overlay._shows_hand()  # sem controle, nada na tela
    overlay.update_state(EngineState(Mode.GRABBING, (0.3, 0.5)))
    assert overlay._shows_hand() and overlay._region().contains(
        overlay._to_widget((0.3, 0.5)).toPoint()
    )
    overlay.update_state(EngineState(Mode.GRABBING, (0.6, 0.5)))
    overlay.update_state(EngineState(Mode.POINTING, (0.62, 0.5)))
    assert overlay._burst is not None and overlay._burst[2].x() > 0.9
    overlay.set_hand(np.full((21, 2), np.nan))  # leitura ruim: fica a anterior
    assert np.isfinite(overlay._hand).all()
    overlay.set_hand(None)
    assert not overlay._shows_hand()
    overlay.close()
