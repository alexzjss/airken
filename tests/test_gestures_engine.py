import math
from dataclasses import replace

import numpy as np
import pytest

from airken.config import GestureConfig
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Direction,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    RingEnd,
    Scroll,
    ScrollEnd,
    ScrollStart,
)
from gesture_hands import (
    FIST,
    GRIP,
    LOOSE,
    LOOSE_MIDDLE,
    LOOSE_TAP,
    LOOSE_TWO,
    LOOSE_V,
    LOOSE_V_TAP,
    MIDDLE_PINCH,
    OBLIQUE,
    OPEN,
    PINCH,
    POINT,
    POINT_PINCH,
    TWO,
    Pose,
    Sim,
    joints,
    kinds,
    render,
)

FPS = [24, 60]
NOISE = 0.0012  # ~1 px em 720p


@pytest.fixture(params=FPS)
def sim(request) -> Sim:
    return Sim(fps=request.param, noise=NOISE)


def of(commands, kind):
    return [c for c in commands if isinstance(c, kind)]


def user(seed=0, **view) -> Sim:
    """O cenário do primeiro teste real: retrato, 24 quadros/s, vista oblíqua, rótulo oscilando."""
    return Sim(seed=seed, **{**OBLIQUE, "fps": 24, "flicker": 0.08, **view})


def grab(sim, at=(0.0, 0.0), cursor=(0.5, 0.5)):
    sim.engine.start = cursor
    sim.arm(at)
    out = sim.go(FIST, secs=0.2) + sim.hold(0.2)
    assert kinds(out) == ["GrabStart"]
    return of(out, GrabStart)[0]


# --- Ativação ---


def test_open_palm_arms_after_hold(sim):
    assert sim.hold(0.3) == []
    assert sim.states[-1].mode is Mode.ARMING
    assert 0.3 < sim.states[-1].progress < 0.8
    out = sim.hold(0.4)
    assert sim.mode is Mode.POINTING
    assert kinds(out) == [] and of(out, MoveTo)


@pytest.mark.parametrize("pose", [POINT, PINCH, FIST, TWO])
def test_other_poses_never_arm(sim, pose):
    sim.pose = pose
    assert sim.hold(1.5) == []
    assert sim.mode is Mode.IDLE


def test_back_of_hand_and_waving_do_not_arm(sim):
    sim.turn(yaw=180)
    sim.hold(1.0)
    assert sim.mode is Mode.IDLE
    sim.turn(yaw=0)
    for i in range(6):
        sim.go(to=(0.2 if i % 2 else -0.2, 0.0), secs=0.25)
    assert not sim.log


def test_arming_is_cancelled_by_closing_but_survives_one_bad_frame(sim):
    sim.hold(0.25)
    sim.feed()
    sim.hold(0.1)
    assert sim.mode is Mode.ARMING
    sim.go(FIST, secs=0.1)
    sim.hold(0.3)
    assert sim.mode is Mode.IDLE and not sim.log


def test_control_side_restricts_arming():
    sim = Sim(config=GestureConfig(control_side="left"))
    sim.hold(1.0)
    assert sim.mode is Mode.IDLE
    sim.turn(side="left")
    sim.hold(1.0)
    assert sim.mode is Mode.POINTING


# --- Perder a mão ---


def test_a_hand_that_vanishes_briefly_comes_back_without_the_palm(sim):
    sim.arm()
    sim.go(LOOSE)
    sim.gone(0.6)
    assert sim.mode is Mode.IDLE
    sim.engine.start = (0.3, 0.7)
    assert not of(sim.hold(0.2), ButtonDown)
    assert sim.mode is Mode.POINTING
    assert sim.cursor == pytest.approx((0.3, 0.7), abs=0.03)


def test_a_hand_lost_for_long_or_back_elsewhere_needs_the_palm(sim):
    sim.arm()
    sim.go(LOOSE)
    sim.gone(2.0)
    sim.hold(0.4)
    assert sim.mode is Mode.IDLE
    sim.go(OPEN)
    sim.hold(0.9)
    assert sim.mode is Mode.POINTING
    sim.go(LOOSE)
    sim.gone(0.6)
    sim.at = np.array((0.5, 0.2))
    sim.hold(0.2)
    assert sim.mode is Mode.IDLE


@pytest.mark.parametrize("how", ["frames", "tick", "gap"])
def test_losing_the_hand_releases_everything(sim, how):
    sim.arm()
    sim.go(PINCH)
    sim.hold(0.1)
    assert sim.mode is Mode.PINCHING
    if how == "frames":
        out = sim.gone(0.4)
    elif how == "tick":
        assert sim.tick(0.2) == []
        out = sim.tick(0.1) + sim.tick(0.1)
    else:
        sim.t += 0.5
        out = sim.feed(sim.hand())
    assert out == [ReleaseAll()]
    assert sim.mode is Mode.IDLE
    # Reaparecer pinçando não faz nada: é preciso ativar de novo
    assert sim.hold(1.0) == []


