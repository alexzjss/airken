"""Conforto: movimentos curtos, tremor, toque leve, cabeça, mais pessoas e o celular."""

import asyncio
import os
import ssl
from dataclasses import replace
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import aiohttp
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import gesture_hands as sim
from airken.big import People
from airken.capture import CaptureServer
from airken.config import BigConfig, CaptureConfig, ComfortConfig, Config, GestureConfig
from airken.desktop import api as w
from airken.desktop.api import KeyEvent, MouseEvent
from airken.gestures.comfort import ComfortTest, describe
from airken.mine import Mine
from airken.pipeline import Pipeline
from airken.remote import ALLOWED, Remote
from airken.types import (
    BodyFrame,
    FrameSlot,
    HandFrame,
    Mode,
    ReleaseAll,
)
from airken.ui.panel import ControlPanel
from airken.vision.body import expression
from gesture_hands import LOOSE, LOOSE_TAP, OPEN, POINT, POINT_PINCH, Sim, View, joints, kinds

# --- a mão ---


def shaken(hand, secs, size):
    """A mão parada com um tremor de 5 a 6 Hz; devolve por onde o cursor andou."""
    path = []
    for _ in range(round(secs * hand.fps)):
        t = hand.t * 2 * np.pi
        shake = size * np.array([np.sin(6 * t), np.cos(5.2 * t)])
        hand.feed(hand.hand(at=hand.at + shake))
        path.append(hand.cursor)
    return np.ptp(path, axis=0)


def test_steadiness_calms_a_trembling_hand():
    spans = []
    for steady in (0.0, 1.0):
        hand = Sim(config=GestureConfig(steady=steady), noise=0.001).arm()
        hand.go(POINT, secs=0.3)
        hand.hold(0.4)
        spans.append(shaken(hand, 2.0, 0.003).max())
    assert spans[1] < 0.35 * spans[0]


def test_a_short_reach_moves_as_far_with_half_the_hand():
    ends = []
    for reach in (1.0, 0.5):
        hand = Sim(config=GestureConfig(reach=reach)).arm()
        hand.go(POINT, secs=0.3)
        start = hand.cursor
        hand.go(to=(0.08 * reach, 0), secs=0.35)
        hand.hold(0.3)
        ends.append(hand.cursor[0] - start[0])
        assert not kinds([c for _, c in hand.log])
    assert ends[1] == pytest.approx(ends[0], rel=0.1) and ends[0] > 0.2


def halfway(hand, mix):
    """Pinça que só fecha até ``mix`` do caminho."""
    out = []
    for amount in (*np.linspace(0, mix, 5), mix, mix, *np.linspace(mix, 0, 5), *[0] * 15):
        out += hand.feed(hand.hand(POINT, None, POINT_PINCH, float(amount)))
    return kinds(out).count("ButtonDown")


def test_a_light_touch_is_enough_for_a_tired_hand():
    clicks = []
    for ease in (0.0, 1.0):
        hand = Sim(config=GestureConfig(ease=ease), noise=0.001).arm()
        hand.go(POINT, secs=0.3)
        hand.hold(0.3)
        clicks.append(sum(halfway(hand, 0.42) for _ in range(6)))
    assert clicks == [0, 6]


def test_an_eased_hand_does_not_click_by_itself():
    hand = Sim(config=GestureConfig(ease=1.0, steady=0.5, reach=0.6), noise=0.0012, seed=4).arm()
    for _ in range(12):
        for pose in (POINT, OPEN, sim.TWO, POINT):
            hand.go(pose, to=hand.rng.uniform(-0.04, 0.04, 2), secs=0.35)
    assert "ButtonDown" not in kinds([c for _, c in hand.log])


def run_test(size=0.0, span=0.2, depth=1.0, side="right"):
    test, hand = ComfortTest(GestureConfig()), Sim(side=side, noise=0.0006)
    status = None

    def feed(at, mix=0.0):
        nonlocal status
        hand.t += 1 / 30
        shake = size * np.array([np.sin(38 * hand.t), np.cos(33 * hand.t)])
        found = hand.hand(LOOSE, np.asarray(at) + shake, LOOSE_TAP, mix)
        status = test.update(HandFrame(0, hand.t, 16 / 9, (found,)))

    for _ in range(1500):
        if status is None or status.step == "still":
            feed((0, 0))
        elif status.step == "wide":
            feed((span / 2 * np.sin(hand.t * 4), 0))
        elif status.step == "light":
            feed((0, 0), depth * max(0.0, np.sin(hand.t * 5)))
        else:
            break
    return status


