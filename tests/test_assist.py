"""Responder, sugerir, perceber repetições e notar uma conversa."""

from __future__ import annotations

import math

import numpy as np
import pytest

from airken.config import BigConfig, GestureConfig, StageConfig
from airken.desktop.shell import NullShell
from airken.gestures.answer import Nod, Thumb
from airken.gestures.talk import Talk
from airken.offers import SECONDS, Downloads, Offer, Offers, target_of
from airken.pipeline import Pipeline
from airken.routines import TIMES, Routines
from airken.slips import Slips
from airken.stage import Stage
from airken.types import (
    Action,
    ButtonDown,
    Context,
    Face,
    Flick,
    GrabEnd,
    GrabStart,
    HandFrame,
    Mode,
    RingEnd,
    Shortcut,
)
from gesture_hands import FIST, LOOSE, OPEN, Pose, View, joints, render

THUMB = Pose((1.0, 1.0, 1.0, 1.0), (-0.085, -0.110, -0.015))


def thumb(roll=0.0):
    """Um punho com o polegar esticado, girado no plano da imagem."""
    points = joints(FIST).copy()
    base = points[2].copy()
    for i, far in ((3, 0.035), (4, 0.065)):
        points[i] = base + (0.0, -far, 0.0)
    # O punho visto de lado: os nós dos dedos ficam ao lado do polegar, não acima
    fingers = [i for i in range(21) if i > 4]
    points[fingers] = points[fingers] * (1.0, 0.4, 1.0) + (0.0, base[1] * 0.6 + 0.012, 0.0)
    return render(points, (0.5, 0.5), View(roll=roll))


def held(hand, seconds, start=0.0):
    for i in range(round(seconds * 30)):
        yield HandFrame(i, start + i / 30, 16 / 9, (hand,))


@pytest.mark.parametrize(("roll", "said"), [(0, ["yes"]), (180, ["no"]), (90, [])])
def test_thumb_answers_once_when_held(roll, said):
    reader = Thumb()
    assert [w for f in held(thumb(roll), 2.0) if (w := reader.update(f))] == said
    assert [w for f in held(thumb(roll), 0.4, 9.0) if (w := reader.update(f))] == []


@pytest.mark.parametrize("pose", [FIST, OPEN, LOOSE])
@pytest.mark.parametrize("roll", [0, 40, -40, 90, 180])
def test_everyday_hands_do_not_answer(pose, roll):
    reader, hand = Thumb(), render(joints(pose), (0.5, 0.5), View(roll=roll))
    assert not any(reader.update(f) for f in held(hand, 1.5))


@pytest.mark.parametrize(
    ("yaw", "pitch", "said"),
    [(0, 6, ["yes"]), (10, 0, ["no"]), (1, 1, []), (0, 3, [])],
)
def test_nodding_and_shaking(yaw, pitch, said):
    nod, found = Nod(), []
    for i in range(20):  # ~10 leituras por segundo
        s = math.sin(2 * math.pi * 1.6 * i / 10)
        if way := nod.update(i / 10, Face(yaw * s, pitch * s, 0, 0.5, 0.4, 0.2)):
            found.append(way)
    assert found[:1] == said


def test_a_single_look_down_is_not_a_yes():
    nod = Nod()
    for i in range(30):
        pitch = -15.0 if 10 < i < 20 else 0.0
        assert nod.update(i / 10, Face(0, pitch, 0, 0.5, 0.4, 0.2)) == ""


def waving(seconds, hertz, width, start=0.0):
    for i in range(round(seconds * 30)):
        off = width * math.sin(2 * math.pi * hertz * i / 30)
        hand = render(joints(LOOSE), (0.5 + off * 1.6 / (16 / 9), 0.5), View())
        yield HandFrame(i, start + i / 30, 16 / 9, (hand,))


def test_hands_that_never_stop_are_a_conversation():
    talk = Talk()
    assert sum(talk.update(f, ()) for f in waving(11, 1.0, 0.10)) == 1


def test_doing_something_or_resting_is_not():
    talk = Talk()
    for i, frame in enumerate(waving(20, 1.0, 0.10)):
        assert not talk.update(frame, (ButtonDown(0.5, 0.5),) if i % 150 == 0 else ())
    talk = Talk()
    assert not any(talk.update(f, ()) for f in waving(20, 0.2, 0.10))


# --- sugestões ---


def offer(key, done):
    return Offer(key, key, "Abrir", lambda: done.append(key))


def test_offers_wait_their_turn_expire_and_never_insist():
    now, done = [0.0], []
    offers = Offers(lambda: now[0])
    assert [offers.add(offer(k, done)) for k in "abcd"] == [True, True, True, False]
    assert not offers.add(offer("a", done))
    assert offers.current()[0].key == "a" and offers.current()[1] == 3
    offers.answer(True)
    offers.answer(False)
    assert done == ["a"] and offers.current()[0].key == "c"
    now[0] = SECONDS + 1
    assert offers.current() == (None, 0) and not offers.answer(True)


def test_a_download_is_offered_once_it_stops_growing(tmp_path):
    (tmp_path / "velho.pdf").write_bytes(b"1")
    found = []
    downloads = Downloads(tmp_path, found.append)
    downloads.look()
    (tmp_path / "novo.pdf.crdownload").write_bytes(b"1")
    downloads.look()
    (tmp_path / "novo.pdf.crdownload").rename(tmp_path / "novo.pdf")
    downloads.look()
    assert found == []
    (tmp_path / "novo.pdf").write_bytes(b"12")
    downloads.look()
    assert found == []
    for _ in range(3):
        downloads.look()
    assert found == [tmp_path / "novo.pdf"]