def test_short_dropout_keeps_the_drag(sim):
    sim.arm()
    sim.go(PINCH)
    sim.hold(0.1)
    sim.gone(0.15)
    assert kinds(sim.hold(0.2)) == []
    assert sim.mode is Mode.PINCHING


@pytest.mark.parametrize("aspect", [9 / 16, 16 / 9])
def test_dropping_the_hand_is_a_clutch(aspect):
    sim = Sim(fps=24, aspect=aspect, noise=NOISE).arm()
    sim.go(LOOSE_V)
    sim.go(to=(0.04, -0.03), secs=0.4)
    sim.hold(0.3)
    before = sim.cursor
    bottom = 0.56 / sim.view.scale
    out = sim.go(to=(0.04, bottom), secs=0.4) + sim.hold(0.4)
    assert kinds(out) == ["ReleaseAll"]
    assert sim.engine.start == pytest.approx(tuple(before), abs=0.02)
    assert sim.hold(1.0) == []
    # De volta, o cursor continua de onde estava
    sim.pose, sim.at = OPEN, np.zeros(2)
    sim.hold(0.5)
    assert sim.cursor == pytest.approx(before, abs=0.02)


def test_hanging_fingers_deactivate(sim):
    sim.arm()
    sim.turn(roll=170)
    assert kinds(sim.hold(0.6)) == ["ReleaseAll"]


@pytest.mark.parametrize("aspect", [9 / 16, 16 / 9])
def test_a_hand_resting_low_keeps_control(aspect):
    low = 0.38 / 1.2
    sim = Sim(fps=24, aspect=aspect, scale=1.2, pitch=-50, noise=NOISE).arm((0.0, low))
    out = sim.go(LOOSE) + sim.hold(1.0) + sim.go(to=(0.05, low + 0.03)) + sim.hold(1.0)
    assert kinds(out) == []
    assert sim.mode is Mode.POINTING


def test_start_and_quick_rearm():
    sim = Sim()
    sim.engine.start = (0.2, 0.9)
    sim.arm()
    assert sim.cursor == pytest.approx((0.2, 0.9), abs=0.01)
    sim.gone(0.4)
    assert sim.mode is Mode.IDLE
    sim.hold(0.35)  # metade do tempo normal
    assert sim.mode is Mode.POINTING


def test_reset_releases_only_when_active():
    sim = Sim()
    assert sim.engine.reset().commands == ()
    sim.arm()
    out = sim.engine.reset()
    assert out.commands == (ReleaseAll(),) and out.state.mode is Mode.IDLE
    assert sim.engine.reset().commands == ()


# --- Cursor ---


def travel(to, secs, **kw) -> np.ndarray:
    """Pixels percorridos em uma tela 1920x1080."""
    sim = Sim(**{"noise": 0.0, **kw}).arm()
    sim.go(to=to, secs=secs)
    sim.hold(0.5)
    return (sim.cursor - 0.5) * (1920, 1080)


FORMATS = [9 / 16, 3 / 4, 4 / 3, 16 / 9]


@pytest.mark.parametrize("aspect", FORMATS)
@pytest.mark.parametrize("scale", [0.5, 1.6])
def test_same_motion_same_pixels_in_any_format_and_distance(aspect, scale):
    reference = travel((0.03, 0.0), 0.4)[0]
    right = travel((0.03, 0.0), 0.4, aspect=aspect, scale=scale)
    down = travel((0.0, 0.03), 0.4, aspect=aspect, scale=scale)
    assert right == pytest.approx((reference, 0), abs=2)
    assert down == pytest.approx((0, reference), abs=2)


@pytest.mark.parametrize("secs", [0.25, 0.6, 1.5])
def test_travel_does_not_depend_on_the_frame_rate(secs):
    far = [travel((0.03, 0.0), secs, fps=fps)[0] for fps in (20, 24, 30, 60)]
    assert max(far) < 1.10 * min(far)


def test_slow_is_precise_and_fast_crosses_the_screen():
    assert 3 < travel((0.003, 0.0), 0.5)[0] < 8  # 3 mm: um ajuste fino, sem zona morta
    sim = Sim(fps=24)
    sim.engine.start = (0.0, 0.5)
    sim.arm((-0.06, 0.0))
    sim.go(to=(0.05, 0.0), secs=0.2)
    sim.hold(0.2)
    assert sim.cursor[0] > 0.95


def test_overshoot_is_discarded(sim):
    sim.arm()
    sim.go(to=(0.2, 0.0), secs=0.3)
    assert sim.cursor[0] == 1.0
    sim.hold(0.3)
    sim.go(to=(0.19, 0.0), secs=0.3)
    assert sim.cursor[0] < 0.99


def test_still_hand_gives_a_still_cursor(sim):
    sim.arm()
    sim.go(POINT)
    sim.hold(0.3)
    moves = np.array([(c.x, c.y) for c in of(sim.hold(1.5), MoveTo)])
    assert np.ptp(moves * (1920, 1080), axis=0).max() < 6


def test_user_resting_hand_is_steady():
    spans = []
    for seed in range(6):
        sim = user(seed).arm()
        sim.go(LOOSE)
        sim.hold(0.5)
        moves = np.array([(c.x, c.y) for c in of(sim.hold(1.5), MoveTo)])
        spans.append(np.ptp(moves * (1920, 1080), axis=0).max())
    assert np.median(spans) < 3