def test_the_quick_test_leaves_a_comfortable_hand_alone():
    status = run_test()
    assert status.step == "done"
    assert status.profile == {"steady": 0.0, "reach": 1.0, "ease": 0.0, "control_side": "right"}
    assert "ótimos" in describe(status.profile)[-1]


def test_the_quick_test_adapts_to_a_shaky_short_and_tired_hand():
    profile = run_test(size=0.003, span=0.08, depth=0.55, side="left").profile
    assert profile["steady"] > 0.3 and 0.35 <= profile["reach"] < 0.65 and profile["ease"] > 0.3
    assert profile["control_side"] == "left" and len(describe(profile)) == 4


def test_the_quick_test_gives_up_without_a_hand():
    test = ComfortTest(GestureConfig())
    steps = {test.update(HandFrame(0, i / 20, 16 / 9)).step for i in range(1, 500)}
    assert steps == {"still", "failed"}


def test_both_eyes_count_for_a_blink():
    def shapes(**scores):
        return [SimpleNamespace(category_name=n, score=s) for n, s in scores.items()]

    assert expression(shapes(eyeBlinkLeft=0.9, eyeBlinkRight=0.1, jawOpen=0.4)) == (0.1, 0.4)
    assert expression([]) == (0.0, 0.0)


class Desk:
    def execute(self, command):
        pass

    def release_all(self):
        pass


class Watched:
    owner = None

    def __init__(self):
        self.now = None

    def latest(self):
        return self.now


def piped(**comfort):
    body = Watched()
    pipe = Pipeline(
        None, None, Desk(), GestureConfig(), big=BigConfig(), body=body,
        comfort=ComfortConfig(**comfort),
    )  # fmt: skip
    return pipe, body


# --- mais gente ---


def person(x, y=0.5, size=0.16, wrists=((None, None), (None, None))):
    """Corpo de frente; ``x`` do peito na imagem 16:9 e ombros a ``size`` alturas."""
    pose = np.zeros((33, 3), np.float32)
    half = size / 2 / (16 / 9)
    pose[0] = (x, y - size, 0.9)
    pose[11], pose[12] = (x - half, y, 0.9), (x + half, y, 0.9)
    for index, spot in zip((15, 16), wrists, strict=True):
        if spot[0] is not None:
            pose[index] = (*spot, 0.9)
    return pose


def hand_at(x, y=0.45, pose=OPEN, scale=0.8):
    return sim.render(joints(pose), (x, y), View(scale=scale))


def crowd(people, t, hands, bodies, acting=None):
    frame = HandFrame(0, t, 16 / 9, tuple(hands))
    return people.update(frame, BodyFrame(t, 16 / 9, pose=bodies[0], people=tuple(bodies)), acting)


def test_others_are_ignored_even_when_the_owner_moves():
    people = People()
    me, other = person(0.3), person(0.7)
    a, b = hand_at(0.33), hand_at(0.66, pose=LOOSE)
    seen, _ = crowd(people, 1.0, (a, b), (me, other))
    assert len(seen.hands) == 2  # ninguém ligou ainda
    crowd(people, 1.1, (a, b), (me, other), acting=(0.33 * 16 / 9, 0.45, 0.8))
    for i in range(20):
        t, x = 1.2 + i / 10, 0.3 + i * 0.005
        mine = hand_at(x + 0.03, pose=LOOSE)
        seen, body = crowd(people, t, (b, mine), (other, person(x)))
        assert seen.hands == (mine,)
        assert body.pose[0, 0] == pytest.approx(x) and people.head[0] == pytest.approx(x)
    seen, _ = crowd(people, 3.3, (b,), (other,))  # só a outra pessoa ficou
    assert seen.hands == ()
    for i in range(50):
        seen, _ = crowd(people, 3.4 + i / 10, (b,), (other,))
    assert seen.hands == (b,) and people.owner is None  # a vez ficou livre


