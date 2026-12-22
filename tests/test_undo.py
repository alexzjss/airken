from __future__ import annotations

import math

import pytest

from airken.types import Action, GrabEnd, HandFrame, ReleaseAll, Shortcut
from airken.undo import SECONDS, Shake, Undo
from gesture_hands import LOOSE, View, joints, render


def wave(seconds, hertz, width, start=0.0, along=(1.0, 0.0)):
    for i in range(round(seconds * 30)):
        s = i / 30
        off = width * math.sin(2 * math.pi * hertz * s)
        view = View()
        at = (0.5 + off * along[0] * view.scale / view.aspect, 0.5 + off * along[1] * view.scale)
        yield HandFrame(i, start + s, view.aspect, (render(joints(LOOSE), at, view),))


@pytest.mark.parametrize(
    ("hertz", "width", "along", "times"),
    [
        (2.5, 0.05, (1, 0), 1),
        (2.5, 0.01, (1, 0), 0),  # tremor
        (0.6, 0.08, (1, 0), 0),  # apontando de um lado a outro
        (2.5, 0.05, (0, 1), 0),  # tchau não é, rolagem também não
    ],
)
def test_only_a_quick_sideways_shake_counts(hertz, width, along, times):
    shake = Shake()
    assert sum(shake.update(f) for f in wave(1.0, hertz, width, along=along)) == times


def test_shaking_undoes_the_last_thing_once():
    undo = Undo()
    undo.note((Shortcut(Action.CLOSE_TAB), ReleaseAll()), 1.0)
    assert undo.label(1.5) and undo.take() == ()
    for frame in wave(1.0, 2.5, 0.05, 2.0):
        undo.see(frame)
    assert undo.take() == (Shortcut(Action.REOPEN_TAB),)
    assert undo.take() == () and undo.label(3.0) == ""


def test_what_happened_long_ago_or_has_no_way_back_stays():
    for commands, start in (
        ((GrabEnd(0.5, 0.5),), 2.0 + SECONDS),
        ((GrabEnd(0.5, 0.5), Shortcut(Action.PLAY_PAUSE)), 2.0),
        ((), 2.0),
    ):
        undo = Undo()
        undo.note(commands, 1.0)
        for frame in wave(1.0, 2.5, 0.05, start):
            undo.see(frame)
        assert undo.take() == ()