@pytest.mark.parametrize("before, after", [(9 / 16, 16 / 9), (16 / 9, 9 / 16)])
@pytest.mark.parametrize("pose", [LOOSE_V, PINCH, FIST, TWO])
def test_rotating_the_phone_mid_use(before, after, pose):
    sim = Sim(fps=24, aspect=before, scale=1.0, noise=NOISE).arm()
    sim.go(pose)
    sim.hold(0.3)
    held = sim.mode is not Mode.POINTING
    cursor = sim.cursor
    sim.turn(aspect=after, scale=1.6)
    out = sim.hold(1.0)
    expected = ["ReleaseAll"] if held else []
    assert kinds(out, "ScrollStart") == expected
    assert sim.cursor == pytest.approx(cursor, abs=0.01)
    out = sim.go(OPEN) + sim.hold(0.4)
    assert "ButtonDown" not in kinds(out) and "GrabStart" not in kinds(out)
    assert kinds(sim.go(PINCH) + sim.hold(0.1)) == ["ButtonDown"]


# --- Clique ---


@pytest.mark.parametrize("pinch", [PINCH, GRIP, POINT_PINCH])
@pytest.mark.parametrize("rest", [OPEN, POINT])
def test_click_lands_where_the_user_aimed(sim, rest, pinch):
    sim.arm()
    sim.go(rest)
    sim.hold(0.4)
    aim = sim.cursor
    # A mão escorrega um pouco enquanto pinça
    out = sim.go(pinch, to=(0.004, 0.004), secs=0.15) + sim.hold(0.12) + sim.go(rest, secs=0.15)
    out += sim.hold(0.2)
    assert kinds(out) == ["ButtonDown", "ButtonUp"]
    down, up = of(out, ButtonDown)[0], of(out, ButtonUp)[0]
    assert down.button == "left"
    assert (down.x, down.y) == pytest.approx(tuple(aim), abs=0.006)
    assert (up.x, up.y) == (down.x, down.y)


def test_double_click_hits_the_same_pixel(sim):
    sim.arm()
    out = []
    for _ in range(2):
        out += sim.go(PINCH, secs=0.12) + sim.hold(0.1) + sim.go(OPEN, secs=0.12)
    out += sim.hold(0.2)
    assert kinds(out) == ["ButtonDown", "ButtonUp"] * 2
    downs = of(out, ButtonDown)
    assert downs[0] == downs[1]


def test_double_tap_with_barely_open_fingers():
    ajar = Pose(GRIP.curls, (-0.026, 0.020, -0.012), 8)  # ~3 cm entre as pontas
    sim = Sim(fps=30, noise=NOISE).arm()
    out = sim.go(GRIP) + sim.hold(0.1) + sim.go(ajar, secs=0.1) + sim.hold(0.07)
    out += sim.go(GRIP, secs=0.1) + sim.hold(0.1) + sim.go(OPEN)
    out += sim.hold(0.1)
    assert kinds(out) == ["ButtonDown", "ButtonUp"] * 2


@pytest.mark.parametrize("rest, tap", [(LOOSE, LOOSE_TAP), (LOOSE_V, LOOSE_V_TAP)])
def test_user_taps_click(rest, tap):
    hits = 0
    for seed in range(8):
        sim = user(seed).arm()
        sim.go(rest)
        sim.hold(0.5)
        aim = sim.cursor
        out = sim.go(tap, secs=0.12) + sim.hold(0.08) + sim.go(rest, secs=0.12) + sim.hold(0.2)
        down = of(out, ButtonDown)
        hits += (
            kinds(out) == ["ButtonDown", "ButtonUp"]
            and down[0].button == "left"
            and np.abs((np.array([down[0].x, down[0].y]) - aim) * (1920, 1080)).max() < 12
        )
    assert hits >= 7


def test_user_pointing_does_not_click():
    rng = np.random.default_rng(3)
    out = []
    for rest in (LOOSE, LOOSE_V, OPEN):
        sim = user(5).arm()
        for _ in range(12):
            curls = np.clip(np.array(rest.curls) + rng.normal(0, 0.04, 4), 0, 1)
            thumb = np.array(rest.thumb) + rng.normal(0, 0.005, 3)
            pose = replace(rest, curls=tuple(curls), thumb=tuple(thumb))
            out += sim.go(pose, to=rng.uniform(-0.08, 0.08, 2), secs=float(rng.uniform(0.2, 0.7)))
    assert kinds(out) == []


def test_drag_starts_after_a_threshold_without_a_jump(sim):
    sim.arm()
    out = sim.go(PINCH) + sim.hold(0.35)
    down = of(out, ButtonDown)[0]
    assert not of(sim.go(to=(0.004, 0.0), secs=0.2), MoveTo)  # tremor: ainda é clique
    out = sim.go(to=(0.05, 0.02), secs=0.8) + sim.hold(0.3)
    path = [(down.x, down.y)] + [(c.x, c.y) for c in of(out, MoveTo)]
    assert np.abs(np.diff(path, axis=0)).max() < 0.05
    assert path[-1][0] > down.x + 0.08 and path[-1][1] > down.y + 0.04
    out = sim.go(OPEN) + sim.hold(0.3)
    assert kinds(out) == ["ButtonUp"]
    up = of(out, ButtonUp)[0]
    assert (up.x, up.y) == pytest.approx(path[-1], abs=0.01)