def test_two_open_palms_hand_the_control_over():
    people = People()
    me, other = person(0.3), person(0.7)
    a, b = hand_at(0.33), hand_at(0.66)
    crowd(people, 1.0, (a,), (me, other), acting=(0.33 * 16 / 9, 0.45, 0.8))
    for i in range(1, 8):
        seen, _ = crowd(people, 1.0 + i / 10, (a, b), (me, other))
        assert seen.hands == (a,) and not people.passed
    for i in range(8, 14):
        seen, _ = crowd(people, 1.0 + i / 10, (a, b), (me, other))
        if people.passed:
            break
    assert people.passed and seen.hands == (b,)
    seen, _ = crowd(people, 2.6, (a, b), (me, other))
    assert not people.passed and seen.hands == (b,)
    for i in range(20):  # as mesmas palmas não devolvem a vez
        assert crowd(people, 2.7 + i / 10, (a, b), (me, other))[0].hands == (b,)


def test_the_pipeline_follows_the_owner_and_lets_go_when_passing():
    pipe, body = piped(owner=True)
    me, other, out = person(0.3), person(0.7), []

    def frame(t, *hands):
        body.now = BodyFrame(t, 16 / 9, pose=me, people=(me, other))
        output = pipe._advance(pipe._only_owner(HandFrame(0, t, 16 / 9, hands)))
        out.extend(output.commands)
        return output.state.mode

    t = 1.0
    for _ in range(30):
        mode = frame(t := t + 1 / 30, hand_at(0.33))
    assert mode is Mode.POINTING
    for _ in range(30):  # a palma do outro sozinha não faz nada
        mode = frame(t := t + 1 / 30, hand_at(0.33, pose=LOOSE), hand_at(0.66))
    assert mode is Mode.POINTING and pipe._people.passing == 0
    out.clear()
    for _ in range(60):
        frame(t := t + 1 / 30, hand_at(0.33), hand_at(0.66))
    assert any(isinstance(c, ReleaseAll) for c in out)
    assert pipe._engine.hand[0] == pytest.approx(0.66 * 16 / 9, abs=0.06)


# --- o celular ---


def test_only_known_messages_reach_the_pc():
    sent = []
    remote = Remote(sent.append)
    assert not remote.handle({"click": "left"}) and sent == []  # desligado
    remote.enabled = True
    bad = [
        None, [], {}, {"key": "win+r"}, {"key": ["enter"]}, {"text": "x" * 501}, {"move": [1]},
        {"move": ["1", 2]}, {"move": [float("nan"), 0]}, {"hold": 1}, {"run": "calc"},
        {"click": "left", "key": "enter"}, {"move": [True, 1]},
    ]  # fmt: skip
    assert not any(remote.handle(message) for message in bad) and sent == []
    assert remote.handle({"move": [0.6, -0.6]}) and remote.handle({"move": [0.6, -0.6]})
    assert sent == [[MouseEvent(w.MOUSE_MOVE, 1, -1)]]
    sent.clear()
    remote.handle({"scroll": [0, 60]})
    remote.handle({"text": "é\x07"})
    remote.handle({"key": "alt+tab"})
    assert sent[0] == [MouseEvent(w.MOUSE_WHEEL, data=60)]
    assert sent[1] == [KeyEvent(ord("é"), True, True), KeyEvent(ord("é"), False, True)]
    assert len(sent[2]) == 4
    from airken.desktop.shell import chord

    assert all(chord(key) for key in ALLOWED)


def test_a_lost_phone_never_leaves_the_button_down():
    sent = []
    remote = Remote(sent.append)
    remote.enabled = True
    remote.handle({"hold": True})
    remote.release()
    remote.release()
    assert sent == [[MouseEvent(w.MOUSE_LEFTDOWN)], [MouseEvent(w.MOUSE_LEFTUP)]]


