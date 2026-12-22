"""Motor fino e gestos grandes de verdade, juntos: quem fica com a mão a cada quadro."""

import pytest

from airken.config import BigConfig, GestureConfig
from airken.pipeline import Pipeline
from airken.types import (
    Action,
    ButtonDown,
    GrabStart,
    MoveTo,
    ReleaseAll,
    ScrollStart,
    Shortcut,
)
from gesture_hands import FIST, LOOSE, OPEN, TWO, Sim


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