def test_middle_pinch_is_a_single_right_click(sim):
    sim.arm()
    sim.hold(0.2)
    out = sim.go(MIDDLE_PINCH) + sim.hold(0.1) + sim.go(OPEN) + sim.hold(0.2)
    assert kinds(out) == ["ButtonDown", "ButtonUp"]
    assert {c.button for c in of(out, (ButtonDown, ButtonUp))} == {"right"}


def test_holding_the_middle_pinch_opens_the_ring_and_moves_only_the_choice(sim):
    sim.arm()
    sim.hold(0.2)
    before = sim.cursor
    out = sim.go(MIDDLE_PINCH) + sim.hold(0.6)
    assert kinds(out, "RingMove") == ["RingStart"] and sim.mode is Mode.CHOOSING
    out = sim.go(to=(0.03, 0.0), secs=0.2) + sim.hold(0.1)
    out += sim.go(OPEN) + sim.hold(0.2)
    assert kinds(out, "RingMove") == ["RingEnd"]
    end = of(out, RingEnd)[0]
    assert end.dx == pytest.approx(0.03, abs=0.008) and abs(end.dy) < 0.008
    assert sim.mode is Mode.POINTING
    assert np.abs(sim.cursor - before).max() < 0.03


def test_whoever_knows_the_way_does_not_wait_for_the_ring(sim):
    sim.arm()
    sim.hold(0.2)
    sim.go(MIDDLE_PINCH)
    out = sim.go(to=(0.0, -0.035), secs=0.15) + sim.go(OPEN) + sim.hold(0.2)
    assert kinds(out, "RingMove") == ["RingStart", "RingEnd"]
    assert of(out, RingEnd)[0].dy < -0.02


def test_losing_the_hand_cancels_the_ring(sim):
    sim.arm()
    sim.go(MIDDLE_PINCH)
    sim.hold(0.6)
    assert kinds(sim.gone(0.5), "RingMove") == ["ReleaseAll"]


# --- Petelecos ---


@pytest.mark.parametrize("way", [(0.03, 0.0), (0.0, 0.03), (-0.03, 0.0), (0.0, -0.03)])
def test_a_quick_short_stroke_is_a_flick_and_the_way_back_is_free(sim, way):
    sim.engine.can_flick = True
    sim.arm()
    sim.hold(0.4)
    before = sim.cursor
    flicks = of(sim.go(to=way, secs=0.12) + sim.hold(0.15), Flick)
    assert len(flicks) == 1
    flick = flicks[0]
    assert (flick.x, flick.y) == pytest.approx(tuple(before), abs=0.02)
    assert (flick.dx, flick.dy) == pytest.approx(way, abs=0.012)
    landed = sim.cursor
    out = sim.go(to=(0.0, 0.0), secs=0.25) + sim.hold(0.2)
    assert not of(out, Flick)
    assert np.abs(sim.cursor - landed).max() < 0.05


def test_slow_and_long_movements_are_not_flicks(sim):
    sim.engine.can_flick = True
    sim.arm()
    sim.hold(0.3)
    assert not of(sim.go(to=(0.04, 0.0), secs=0.8) + sim.hold(0.2), Flick)
    assert not of(sim.go(to=(-0.2, 0.0), secs=0.5) + sim.hold(0.2), Flick)


def test_without_known_targets_nothing_changes(sim):
    sim.arm()
    sim.hold(0.3)
    assert not of(sim.go(to=(0.03, 0.0), secs=0.12) + sim.hold(0.2), Flick)


def test_user_right_click():
    hits = 0
    for seed in range(10):
        sim = user(seed).arm()
        sim.go(LOOSE_V)
        sim.hold(0.4)
        out = sim.go(LOOSE_MIDDLE, secs=0.2) + sim.hold(0.15) + sim.go(LOOSE_V) + sim.hold(0.2)
        hits += [c.button for c in of(out, ButtonDown)] == ["right"]
    assert hits >= 9


@pytest.mark.parametrize("before", [OPEN, POINT, TWO, FIST])
@pytest.mark.parametrize("secs", [0.15, 1.0])
def test_changing_poses_never_clicks(before, secs):
    for after in (OPEN, POINT, TWO):
        sim = Sim(noise=NOISE).arm()
        sim.go(before)
        sim.hold(0.2)
        out = sim.go(after, secs=secs) + sim.hold(0.2)
        expected = ["GrabEnd"] if before is FIST else []
        assert kinds(out, "ScrollStart", "ScrollEnd") == expected


