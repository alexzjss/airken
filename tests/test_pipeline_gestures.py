"""Motor fino e gestos grandes de verdade, juntos: quem fica com a mão a cada quadro."""

import pytest

from airken.big import BigOutput
from airken.config import BigConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.handmodel import CORNER
from airken.pipeline import Pipeline
from airken.stage import Stage
from airken.types import (
    Action,
    BodyFrame,
    ButtonDown,
    Context,
    EngineState,
    Face,
    GrabStart,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    Scene,
    ScrollStart,
    Shortcut,
)
from gesture_hands import FIST, LOOSE, LOOSE_TAP, OPEN, PINCH, TWO, Sim, View, joints, render


class Recorder:
    def execute(self, command):
        pass

    def release_all(self):
        pass


class Joined:
    def __init__(self):
        self.pipe = Pipeline(None, None, Recorder(), GestureConfig(), big=BigConfig(head=False))

    def _state(self):
        return self.pipe.snapshot().state

    def process(self, frame):
        output = self.pipe._in_context(self.pipe._advance(frame))
        self.pipe._publish(state=output.state)
        return output


@pytest.fixture(params=[(16 / 9, 30), (9 / 16, 24), (9 / 16, 60)], ids=str)
def sim(request):
    aspect, fps = request.param
    sim = Sim(fps=fps, aspect=aspect, scale=1.0, noise=0.0008)
    sim.engine = Joined()
    return sim.arm()


def cursor(sim):
    return sim.states[-1].cursor


def kinds(sim):
    return [type(c) for _, c in sim.log if not isinstance(c, MoveTo)]


def test_varrer_nao_arrasta_o_cursor_nem_desliga(sim):
    sim.go(LOOSE, (-0.08, 0), 0.3)
    sim.hold(0.3)
    sim.go(OPEN, secs=0.2)
    sim.hold(0.4)
    before = cursor(sim)
    sim.log.clear()
    sim.go(to=(0.12, 0), secs=0.28)
    sim.hold(0.1)
    assert [c.action for _, c in sim.log if isinstance(c, Shortcut)] == [Action.NEXT_WINDOW]
    assert cursor(sim) == pytest.approx(before, abs=0.03)
    # A mão volta aberta: também não é movimento do cursor
    sim.go(to=(-0.08, 0), secs=0.3)
    sim.hold(0.2)
    assert cursor(sim) == pytest.approx(before, abs=0.03)
    # E já aponta e rola, sem ativar de novo
    sim.go(LOOSE, secs=0.2)
    sim.go(to=(-0.03, 0), secs=0.3)
    assert sim.mode.value == "pointing" and cursor(sim)[0] > before[0] + 0.05
    sim.go(TWO, secs=0.2)
    sim.go(to=(-0.03, -0.05), secs=0.3)
    assert ScrollStart in kinds(sim)
    assert ButtonDown not in kinds(sim) and GrabStart not in kinds(sim)


def test_girar_com_a_janela_na_mao_solta_e_segue_ativo(sim):
    sim.go(LOOSE, secs=0.2)
    sim.go(FIST, secs=0.2)
    sim.hold(0.3)
    assert GrabStart in kinds(sim)
    sim.log.clear()
    sim.turn(aspect=1 / sim.view.aspect)
    sim.hold(0.3)
    assert kinds(sim) == [ReleaseAll]
    assert sim.mode.value == "pointing"


def test_girar_apontando_nao_salta(sim):
    sim.go(LOOSE, (0.06, 0.03), 0.3)
    sim.hold(0.3)
    before = cursor(sim)
    sim.turn(aspect=1 / sim.view.aspect)
    sim.hold(0.3)
    assert cursor(sim) == pytest.approx(before, abs=0.02)


# --- com o palco: mão de apoio e olhar ---


class Watched:
    def __init__(self):
        self.now = None

    def latest(self):
        return self.now


def staged(**config):
    body, looked, idle = Watched(), [], [9.0]
    stage = Stage(NullShell(), None, StageConfig(**config))
    pipe = Pipeline(
        None,
        None,
        Recorder(),
        GestureConfig(),
        big=BigConfig(),
        body=body,
        stage=stage,
        idle_seconds=lambda: idle[0],
        on_look=looked.append,
    )
    return pipe, body, looked, idle


def test_mao_de_apoio_aberta_move_a_janela_e_nao_pausa_a_musica():
    pipe, *_ = staged()
    sim, commands = Sim(), []

    def run(pose, to, secs, helper):
        frames, start, before = round(secs * 30), sim.at, sim.pose
        for i in range(1, frames + 1):
            u = i / frames
            at = [a + (b - a) * u for a, b in zip(start, to, strict=True)]
            hands = [sim.hand(before, at, pose, u)]
            if helper:
                view = View(side="left")
                hands.append(render(joints(OPEN), sim.anchor((-0.25, 0)), view))
            sim.t += 1 / 30
            output = pipe._advance(HandFrame(0, sim.t, 16 / 9, tuple(hands)))
            pipe._publish(state=output.state)
            commands.extend(output.commands)
        sim.pose, sim.at = pose, to

    run(OPEN, (0.1, 0.0), 0.9, False)
    run(LOOSE, (0.1, 0.0), 0.3, False)
    run(LOOSE, (0.1, 0.0), 2.0, True)  # a palma de apoio parada não é "tocar ou pausar"
    assert pipe.snapshot().label == "Mover janela"
    run(LOOSE_TAP, (0.1, 0.0), 0.12, True)
    run(LOOSE_TAP, (0.18, 0.0), 0.5, True)
    names = {type(c).__name__ for c in commands}
    assert {"GrabStart", "GrabMove"} <= names
    assert not names & {"ButtonDown", "Shortcut"}


