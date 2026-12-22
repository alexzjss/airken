import threading
import time

import numpy as np
import pytest

from airken import pipeline as module
from airken.big import BigOutput
from airken.config import GestureConfig
from airken.pipeline import Pipeline
from airken.types import (
    ButtonDown,
    EngineOutput,
    EngineState,
    Frame,
    FrameSlot,
    HandFrame,
    Mode,
    ReleaseAll,
    ResizeStart,
)


class FakeTracker:
    delegate = "CPU"

    def __init__(self):
        self.gate = threading.Event()
        self.gate.set()
        self.fail = False
        self.closed = False

    def process(self, frame):
        self.gate.wait(5)
        if self.fail:
            raise RuntimeError("quebrou")
        return HandFrame(frame.seq, frame.t_recv, 16 / 9)

    def set_num_hands(self, count):
        pass

    def close(self):
        self.closed = True


class FakeDesktop:
    def __init__(self):
        self.commands = []
        self.releases = 0

    def execute(self, command):
        self.commands.append(command)

    def release_all(self):
        self.releases += 1

    def close(self):
        pass


class FakeEngine:
    hand = None

    def __init__(self, config):
        self.config = config
        self.resets = 0

    def process(self, frame):
        return EngineOutput(EngineState(Mode.PINCHING, (0.5, 0.5)), (ButtonDown(0.5, 0.5),))

    def tick(self, t):
        return EngineOutput(EngineState())

    def suspend(self, t, since=None):
        return EngineOutput(EngineState(), (ReleaseAll(),))

    def hold(self, t):
        return EngineOutput(EngineState())

    def reset(self):
        self.resets += 1
        return EngineOutput(EngineState())


def wait(condition, timeout=3):
    end = time.perf_counter() + timeout
    while not condition():
        assert time.perf_counter() < end, "tempo esgotado"
        time.sleep(0.005)


def frame(seq=0):
    return Frame(np.zeros((4, 4, 3), np.uint8), seq, time.perf_counter())


@pytest.fixture
def rig(monkeypatch):
    monkeypatch.setattr(module, "GestureEngine", FakeEngine)
    slot, tracker, desktop = FrameSlot(), FakeTracker(), FakeDesktop()
    pipe = Pipeline(slot, lambda busy: tracker, desktop, GestureConfig())
    pipe.start()
    wait(lambda: pipe.snapshot().ready)
    yield pipe, slot, tracker, desktop
    tracker.gate.set()
    pipe.stop()
    assert tracker.closed


def test_nada_executa_desligado(rig):
    pipe, slot, _, desktop = rig
    slot.put(frame(1))
    wait(lambda: pipe.snapshot().hands is not None)
    assert desktop.commands == []
    assert pipe.snapshot().state.mode is Mode.IDLE


def test_executa_ligado_e_para_ao_desligar(rig):
    pipe, slot, tracker, desktop = rig
    pipe.set_enabled(True)
    slot.put(frame(1))
    wait(lambda: desktop.commands)
    # Emergência com um quadro no meio da inferência: ele não pode virar clique.
    count = len(desktop.commands)
    tracker.gate.clear()
    slot.put(frame(2))
    time.sleep(0.05)
    pipe.set_enabled(False)
    assert desktop.releases
    tracker.gate.set()
    wait(lambda: pipe.snapshot().hands.seq == 2)
    assert len(desktop.commands) == count


def test_inferencia_travada_solta_os_controles(rig, monkeypatch):
    monkeypatch.setattr(module, "STALL_SECONDS", 0.1)
    pipe, slot, tracker, desktop = rig
    pipe.set_enabled(True)
    wait(lambda: desktop.releases)
    time.sleep(0.05)
    tracker.gate.clear()
    before = desktop.releases
    slot.put(frame(1))
    wait(lambda: desktop.releases > before)


def test_erro_repetido_desliga_e_avisa(rig):
    pipe, slot, tracker, desktop = rig
    pipe.set_enabled(True)
    tracker.fail = True
    for seq in range(3):
        slot.put(frame(seq))
        wait(lambda: slot._frame is None)
        time.sleep(0.02)
    wait(lambda: pipe.snapshot().error)
    assert not pipe.snapshot().enabled
    assert "quebrou" in pipe.snapshot().error