@pytest.mark.parametrize("pose", [PINCH, MIDDLE_PINCH])
def test_closing_while_sweeping_does_not_click(sim, pose):
    sim.arm()
    out = sim.go(pose, to=(0.08, 0.0), secs=0.2) + sim.hold(0.3)
    assert kinds(out) == []
    # Abrir e pinçar de novo, já parado, funciona
    sim.go(OPEN)
    sim.hold(0.4)
    out = sim.go(pose) + sim.hold(0.1) + sim.go(OPEN) + sim.hold(0.2)
    assert kinds(out)[0] == "ButtonDown"


@pytest.mark.parametrize("secs", [0.4, 0.7, 1.5])
def test_lifting_the_middle_finger_is_not_a_right_click(secs):
    for seed, after in ((0, OPEN), (0, TWO), (1, OPEN), (1, TWO)):
        sim = Sim(seed=seed, noise=NOISE).arm()
        sim.go(POINT)
        sim.hold(0.2)
        assert kinds(sim.go(after, secs=secs) + sim.hold(0.2), "ScrollStart") == []


BARELY = Pose((0.05, 0.42, 0.10, 0.05), (-0.018, 0.012, -0.013), 12)


def test_brief_middle_pinch_is_a_right_click():
    hits = 0
    for seed in range(8):
        sim = Sim(fps=30, seed=seed, noise=NOISE).arm()
        sim.hold(0.3)
        out = sim.go(BARELY, secs=0.15) + sim.hold(0.04) + sim.go(OPEN) + sim.hold(0.2)
        hits += [c.button for c in of(out, ButtonDown)] == ["right"]
    assert hits >= 7


def test_doubtful_middle_pinch_does_not_become_a_left_click():
    wrong = 0
    for seed in range(12):
        sim = user(seed).arm()
        sim.hold(0.3)
        out = sim.go(BARELY, secs=0.15) + sim.hold(0.05) + sim.go(OPEN) + sim.hold(0.2)
        wrong += "left" in [c.button for c in of(out, ButtonDown)]
    assert wrong <= 1  # antes eram três em cada quatro


def test_pinch_value_anticipates_the_click(sim):
    sim.arm()
    sim.go(PINCH, secs=0.3)
    values = [s.pinch for s in sim.states]
    first_down = next(i for i, s in enumerate(sim.states) if s.mode is Mode.PINCHING)
    assert values[0] < 0.1
    assert any(0.1 < v < 1 for v in values[:first_down])


# --- Rolagem ---


@pytest.mark.parametrize(
    "to, axis, sign", [((0, 0.07), 1, 1), ((0, -0.07), 1, -1), ((0.07, 0), 0, -1)]
)
def test_scroll_follows_the_hand(sim, to, axis, sign):
    sim.arm()
    assert kinds(sim.go(TWO) + sim.hold(0.3)) == ["ScrollStart"]
    assert sim.mode is Mode.SCROLLING
    out = sim.go(to=to, secs=0.6) + sim.hold(0.3)
    assert not of(out, MoveTo) and not kinds(out)
    total = np.sum([(c.dx, c.dy) for c in of(out, Scroll)], axis=0)
    assert 7.5 < total[axis] * sign < 9.5  # 7 cm ~ uma tela
    assert total[1 - axis] == 0
    # Parou antes de soltar: sem embalo
    out = sim.go(OPEN) + sim.hold(0.3)
    assert of(out, ScrollEnd) == [ScrollEnd(0.0, 0.0)]


def test_scroll_speed_scales():
    totals = []
    for speed in (1.0, 2.0):
        sim = Sim(config=GestureConfig(scroll_speed=speed)).arm()
        sim.go(TWO)
        sim.hold(0.3)
        out = sim.go(to=(0.0, 0.06), secs=0.5) + sim.hold(0.3)
        totals.append(sum(c.dy for c in of(out, Scroll)))
    assert totals[1] == pytest.approx(2 * totals[0])


def test_user_enters_scroll_with_loose_fingers():
    for seed in range(10):
        sim = user(seed).arm()
        sim.go(LOOSE)
        sim.hold(0.3)
        assert "ScrollStart" in kinds(sim.go(LOOSE_TWO, secs=0.15) + sim.hold(0.25))


@pytest.mark.parametrize("pose", [LOOSE, LOOSE_V, OPEN])
def test_other_poses_never_scroll(pose):
    for seed in range(6):
        sim = user(seed).arm()
        sim.go(pose)
        assert "ScrollStart" not in kinds(sim.go(to=(0.05, 0.05), secs=0.5) + sim.hold(0.5))


@pytest.mark.parametrize("fps", FPS)
def test_repeated_flicks_with_fingers_apart(fps):
    sim = Sim(fps=fps, noise=NOISE).arm()
    sim.go(TWO)
    sim.hold(0.3)
    cursor, out = sim.cursor, []
    for _ in range(3):
        out += sim.go(to=(0.0, -0.05), secs=0.12, linear=True)
        out += sim.go(LOOSE_V, to=(0.0, -0.06), secs=0.12)
        out += sim.go(to=(0.0, 0.0), secs=0.3)
        out += sim.go(TWO, secs=0.12) + sim.hold(0.12)
    assert kinds(out) == ["ScrollEnd", "ScrollStart"] * 3
    assert all(c.vy < -20 for c in of(out, ScrollEnd))
    assert max(c.dy for c in of(out, Scroll)) < 0.2  # nada desfaz a rolagem
    assert sim.cursor == pytest.approx(cursor, abs=0.02)