def test_programs_are_shown_in_the_folder_never_run(tmp_path):
    assert target_of(tmp_path / "a.pdf") == str(tmp_path / "a.pdf")
    for name in ("a.exe", "a.msi", "a.bat", "a.docm", "a.lnk", "a"):
        assert target_of(tmp_path / name) == str(tmp_path)


def test_repeated_steps_are_offered_once_and_remembered(tmp_path):
    found, path = [], tmp_path / "routines.json"
    routines = Routines(path, found.append)
    for n in range(TIMES + 2):
        if n == 1:
            routines = Routines(path, found.append)  # abriu o airken de novo
        for i, action in enumerate(("app:a", "act:volume_up", "layout:b")):
            routines.note(action, n * 1000 + i)
    assert found == [("app:a", "layout:b")]


def test_switching_back_and_forth_or_slowly_is_not_a_routine():
    found = []
    routines = Routines(None, found.append)
    for n in range(20):
        routines.note("app:a" if n % 2 else "app:b", n * 30.0)
    routines.note("text:segredo", 1000.0)
    assert found == [] and not any("text" in s for steps in routines._counts for s in steps)


# --- tudo junto ---


def pipe(context=None):
    stage = Stage(NullShell(), None, StageConfig())
    made = Pipeline(None, None, None, GestureConfig(), big=BigConfig(), stage=stage)
    made.offers = Offers()
    made._scene = lambda: context or Context()
    return made


def answer(made, hand, seconds=1.2, start=10.0):
    out = []
    for frame in held(hand, seconds, start):
        output = made._on_stage(made._advance(frame))
        made._publish(state=output.state)
        out += output.commands
    return [c.action for c in out if isinstance(c, Shortcut)]


@pytest.mark.parametrize(("roll", "yes"), [(0, True), (180, False)])
def test_thumb_answers_the_question_on_screen(roll, yes):
    made, said = pipe(), []
    made._stage.ask("Enviar?", said.append)
    assert answer(made, thumb(roll)) == [] and said == [yes]


@pytest.mark.parametrize(("roll", "action"), [(0, Action.CONFIRM), (180, Action.CANCEL)])
def test_thumb_answers_a_windows_box_once(roll, action):
    assert answer(pipe(Context(dialog=True)), thumb(roll), 2.5) == [action]


def test_thumb_means_nothing_without_a_question():
    assert answer(pipe(), thumb()) == []


def test_offer_shows_and_the_thumb_takes_it():
    made, done = pipe(), []
    made.offers.add(offer("a", done))
    answer(made, render(joints(LOOSE), (0.5, 0.5), View()), 0.2)
    assert made._stage.view.kind == "offer" and not made._stage.open
    answer(made, thumb(), 1.2, 20.0)
    assert done == ["a"] and made._stage.view.kind == ""


def test_gesturing_while_talking_turns_the_control_off():
    made = pipe()
    palm = render(joints(OPEN), (0.5, 0.5), View())
    answer(made, palm, 0.9, 1.0)
    assert made.snapshot().state.mode is Mode.POINTING
    modes = []
    for frame in waving(12, 1.0, 0.10, 2.0):
        made._publish(state=made._on_stage(made._advance(frame)).state)
        modes.append(made.snapshot().state.mode)
    assert modes[60] is Mode.POINTING and modes[-1] is Mode.IDLE
    assert np.isfinite(frame.t)


# --- diário de falhas ---


def hop(dx):
    return Flick(0.5, 0.5, dx, 0, 0.5, 0.5)


@pytest.mark.parametrize(
    ("commands", "slips"),
    [
        (((0.0, ButtonDown(0.5, 0.5)), (1.0, ButtonDown(0.53, 0.5))), ["slip-click"]),
        (((0.0, ButtonDown(0.5, 0.5)), (0.2, ButtonDown(0.5, 0.5))), []),  # duplo clique
        (((0.0, ButtonDown(0.5, 0.5)), (4.0, ButtonDown(0.53, 0.5))), []),
        (
            ((0.0, Flick(0.5, 0.5, 0.02, 0, 0.5, 0.5)), (0.5, Flick(0.6, 0.5, -0.02, 0, 0.6, 0.5))),
            ["slip-flick"],
        ),
        (
            ((0.0, Flick(0.5, 0.5, 0.02, 0, 0.5, 0.5)), (0.5, Flick(0.6, 0.5, 0.02, 0, 0.6, 0.5))),
            [],
        ),
        (((0.0, RingEnd(0.001, 0.0)), (1.0, RingEnd(0.05, 0.0))), ["slip-ring"]),
        (((0.0, GrabStart(0.5, 0.5)), (0.3, GrabEnd(0.5, 0.5))), ["slip-grab"]),
        (((0.0, GrabStart(0.5, 0.5)), (0.3, GrabEnd(0.7, 0.5))), []),
        (((0.0, Shortcut(Action.UNDO_WINDOW)),), ["slip-undo"]),
    ],
)
def test_what_had_to_be_redone_is_counted(commands, slips):
    diary = Slips()
    assert [s for t, c in commands for s in diary.watch((c,), t, 16 / 9)] == slips