def test_olhar_espera_a_pessoa_parar_de_digitar():
    pipe, body, looked, idle = staged()

    def look(yaw, start, secs):
        for i in range(round(secs * 10)):
            t = start + i / 10
            body.now = BodyFrame(t, 16 / 9, Face(yaw, 0, 0, 0.5, 0.4, 0.2))
            pipe._advance(HandFrame(0, t, 16 / 9))
        return start + secs

    idle[0] = 0.1
    t = look(0, 10.0, 1.0)
    t = look(15, t, 0.8)
    assert looked == []
    idle[0] = 0.5
    t = look(15, t, 0.2)
    assert looked == ["right"]
    idle[0] = 0.1  # digitou por muito tempo depois de virar: o olhar já não vale
    t = look(0, t, 3.0)
    idle[0] = 9.0
    look(0, t, 0.5)
    assert looked == ["right"]


def test_a_mao_parada_apoia_mesmo_tendo_chegado_primeiro():
    sim = Sim(fps=30, scale=1.0)
    joined = Joined()
    joined.pipe = Pipeline(
        None, None, Recorder(), GestureConfig(), big=BigConfig(head=False),
        stage=Stage(NullShell(), None, StageConfig()),
    )  # fmt: skip
    sim.engine = joined
    sim.arm((-0.15, 0.0))
    sim.go(LOOSE, secs=0.2)
    first = render(joints(OPEN), sim.anchor((-0.15, 0.0)), View(side="left", scale=1.0))

    def other(pose, start, end, secs):
        for i in range(1, round(secs * 30) + 1):
            u = i / round(secs * 30)
            at = [a + (b - a) * u for a, b in zip(start, end, strict=True)]
            sim.feed(first, sim.hand(LOOSE, at, pose, min(3 * u, 1.0)))

    sim.log.clear()
    other(LOOSE, (0.12, 0), (0.12, 0), 2.5)
    assert kinds(sim) == []  # a palma parada espera a outra: não é "tocar/pausar"
    other(PINCH, (0.12, 0), (0.12, 0), 0.4)
    assert kinds(sim) == [GrabStart]


def test_o_rosto_leva_o_foco_so_quando_para_e_a_mao_esta_quieta():
    pipe, *_ = staged(glance=True)
    pointing = EngineState(Mode.POINTING, (0.2, 0.5))
    turn = [(0.0, 0.0)]
    pipe._big = type("B", (), {"turn": property(lambda self: turn[0])})()
    pipe._engine = type("E", (), {"moving": False, "jump": lambda self, *place: None})()

    def look(degrees, seconds):
        moves = []
        for _ in range(round(seconds * 30)):
            pipe._hands_t += 1 / 30
            turn[0] = (degrees, 0.0)
            moves += pipe._glance(pointing, pointing)
        return moves

    pipe._hands_t = 1.0
    assert look(0.0, 1.0) == []
    assert look(14.0, 0.2) == []  # só passou o olho
    assert look(0.0, 1.0) == []
    (move,) = look(16.0, 1.0)
    assert move.x > 0.7 and move.exact


def test_no_navegador_empurrar_avanca_puxar_fecha_e_a_volta_nao_conta():
    pipe, *_ = staged()
    pipe._scene = lambda: Context(Scene.BROWSER)
    said, t = [], 1.0

    def go(*sizes):
        nonlocal t
        for size, secs in sizes:
            start, steps = go.size, round(secs * 30)
            for i in range(1, steps + 1):
                view = View(scale=start + (size - start) * i / steps)
                t += 1 / 30
                hands = HandFrame(0, t, view.aspect, (render(joints(OPEN), (0.5, 0.5), view),))
                big = pipe._depth(BigOutput(), hands, EngineState(Mode.POINTING, (0.5, 0.5)))
                said.extend(c.action for c in big.commands)
            go.size = size

    go.size = 1.6
    go((1.6, 1.0), (2.4, 0.3), (2.4, 0.6), (1.6, 0.3), (1.6, 0.5))
    assert said == [Action.NEXT_SLIDE]
    go((1.6, 2.5), (1.1, 0.3), (1.1, 0.3))
    assert said == [Action.NEXT_SLIDE, Action.CLOSE_TAB]


def test_as_duas_maos_abrem_as_janelas_no_ar_e_capturam_a_moldura():
    pipe, *_ = staged()
    asked, t = [], 10.0
    pipe._stage.on_object = asked.append
    view = View(scale=1.2)

    def run(pose, first, last, secs):
        nonlocal t
        steps = round(secs * 30)
        for i in range(1, steps + 1):
            apart = first + (last - first) * i / steps
            hands = []
            for way, side in ((-1, "left"), (1, "right")):
                place = (0.5 + way * apart * view.scale / view.aspect, 0.5)
                hands.append(render(joints(pose), place, View(side=side, scale=1.2)))
            t += 1 / 30
            output = pipe._on_stage(pipe._advance(HandFrame(0, t, view.aspect, tuple(hands))))
            pipe._publish(state=output.state)

    run(CORNER, 0.12, 0.12, 0.8)
    assert pipe._stage.view.kind == "zone"
    run(CORNER, 0.12, 0.12, 0.8)
    (shot,) = asked
    assert shot.startswith("shot:") and len(shot.split(",")) == 4
    run(LOOSE, 0.12, 0.12, 1.5)
    run(OPEN, 0.09, 0.09, 0.4)
    run(OPEN, 0.09, 0.20, 0.5)
    assert pipe._stage.showing == "space"
    run(OPEN, 0.20, 0.20, 1.2)
    run(OPEN, 0.20, 0.08, 0.5)
    assert pipe._stage.showing == ""