@pytest.mark.parametrize("fps", FPS)
def test_repeated_flicks_without_lifting(fps):
    sim = Sim(fps=fps, noise=NOISE).arm()
    sim.go(TWO)
    sim.hold(0.3)
    out = []
    for _ in range(3):
        out += sim.go(to=(0.0, -0.08), secs=0.16) + sim.go(to=(0.0, 0.0), secs=0.4)
    assert kinds(out)[:5] == ["ScrollEnd", "ScrollStart"] * 2 + ["ScrollEnd"]
    assert all(c.vy < -20 for c in of(out, ScrollEnd))
    assert sum(c.dy for c in of(out, Scroll) if c.dy > 0) < 1.0


# --- Agarrar e lançar ---


@pytest.mark.parametrize("rest", [OPEN, POINT, TWO])
@pytest.mark.parametrize("secs", [0.12, 0.3, 0.7])
def test_fist_grabs_without_clicking_first(sim, rest, secs):
    sim.arm()
    sim.go(rest)
    sim.hold(0.2)
    out = sim.go(FIST, secs=secs) + sim.hold(0.3)
    assert kinds(out, "ScrollEnd") == ["GrabStart"]
    start = of(out, GrabStart)[0]
    assert (start.x, start.y) == pytest.approx((0.5, 0.5), abs=0.02)


def test_grab_move_and_slow_release_does_not_throw(sim):
    start = grab(sim)
    out = sim.go(to=(0.05, 0.03), secs=0.6) + sim.hold(0.2)
    moves = of(out, GrabMove)
    assert abs(moves[0].x - start.x) < 0.08
    assert moves[-1].x > start.x + 0.1 and moves[-1].y > start.y + 0.1
    out += sim.go(OPEN, secs=0.2) + sim.hold(0.3)
    assert kinds(out) == ["GrabEnd"]
    end = of(out, GrabEnd)[0]
    assert end.throw is None
    assert (end.x, end.y) == pytest.approx((moves[-1].x, moves[-1].y), abs=0.03)


@pytest.mark.parametrize(
    "to, direction",
    [
        ((0.16, 0.0), Direction.RIGHT),
        ((-0.16, 0.02), Direction.LEFT),
        ((0.02, -0.14), Direction.UP),
        ((0.0, 0.14), Direction.DOWN),
    ],
)
def test_throw_direction(sim, to, direction):
    grab(sim)
    # Abre a mão durante o movimento, com a desaceleração já no caminho
    middle = np.array(to) / 2
    out = sim.go(to=middle, secs=0.1, linear=True) + sim.go(OPEN, to=to, secs=0.18, linear=True)
    out += sim.hold(0.3)
    assert kinds(out) == ["GrabEnd"]
    assert of(out, GrabEnd)[0].throw is direction


def test_fast_move_then_pause_is_a_placement(sim):
    grab(sim)
    out = sim.go(to=(0.15, 0.0), secs=0.25) + sim.hold(0.25) + sim.go(OPEN) + sim.hold(0.2)
    assert of(out, GrabEnd)[0].throw is None


# --- Fechar ---


def test_dwelling_in_the_corner_closes_once(sim):
    grab(sim)
    out = sim.go(to=(0.15, -0.12), secs=0.5) + sim.hold(0.6)
    assert kinds(out) == []
    assert sim.states[-1].mode is Mode.CLOSING
    assert 0.3 < sim.states[-1].progress < 0.95
    out = sim.hold(0.8)
    assert kinds(out) == ["CloseGrabbed"]
    # Ainda de punho, ou indo direto para uma pinça, nada mais dispara
    assert kinds(sim.go(to=(0.0, 0.0), secs=0.4) + sim.go(GRIP) + sim.hold(0.3)) == []
    assert kinds(sim.go(FIST) + sim.hold(0.3)) == []
    sim.go(OPEN)
    sim.hold(0.2)
    assert kinds(sim.go(PINCH) + sim.hold(0.1)) == ["ButtonDown"]


def test_leaving_or_opening_in_the_corner_cancels(sim):
    grab(sim)
    sim.go(to=(0.15, -0.12), secs=0.4)
    sim.hold(0.6)
    assert sim.mode is Mode.CLOSING
    assert kinds(sim.go(to=(0.05, 0.0), secs=0.3) + sim.hold(1.2)) == []
    assert sim.mode is Mode.GRABBING
    sim.go(to=(0.15, -0.12), secs=0.4)
    sim.hold(0.6)
    out = sim.go(OPEN) + sim.hold(1.2)
    assert kinds(out) == ["GrabEnd"]
    assert of(out, GrabEnd)[0].throw is None


