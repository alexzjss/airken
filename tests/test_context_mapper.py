"""O mapeador recebe a rolagem do ``Scroller`` real, com movimentos de velocidade em sino."""

from __future__ import annotations

import numpy as np
import pytest

from airken.context import ContextMapper
from airken.gestures.scroll import Scroller
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    Context,
    GrabStart,
    MoveTo,
    ReleaseAll,
    Scene,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
)

GENERAL, BROWSER = Context(), Context(Scene.BROWSER)
VIDEO, SLIDES = Context(Scene.VIDEO), Context(Scene.SLIDES)
RIGHT, LEFT, UP, DOWN = (1, 0), (-1, 0), (0, -1), (0, 1)  # imagem: y para baixo


class Hand:
    """``Motion`` mínimo: posição e velocidade em metros."""

    def __init__(self):
        self.pos, self.v = np.zeros(2), np.zeros(2)

    def velocity(self, t):
        return self.v

    @property
    def speed(self):
        return float(np.linalg.norm(self.v))


def stroke(way, meters, seconds, fps=30, settle=0.1):
    """Comandos por quadro de um movimento reto; ``settle`` = pausa antes de separar os dedos."""
    hand = Hand()
    scroller = Scroller(hand)
    way = np.array(way, float) / np.linalg.norm(way)
    frames = [(0.0, (ScrollStart(),))]
    count = round((seconds + settle) * fps)
    for i in range(1, count + 1):
        s = min(i / fps / seconds, 1.0)
        hand.pos = way * meters * (10 * s**3 - 15 * s**4 + 6 * s**5)
        hand.v = way * meters / seconds * (30 * s**2 - 60 * s**3 + 30 * s**4)
        frames.append((i / fps, tuple(scroller.update(i / fps, 1.0))))
    frames.append(((count + 1) / fps, tuple(scroller.finish((count + 1) / fps, 1.0))))
    return frames


def play(mapper, frames, context, start=10.0, drain=1.0):
    out = [(start + t, mapper.map(commands, context, start + t)) for t, commands in frames]
    last = out[-1][0]
    out += [(last + i / 30, mapper.map((), context, last + i / 30)) for i in range(1, 31)][
        : int(drain * 30)
    ]
    return out


def flat(out):
    return [c for _, commands in out for c in commands]


def actions(out):
    return [c.action for c in flat(out) if isinstance(c, Shortcut)]


def total(commands):
    scrolls = [c for c in commands if isinstance(c, Scroll)]
    return sum(c.dx for c in scrolls), sum(c.dy for c in scrolls)


def check_pairs(out):
    held = False
    for command in flat(out):
        if isinstance(command, ScrollStart):
            assert not held
            held = True
        elif isinstance(command, Scroll):
            assert held
        elif isinstance(command, ScrollEnd):
            assert held
            held = False
    assert not held


# --- Geral ---


@pytest.mark.parametrize("way", [RIGHT, UP, (1, 1)])
def test_general_is_untouched(way):
    frames = stroke(way, 0.1, 0.25)
    out = play(ContextMapper(), frames, GENERAL, drain=0)
    assert [c for _, c in out] == [c for _, c in frames]


@pytest.mark.parametrize("scene", Scene)
def test_other_commands_always_pass(scene):
    commands = (
        MoveTo(0.5, 0.5),
        ButtonDown(0.5, 0.5),
        ButtonUp(0.5, 0.5),
        GrabStart(0.1, 0.1),
        Shortcut(Action.TASK_VIEW),
        Shortcut(Action.PLAY_PAUSE),
        ReleaseAll(),
    )
    assert ContextMapper().map(commands, Context(scene), 1.0) == commands


@pytest.mark.parametrize("scene", Scene)
def test_palm_dictates_only_where_text_is_edited(scene):
    out = ContextMapper().map((Shortcut(Action.PLAY_PAUSE),), Context(scene, True), 1.0)
    expected = Action.PLAY_PAUSE if scene is Scene.VIDEO else Action.DICTATE
    assert out == (Shortcut(expected),)


# --- Vídeo ---