def test_falha_no_modelo_aparece_na_interface():
    def broken(busy):
        raise RuntimeError("sem internet")

    pipe = Pipeline(FrameSlot(), broken, FakeDesktop(), GestureConfig())
    pipe.start()
    wait(lambda: pipe.snapshot().error)
    pipe.set_enabled(True)
    assert not pipe.snapshot().enabled
    pipe.stop()


def test_nao_liga_durante_o_treino_nem_o_teste(rig):
    pipe, slot, _, desktop = rig
    pipe.start_training()
    pipe.set_enabled(True)
    assert not pipe.snapshot().enabled
    pipe.cancel_training()
    pipe.set_enabled(True)
    slot.put(frame(1))
    wait(lambda: pipe.snapshot().state.mode is Mode.PINCHING)
    pipe.set_frame_tap(lambda _: None)
    assert pipe.snapshot().state.mode is Mode.IDLE
    pipe.set_enabled(True)
    assert not pipe.snapshot().enabled


def test_gesto_grande_solta_a_janela_sem_video(rig, monkeypatch):
    pipe, slot, _, desktop = rig
    hold = BigOutput((ResizeStart(0.5, 0.5),), True, False, None, "")
    monkeypatch.setattr(pipe._big, "update", lambda *args: hold)
    pipe.set_enabled(True)
    slot.put(frame(1))
    wait(lambda: ResizeStart(0.5, 0.5) in desktop.commands)
    wait(lambda: desktop.commands[-1] == ReleaseAll())


def test_quem_digita_nao_ativa_a_mao(rig):
    pipe, slot, _, desktop = rig
    pipe._idle_seconds = lambda: 0.1
    pipe.set_enabled(True)
    slot.put(frame(1))
    wait(lambda: pipe.snapshot().frame is not None)
    assert not desktop.commands
    pipe._idle_seconds = lambda: 5.0
    slot.put(frame(2))
    wait(lambda: desktop.commands)


def test_girar_o_celular_mantem_o_controle(rig, monkeypatch):
    pipe, slot, tracker, desktop = rig
    pipe.set_enabled(True)
    slot.put(frame(1))
    wait(lambda: desktop.commands)
    resets = pipe._engine.resets
    monkeypatch.setattr(tracker, "process", lambda f: HandFrame(f.seq, f.t_recv, 9 / 16))
    slot.put(frame(2))
    wait(lambda: pipe.snapshot().hands.aspect == 9 / 16)
    assert pipe.snapshot().enabled and pipe._engine.resets == resets


def test_desvio_de_quadros_desliga_o_controle(rig):
    pipe, slot, _, desktop = rig
    pipe.set_enabled(True)
    seen = []
    pipe.set_frame_tap(seen.append)
    assert not pipe.snapshot().enabled
    slot.put(frame(7))
    wait(lambda: seen)
    assert desktop.commands == []


def test_slot_guarda_so_o_mais_novo():
    slot = FrameSlot()
    slot.put(frame(1))
    slot.put(frame(2))
    assert slot.take(0).seq == 2
    assert slot.take(0) is None


def test_rests_without_a_hand_and_wakes_with_one(monkeypatch):
    from airken.types import Hand

    class Tracker(FakeTracker):
        hands, count = (), 0

        def process(self, frame):
            self.count += 1
            return HandFrame(frame.seq, frame.t_recv, 16 / 9, self.hands)

    asked, on = [], [True]
    pipe = Pipeline(
        None, None, FakeDesktop(), GestureConfig(), on_rest=asked.append, economy=lambda: on[0]
    )
    pipe._seen_t = 0.0
    tracker, image, n = Tracker(), np.zeros((9, 16, 3), np.uint8), 0

    def go(seconds):
        nonlocal n
        before = tracker.count
        for _ in range(round(seconds * 60)):
            n += 1
            pipe._step(tracker, Frame(image, n, n / 60))
        return tracker.count - before

    assert go(5) == 300 and asked == []
    go(2)
    assert asked == [True] and go(2) < 30
    assert pipe.snapshot().frame.seq == n  # a prévia continua
    points = np.zeros((21, 2), np.float32)
    tracker.hands = (Hand("right", 0.9, points, np.zeros((21, 3), np.float32)),)
    go(0.2)
    assert asked == [True, False] and go(1) == 60
    tracker.hands = ()
    go(8)
    assert asked[-1] is True
    pipe.set_frame_tap(lambda frame: None)  # medindo a câmera: nada de descansar
    go(0.1)
    assert asked[-1] is False
    pipe.set_frame_tap(None)
    on[0] = False
    assert go(10) == 600