def test_throw_through_the_corner_does_not_close(sim):
    grab(sim, cursor=(0.8, 0.2))
    out = sim.go(to=(0.10, -0.06), secs=0.12, linear=True)
    out += sim.go(OPEN, to=(0.2, -0.11), secs=0.18, linear=True) + sim.hold(1.2)
    assert kinds(out) == ["GrabEnd"]
    assert of(out, GrabEnd)[0].throw is not None
    assert Mode.CLOSING not in {s.mode for s in sim.states}


# --- Robustez ---


@pytest.mark.parametrize("glitch", [PINCH, FIST, MIDDLE_PINCH, TWO])
def test_single_frame_pose_glitches_trigger_nothing(sim, glitch):
    sim.arm()
    for _ in range(5):
        sim.feed(sim.hand(glitch))
        sim.hold(0.15)
    assert not kinds([c for _, c in sim.log])


@pytest.mark.parametrize("held", [PINCH, FIST])
def test_single_frame_open_glitch_does_not_release(sim, held):
    sim.arm()
    sim.go(held)
    sim.hold(0.2)
    sim.log.clear()
    for _ in range(4):
        sim.feed(sim.hand(OPEN))
        sim.hold(0.2)
    assert not kinds([c for _, c in sim.log])


def test_position_glitch_does_not_start_a_drag(sim):
    sim.arm()
    sim.go(PINCH)
    sim.hold(0.2)
    sim.log.clear()
    sim.feed(sim.hand(at=(0.12, 0.0)))
    sim.hold(0.2)
    moves = of([c for _, c in sim.log], MoveTo)
    assert max((abs(c.x - 0.5) for c in moves), default=0) < 0.03


def test_second_hand_never_takes_over(sim):
    sim.arm((-0.05, 0.0))
    other = render(joints(OPEN), sim.anchor((0.32, 0.0)), sim.view)
    for _ in range(10):
        sim.feed(other, sim.hand())
    assert abs(sim.states[-1].cursor[0] - 0.5) < 0.02
    out = [c for _ in range(math.ceil(0.4 * sim.fps)) for c in sim.feed(other)]
    assert kinds(out) == ["ReleaseAll"]


def test_flickering_side_label_keeps_control(sim):
    sim.arm()
    for i in range(20):
        hand = sim.hand()
        if i % 3 == 0:
            object.__setattr__(hand, "side", "left")
        sim.feed(hand)
    assert not kinds([c for _, c in sim.log])
    assert sim.mode is Mode.POINTING


def test_bad_input_is_ignored(sim):
    sim.arm()
    hand = sim.hand()
    before = sim.engine._state()
    for frame in (
        HandFrame(0, sim.t, 1.7, (hand,)),
        HandFrame(0, sim.t - 1, 1.7, (hand,)),
        HandFrame(0, math.nan, 1.7, (hand,)),
    ):
        out = sim.engine.process(frame)
        assert out.commands == () and out.state == before
    hand.points[3] = math.nan
    assert sim.feed(hand) == []


class Checker:
    """Autômato independente que confere os invariantes do fluxo de comandos."""

    def __init__(self):
        self.held = None

    def feed(self, commands):
        for c in commands:
            for v in (getattr(c, "x", 0.0), getattr(c, "y", 0.0)):
                assert math.isfinite(v) and 0.0 <= v <= 1.0
            if isinstance(c, ButtonDown):
                assert self.held is None
                self.held = c.button
            elif isinstance(c, ButtonUp):
                assert self.held == c.button
                self.held = None
            elif isinstance(c, GrabStart):
                assert self.held is None
                self.held = "grab"
            elif isinstance(c, GrabMove):
                assert self.held == "grab"
            elif isinstance(c, (GrabEnd, CloseGrabbed)):
                assert self.held == "grab"
                self.held = None
            elif isinstance(c, ReleaseAll):
                self.held = None
            elif isinstance(c, ScrollStart):
                assert self.held is None
                self.held = "scroll"
            elif isinstance(c, ScrollEnd):
                assert self.held == "scroll" and math.isfinite(c.vx) and math.isfinite(c.vy)
                self.held = None
            elif isinstance(c, Scroll):
                assert self.held == "scroll" and math.isfinite(c.dx) and math.isfinite(c.dy)
            elif isinstance(c, MoveTo):
                assert self.held not in ("grab", "scroll")


HELD_IN = {Mode.PINCHING: "left", Mode.GRABBING: "grab", Mode.CLOSING: "grab"}