@pytest.mark.parametrize(
    ("way", "action"),
    [
        (UP, Action.VOLUME_UP),
        (DOWN, Action.VOLUME_DOWN),
        (RIGHT, Action.SEEK_FORWARD),
        (LEFT, Action.SEEK_BACK),
    ],
)
def test_video_directions(way, action):
    out = play(ContextMapper(), stroke(way, 0.06, 0.4), VIDEO)
    assert set(actions(out)) == {action}
    check_pairs(out)
    assert not any(isinstance(c, Scroll) for c in flat(out))
    assert [c for c in flat(out) if isinstance(c, ScrollEnd)] == [ScrollEnd()]


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("seconds", [0.2, 0.5, 1.2])
def test_video_steps_depend_on_distance_not_speed(seconds, fps):
    volume = actions(play(ContextMapper(), stroke(UP, 0.08, seconds, fps), VIDEO))
    seek = actions(play(ContextMapper(), stroke(RIGHT, 0.08, seconds, fps), VIDEO))
    assert 6 <= len(volume) <= 7
    assert len(seek) == 3


def test_video_diagonal_picks_one_axis():
    out = play(ContextMapper(), stroke((0.6, -1), 0.08, 0.4), VIDEO)
    assert set(actions(out)) == {Action.VOLUME_UP}


def test_video_ignores_tremor():
    mapper = ContextMapper()
    mapper.map((ScrollStart(), Scroll(0, -1.31)), VIDEO, 0.0)
    for i in range(1, 60):
        out = mapper.map((Scroll(0, 0.5 if i % 2 else -0.5),), VIDEO, i / 30)
        assert out == ()


def test_video_rate_is_limited():
    out = play(ContextMapper(), stroke(RIGHT, 0.12, 0.2, 60), VIDEO)
    times = [t for t, c in out if c and isinstance(c[-1], Shortcut)]
    assert len(times) == 5
    assert np.diff(times).min() >= 0.17


def test_video_can_change_axis_after_a_pause():
    mapper = ContextMapper()
    mapper.map((ScrollStart(), Scroll(0, -2)), VIDEO, 0.0)
    assert mapper.map((Scroll(-3, 0),), VIDEO, 0.1) == ()
    assert mapper.map((Scroll(-3, 0),), VIDEO, 1.0) == (Shortcut(Action.SEEK_FORWARD),)


def test_steps_never_reach_another_app():
    mapper = ContextMapper()
    first = mapper.map((ScrollStart(), Scroll(-9, 0)), VIDEO, 0.0)
    assert first == (ScrollStart(), Shortcut(Action.SEEK_FORWARD))
    assert mapper.map((), GENERAL, 1.0) == ()
    assert mapper.map((), VIDEO, 2.0) == ()


def test_release_drops_pending_steps():
    mapper = ContextMapper()
    mapper.map((ScrollStart(), Scroll(-9, 0)), VIDEO, 0.0)
    assert mapper.map((ReleaseAll(),), VIDEO, 1.0) == (ReleaseAll(),)
    assert mapper.map((), VIDEO, 2.0) == ()


# --- Navegador ---


@pytest.mark.parametrize("fps", [24, 30, 60])
@pytest.mark.parametrize("settle", [0.0, 0.1])
@pytest.mark.parametrize(("way", "action"), [(RIGHT, Action.BACK), (LEFT, Action.FORWARD)])
@pytest.mark.parametrize(("meters", "seconds"), [(0.07, 0.15), (0.10, 0.25), (0.14, 0.3)])
def test_browser_flick_navigates_once(way, action, meters, seconds, settle, fps):
    out = play(ContextMapper(), stroke(way, meters, seconds, fps, settle), BROWSER)
    assert actions(out) == [action]
    assert total(flat(out)) == (0, 0)
    assert flat(out)[-1] == ScrollEnd()  # sem embalo na página nova
    check_pairs(out)


@pytest.mark.parametrize(("meters", "seconds"), [(0.05, 0.5), (0.10, 0.9), (0.02, 0.3)])
def test_browser_slow_horizontal_still_scrolls(meters, seconds):
    frames = stroke(RIGHT, meters, seconds)
    out = play(ContextMapper(), frames, BROWSER)
    assert actions(out) == []
    assert total(flat(out)) == pytest.approx(total(c for _, cs in frames for c in cs))
    check_pairs(out)