@pytest.fixture
def pad(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRKEN_HOME", str(tmp_path))
    got, gone = [], []
    server = CaptureServer(
        CaptureConfig(port=0, host="127.0.0.1"), FrameSlot(), lambda status: None,
        on_pad=got.append, on_pad_gone=lambda: gone.append(1),
    )  # fmt: skip
    server.start()
    yield server, got, gone
    server.stop()


NO_VERIFY = ssl.create_default_context()
NO_VERIFY.check_hostname = False
NO_VERIFY.verify_mode = ssl.CERT_NONE


def dialled(server, *messages, token=None, origin=None, then=lambda: None):
    """Conecta, manda e devolve (boas-vindas, código de fechamento)."""
    base, real = server.url.split("/#")

    async def go():
        async with aiohttp.ClientSession() as session:
            headers = {"Origin": base if origin is None else origin}
            async with session.ws_connect(
                base + "/api/pad", ssl=NO_VERIFY, headers=headers
            ) as socket:
                await socket.send_str(real if token is None else token)
                first = await socket.receive(timeout=5)
                if first.type is not aiohttp.WSMsgType.TEXT:
                    return "", first.data
                for message in messages:
                    await socket.send_str(message)
                await asyncio.sleep(0.2)
                await asyncio.to_thread(then)
                last = await socket.receive(timeout=5) if messages else None
                # O código que veio no aviso: ``close_code`` vira 1006 se a resposta a ele falhar
                return first.data, last.data if last else None

    return asyncio.run(go())


def test_the_pad_needs_permission_token_and_origin(pad):
    server, got, gone = pad
    assert dialled(server) == ("", 4001)  # desligado no PC
    server.allow_pad(True)
    assert dialled(server, token="errado") == ("", 4003)
    with pytest.raises(aiohttp.WSServerHandshakeError):
        dialled(server, origin="https://outro.site")
    answer = dialled(
        server, '{"click":"left"}', "{quebrado", '{"hold":true}', then=server.drop_pads
    )
    assert answer == ("ok", 4000)  # o F8 derruba, e o celular sabe por quê
    assert got == [{"click": "left"}, {"hold": True}] and gone == [1]


def test_wrong_tokens_run_out(pad):
    server, *_ = pad
    server.allow_pad(True)
    for _ in range(10):
        assert dialled(server, token="x")[1] == 4003
    with pytest.raises(aiohttp.WSServerHandshakeError) as caught:
        dialled(server)
    assert caught.value.status == 429


# --- a página ---


@pytest.fixture
def panel(tmp_path):
    QApplication.instance() or QApplication([])
    panel = ControlPanel(Config(), Mine(tmp_path / "mine.json"))
    panel.show()
    panel.show_custom()
    yield panel
    panel.close()


def test_the_page_changes_the_settings(panel):
    page, config = panel.custom_page.comfort, panel.config
    page.steady.setValue(40)
    page.owner.click()
    page.phone.click()
    assert config.gestures.steady == 0.4 and config.comfort.owner and config.comfort.phone


def test_the_quick_test_uses_the_training_screen_and_can_be_undone(panel):
    asked = []
    panel.comfort_requested.connect(lambda: asked.append(1))
    page = panel.custom_page.comfort
    page.set_ready(True)
    panel.config.gestures.reach = 0.8
    page.test_button.click()
    panel.set_training("still", 0.3, "")
    assert asked == [1] and panel.views.currentWidget() is panel.body
    assert [tile.name for tile in panel.training.tiles][0] == "Parada"
    profile = {"steady": 0.5, "reach": 0.5, "ease": 0.0, "control_side": "left"}
    for name, value in profile.items():
        setattr(panel.config.gestures, name, value)
    panel.set_training("done", 1, "")
    page.set_result(profile)
    panel.training.closed.emit()
    assert panel.views.currentWidget() is panel.custom_page
    assert page.steady.value() == 50 and "esquerda" in page.result.text()
    page.undo_button.click()
    gestures = panel.config.gestures
    assert (gestures.reach, gestures.steady, gestures.control_side) == (0.8, 0.0, "any")
    panel._start_training("train")
    assert len(panel.training.tiles) == 4


def test_comfort_survives_a_restart(tmp_path):
    config = Config()
    config.comfort = replace(config.comfort, owner=True, phone=True)
    config.gestures.reach = 0.6
    config.save(tmp_path / "config.json")
    again = Config.load(tmp_path / "config.json")
    assert again.comfort == config.comfort and again.gestures.reach == 0.6