@pytest.mark.parametrize("seed", range(8))
def test_random_sessions_keep_the_invariants(seed):
    rng = np.random.default_rng(seed)
    side = str(rng.choice(["left", "right"]))
    sim = Sim(fps=30, seed=seed, side=side, noise=float(rng.uniform(0, 0.006)))
    poses = [OPEN, OPEN, POINT, PINCH, GRIP, POINT_PINCH, MIDDLE_PINCH, FIST, FIST, TWO]
    checker, seen = Checker(), set()
    for _ in range(40):
        sim.fps = float(rng.uniform(18, 62))
        sim.turn(
            roll=float(rng.uniform(-40, 40)),
            pitch=float(rng.uniform(-35, 25)),
            scale=float(np.clip(sim.view.scale * rng.uniform(0.95, 1.05), 0.4, 2.5)),
        )
        action, start = rng.random(), len(sim.log)
        if action < 0.05:
            sim.gone(float(rng.uniform(0.05, 0.6)))
        elif action < 0.08:
            sim.tick(float(rng.uniform(0.01, 0.5)))
        elif action < 0.10:
            checker.feed(sim.engine.reset().commands)
            start = len(sim.log)
        elif action < 0.12:
            sim.turn(aspect=float(rng.choice([9 / 16, 16 / 9])))
        elif action < 0.15:
            sim.feed(sim.hand(at=rng.uniform(-1, 1, 2)))
        elif sim.mode is Mode.IDLE:
            sim.go(OPEN, to=(0.0, 0.0))
            sim.hold(0.8)
        else:
            to = rng.uniform(-0.15, 0.15, 2) if rng.random() < 0.6 else (0.16, -0.14)
            pose = poses[rng.integers(len(poses))]
            if rng.random() < 0.5:
                to = sim.at  # pinça só vale com a mão parada
            sim.go(pose, to, float(rng.uniform(0.08, 0.6)), linear=bool(rng.random() < 0.5))
            if rng.random() < 0.5:
                sim.hold(float(rng.uniform(0.1, 1.4)))
        checker.feed(c for _, c in sim.log[start:])
        if sim.mode is not Mode.SCROLLING:  # com os dedos "no ar" a página já está solta
            assert checker.held == HELD_IN.get(sim.mode)
        seen.update(s.mode for s in sim.states)
    checker.feed(sim.engine.reset().commands)
    assert checker.held is None
    assert {Mode.POINTING, Mode.GRABBING, Mode.PINCHING} <= seen


@pytest.mark.parametrize("fps", [24, 30, 60])
def test_one_calm_sweep_crosses_the_screen_and_small_moves_stay_small(fps):
    from airken.gestures.pointer import gain

    s = Sim(fps=fps).arm((-0.10, 0.0))
    s.engine.jump(0.02, 0.5)
    s.go(to=(0.08, 0.0), secs=0.9, linear=True)  # 18 cm a 0,2 m/s
    assert s.cursor[0] > 0.95
    assert gain(0.1, 0.01) == gain(0.1)  # antes de 1,5 cm seguidos nada muda
    assert gain(0.1, 0.10) > 2 * gain(0.1)


# --- foco que salta e mão = tela ---


def walker(**config):
    s = Sim(config=GestureConfig(**{"move": "focus", **config})).arm((0.0, 0.0))
    s.go(LOOSE, secs=0.2)
    s.engine.can_flick = s.engine.can_step = True
    s.hold(0.3)
    s.log.clear()
    return s


def hops(s):
    return [c for _, c in s.log if isinstance(c, Flick)]


def test_a_small_move_hops_once_and_coming_back_does_nothing():
    s = walker()
    before = tuple(s.cursor)
    s.go(to=(0.03, 0.0), secs=0.2)
    s.go(to=(0.0, 0.0), secs=0.25)
    s.hold(0.6)
    assert len(hops(s)) == 1 and hops(s)[0].dx > 0 and abs(hops(s)[0].dy) < 0.01
    assert s.cursor == pytest.approx(before) and s.states[-1].step


def test_staying_out_keeps_walking_faster_when_farther():
    def count(far):
        s = walker()
        s.go(to=(0.0, far), secs=0.3)
        s.hold(2.0)
        return len(hops(s))

    assert 4 <= count(0.028) < count(0.055) <= 18


def test_a_long_stroke_is_thrown_where_it_points():
    s = walker()
    s.engine.jump(0.1, 0.5)
    s.go(to=(0.12, 0.0), secs=0.28)
    s.hold(0.2)
    last = hops(s)[-1]
    assert 0.55 < last.end_x < 0.85 and last.end_y == pytest.approx(0.5, abs=0.06)
    count = len(hops(s))
    s.go(to=(0.0, 0.0), secs=0.4)  # a mão recolhe sem trazer o foco de volta
    s.hold(0.4)
    assert len(hops(s)) == count


def test_tremor_and_a_pinch_do_not_hop():
    s = walker()
    for i in range(8):
        s.go(to=(0.008 * (-1) ** i, 0.006), secs=0.15)
    s.go(PINCH, secs=0.15)
    s.go(LOOSE, secs=0.2)
    assert hops(s) == []
    assert [type(c) for _, c in s.log if not isinstance(c, MoveTo)] == [ButtonDown, ButtonUp]


@pytest.mark.parametrize("secs", [0.4, 1.0, 2.0])
def test_twenty_centimetres_of_hand_are_the_whole_screen(secs):
    s = Sim(config=GestureConfig(move="hand")).arm((-0.10, 0.0))
    s.go(LOOSE, secs=0.2)
    s.engine.jump(0.02, 0.5)
    s.hold(0.2)
    s.go(to=(0.11, 0.0), secs=secs)
    s.hold(0.1)
    assert s.cursor[0] > 0.93
    s.go(to=(-0.10, 0.0), secs=secs)
    s.hold(0.1)
    assert s.cursor[0] < 0.1  # ir e voltar chega ao mesmo lugar