@pytest.mark.parametrize("way", [UP, DOWN, (0.4, -1), (1, 1)])
@pytest.mark.parametrize("seconds", [0.15, 0.6])
def test_browser_vertical_is_never_delayed(way, seconds):
    frames = stroke(way, 0.1, seconds)
    out = play(ContextMapper(), frames, BROWSER, drain=0)
    assert [c for _, c in out] == [c for _, c in frames]


def test_browser_held_scroll_comes_out_even_if_fingers_stop():
    mapper = ContextMapper()
    mapper.map((ScrollStart(),), BROWSER, 0.0)
    assert mapper.map((Scroll(-2, 0),), BROWSER, 0.03) == ()
    assert mapper.map((), BROWSER, 0.10) == ()
    assert mapper.map((), BROWSER, 0.25) == (Scroll(-2, 0),)


def test_returning_hand_does_not_undo_the_flick():
    mapper = ContextMapper()
    out = play(mapper, stroke(RIGHT, 0.1, 0.2), BROWSER, 10.0, drain=0)
    out += play(mapper, stroke(LEFT, 0.1, 0.2), BROWSER, 10.8, drain=0)
    assert actions(out) == [Action.BACK]
    check_pairs(out)
    assert actions(play(mapper, stroke(LEFT, 0.1, 0.2), BROWSER, 14.0)) == [Action.FORWARD]


def test_repeated_flicks_navigate_each_time():
    mapper = ContextMapper()
    out = [a for i in range(3) for a in actions(play(mapper, FLICK, BROWSER, 10 + i * 0.6, 0))]
    assert out == [Action.BACK] * 3


FLICK = stroke(RIGHT, 0.1, 0.2)


# --- Slides ---


@pytest.mark.parametrize(("way", "action"), [(LEFT, Action.NEXT_SLIDE), (RIGHT, Action.PREV_SLIDE)])
@pytest.mark.parametrize("seconds", [0.15, 0.4])
def test_slides_move_one_at_a_time(way, action, seconds):
    out = play(ContextMapper(), stroke(way, 0.12, seconds), SLIDES)
    assert actions(out) == [action]
    assert total(flat(out)) == (0, 0)
    check_pairs(out)


def test_slides_ignore_vertical_scroll():
    # Cada clique da roda passaria um slide, e o embalo passaria vários
    out = flat(play(ContextMapper(), stroke(UP, 0.1, 0.2), SLIDES))
    assert out == [ScrollStart(), ScrollEnd()]


# --- Troca no meio do gesto ---


@pytest.mark.parametrize("before", [GENERAL, BROWSER, VIDEO, SLIDES])
@pytest.mark.parametrize("after", [GENERAL, BROWSER, VIDEO, SLIDES])
@pytest.mark.parametrize("cut", [2, 4, 7])
def test_context_change_keeps_pairs_and_never_acts_on_the_new_app(before, after, cut):
    if before == after:
        return
    mapper = ContextMapper()
    frames = stroke(RIGHT, 0.12, 0.3)
    out = play(mapper, frames[:cut], before, drain=0)
    late = play(mapper, frames[cut:], after)
    assert actions(late) == []
    check_pairs(out + late)


def test_reset_in_mid_gesture():
    mapper = ContextMapper()
    mapper.map((ScrollStart(), Scroll(-1, 0)), BROWSER, 0.0)
    mapper.reset()
    assert mapper.map((Scroll(-9, 0),), BROWSER, 0.1) == (Scroll(-9, 0),)


def test_hints_are_one_line_and_mention_dictation():
    mapper = ContextMapper()
    for scene in Scene:
        for editing in (False, True):
            hint = mapper.hint(Context(scene, editing))
            assert "\n" not in hint and len(hint) < 110
            assert ("dita" in hint) == (editing and scene is not Scene.VIDEO)


@pytest.mark.parametrize(
    ("scene", "action"),
    [
        (Scene.BROWSER, Action.NEXT_TAB),
        (Scene.PHOTOS, Action.SEEK_FORWARD),
        (Scene.GENERAL, Action.NEXT_WINDOW),
    ],
)
def test_sweeping_changes_what_is_side_by_side_there(scene, action):
    sweep = (Shortcut(Action.NEXT_WINDOW),)
    assert ContextMapper().map(sweep, Context(scene), 1.0) == (Shortcut(action),)
