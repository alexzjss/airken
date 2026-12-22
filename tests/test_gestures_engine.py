import math

import numpy as np
import pytest

from airken.config import GestureConfig
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Direction,
    GrabEnd,
    GrabMove,
    GrabStart,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    Scroll,
)
from gesture_hands import (
    FIST,
    GRIP,
    MIDDLE_PINCH,
    OPEN,
    PINCH,
    POINT,
    POINT_PINCH,
    TWO,
    Sim,
    joints,
    kinds,
    render,
)

FPS = [20, 30, 60]
NOISE = 0.0012  # ~1 px em 720p


@pytest.fixture(params=FPS)
def sim(request) -> Sim:
    return Sim(fps=request.param, noise=NOISE)


def of(commands, kind):
    return [c for c in commands if isinstance(c, kind)]


def grab(sim, at=(0.5, 0.5)):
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
        sim.go(to=(1.2 if i % 2 else -0.2, 0.5), secs=0.25)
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


def test_lowering_the_hand_deactivates(sim):
    sim.arm()
    out = sim.go(to=(0.5, 1.56), secs=0.6) + sim.hold(0.3)
    assert kinds(out) == ["ReleaseAll"]
    assert sim.mode is Mode.IDLE
    assert sim.hold(1.0) == []  # palma aberta lá embaixo também não reativa


def test_reset_releases_only_when_active():
    sim = Sim()
    assert sim.engine.reset().commands == ()
    sim.arm()
    out = sim.engine.reset()
    assert out.commands == (ReleaseAll(),) and out.state.mode is Mode.IDLE
    assert sim.engine.reset().commands == ()


# --- Cursor ---


def test_cursor_maps_the_zone_to_the_screen(sim):
    sim.arm()
    for to in ((0.0, 0.0), (1.0, 0.25), (0.3, 1.0), (1.3, -0.3)):
        sim.go(to=to, secs=0.4)
        last = of(sim.hold(0.5), MoveTo)[-1]
        assert (last.x, last.y) == pytest.approx(np.clip(to, 0, 1), abs=0.012)


def test_still_hand_gives_a_still_cursor(sim):
    sim.arm()
    sim.go(POINT)
    sim.hold(0.3)
    moves = np.array([(c.x, c.y) for c in of(sim.hold(1.5), MoveTo)])
    assert moves.std(axis=0).max() < 0.003


def test_zone_change_moves_smoothly():
    sim = Sim().arm((0.2, 0.2))
    before = of(sim.hold(0.1), MoveTo)[-1]
    image = sim.anchor(sim.at)
    config = GestureConfig(zone_x0=0.2, zone_y0=0.2, zone_x1=0.6, zone_y1=0.6)
    sim.engine.config = config
    moves = [before]
    for _ in range(40):
        moves += of(sim.feed(render(joints(OPEN), image, sim.view)), MoveTo)
    steps = np.abs(np.diff([(c.x, c.y) for c in moves], axis=0)).max()
    assert steps < 0.15
    expected = ((image[0] - 0.2) / 0.4, (image[1] - 0.2) / 0.4)
    assert (moves[-1].x, moves[-1].y) == pytest.approx(expected, abs=0.01)


# --- Clique ---


@pytest.mark.parametrize("pinch", [PINCH, GRIP, POINT_PINCH])
@pytest.mark.parametrize("rest", [OPEN, POINT])
def test_click_lands_where_the_user_aimed(sim, rest, pinch):
    sim.arm((0.4, 0.6))
    sim.go(rest)
    sim.hold(0.2)
    # A mão escorrega um pouco enquanto pinça
    out = sim.go(pinch, to=(0.41, 0.61), secs=0.15) + sim.hold(0.12) + sim.go(rest, secs=0.15)
    out += sim.hold(0.2)
    assert kinds(out) == ["ButtonDown", "ButtonUp"]
    down, up = of(out, ButtonDown)[0], of(out, ButtonUp)[0]
    assert down.button == "left"
    assert (down.x, down.y) == pytest.approx((0.4, 0.6), abs=0.015)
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
    from gesture_hands import Pose

    ajar = Pose(GRIP.curls, (-0.026, 0.020, -0.012), 8)  # ~3 cm entre as pontas
    sim = Sim(fps=30, noise=NOISE).arm()
    out = sim.go(GRIP) + sim.hold(0.1) + sim.go(ajar, secs=0.1) + sim.hold(0.07)
    out += sim.go(GRIP, secs=0.1) + sim.hold(0.1) + sim.go(OPEN)
    out += sim.hold(0.1)
    assert kinds(out) == ["ButtonDown", "ButtonUp"] * 2


def test_drag_starts_after_a_threshold_without_a_jump(sim):
    sim.arm((0.3, 0.3))
    out = sim.go(PINCH) + sim.hold(0.15)
    down = of(out, ButtonDown)[0]
    assert not of(sim.go(to=(0.308, 0.3), secs=0.2), MoveTo)  # tremor: ainda é clique
    out = sim.go(to=(0.7, 0.5), secs=0.8) + sim.hold(0.3)
    path = [(down.x, down.y)] + [(c.x, c.y) for c in of(out, MoveTo)]
    first = np.linalg.norm(np.subtract(path[1], path[0]))
    assert first < 0.05
    assert path[-1] == pytest.approx((0.7, 0.5), abs=0.05)
    out = sim.go(OPEN) + sim.hold(0.3)
    assert kinds(out) == ["ButtonUp"]
    up = of(out, ButtonUp)[0]
    assert (up.x, up.y) == pytest.approx(path[-1], abs=0.01)


def test_middle_pinch_is_a_single_right_click(sim):
    sim.arm()
    out = sim.go(MIDDLE_PINCH) + sim.hold(0.6) + sim.go(OPEN) + sim.hold(0.2)
    assert kinds(out) == ["ButtonDown", "ButtonUp"]
    assert {c.button for c in of(out, (ButtonDown, ButtonUp))} == {"right"}


@pytest.mark.parametrize("before", [OPEN, POINT, TWO, FIST])
@pytest.mark.parametrize("secs", [0.15, 1.0])
def test_changing_poses_never_clicks(before, secs):
    for after in (OPEN, POINT, TWO):
        sim = Sim(noise=NOISE).arm()
        sim.go(before)
        sim.hold(0.2)
        out = sim.go(after, secs=secs) + sim.hold(0.2)
        assert kinds(out) == (["GrabEnd"] if before is FIST else [])


def test_pinch_value_anticipates_the_click(sim):
    sim.arm()
    sim.go(PINCH, secs=0.3)
    values = [s.pinch for s in sim.states]
    first_down = next(i for i, s in enumerate(sim.states) if s.mode is Mode.PINCHING)
    assert values[0] < 0.1
    assert any(0.1 < v < 1 for v in values[:first_down])


# --- Rolagem ---


@pytest.mark.parametrize(
    "to, axis, sign", [((0.5, 0.8), 1, 1), ((0.5, 0.2), 1, -1), ((0.8, 0.5), 0, -1)]
)
def test_scroll_follows_the_hand(sim, to, axis, sign):
    sim.arm()
    sim.go(TWO)
    sim.hold(0.2)
    assert sim.mode is Mode.SCROLLING
    out = sim.go(to=to, secs=0.5) + sim.hold(0.3)
    assert not of(out, MoveTo) and not kinds(out)
    total = np.sum([(c.dx, c.dy) for c in of(out, Scroll)], axis=0)
    expected = 0.3 * (17 if axis == 0 else 10)
    assert total[axis] * sign == pytest.approx(expected, rel=0.15)
    assert total[1 - axis] == 0


def test_scroll_speed_scales():
    totals = []
    for speed in (1.0, 2.0):
        sim = Sim(config=GestureConfig(scroll_speed=speed)).arm()
        sim.go(TWO)
        sim.hold(0.2)
        out = sim.go(to=(0.5, 0.8), secs=0.5) + sim.hold(0.3)
        totals.append(sum(c.dy for c in of(out, Scroll)))
    assert totals[1] == pytest.approx(2 * totals[0])


def test_leaving_scroll_glides_back_to_the_hand(sim):
    sim.arm()
    sim.go(TWO)
    sim.hold(0.2)
    sim.go(to=(0.5, 0.9), secs=0.4)
    out = sim.go(OPEN) + sim.hold(0.8)
    assert kinds(out) == []
    path = [c.y for c in of(out, MoveTo)]
    assert np.abs(np.diff(path)).max() < 0.25
    assert path[-1] == pytest.approx(0.9, abs=0.012)


# --- Agarrar e lançar ---


@pytest.mark.parametrize("rest", [OPEN, POINT, TWO])
@pytest.mark.parametrize("secs", [0.12, 0.3, 0.7])
def test_fist_grabs_without_clicking_first(sim, rest, secs):
    sim.arm()
    sim.go(rest)
    sim.hold(0.2)
    out = sim.go(FIST, secs=secs) + sim.hold(0.3)
    assert kinds(out) == ["GrabStart"]
    start = of(out, GrabStart)[0]
    assert (start.x, start.y) == pytest.approx((0.5, 0.5), abs=0.015)


def test_grab_move_and_slow_release_does_not_throw(sim):
    start = grab(sim, (0.3, 0.3))
    out = sim.go(to=(0.6, 0.5), secs=0.6)
    moves = of(out, GrabMove)
    assert abs(moves[0].x - start.x) < 0.06
    out += sim.go(OPEN, secs=0.2) + sim.hold(0.3)
    assert kinds(out) == ["GrabEnd"]
    end = of(out, GrabEnd)[0]
    assert end.throw is None
    assert (end.x, end.y) == pytest.approx((0.6, 0.5), abs=0.03)


@pytest.mark.parametrize(
    "to, direction",
    [
        ((0.9, 0.5), Direction.RIGHT),
        ((0.1, 0.55), Direction.LEFT),
        ((0.55, -0.1), Direction.UP),
        ((0.5, 1.1), Direction.DOWN),
    ],
)
def test_throw_direction(sim, to, direction):
    grab(sim)
    # Abre a mão durante o movimento, com a desaceleração já no caminho
    middle = (np.array([0.5, 0.5]) + to) / 2
    out = sim.go(to=middle, secs=0.1, linear=True) + sim.go(OPEN, to=to, secs=0.18, linear=True)
    out += sim.hold(0.3)
    assert kinds(out) == ["GrabEnd"]
    assert of(out, GrabEnd)[0].throw is direction


def test_fast_move_then_pause_is_a_placement(sim):
    grab(sim)
    out = sim.go(to=(0.9, 0.5), secs=0.25) + sim.hold(0.2) + sim.go(OPEN) + sim.hold(0.2)
    assert of(out, GrabEnd)[0].throw is None


# --- Fechar ---


def test_dwelling_in_the_corner_closes_once(sim):
    grab(sim)
    out = sim.go(to=(0.99, 0.02), secs=0.5) + sim.hold(0.6)
    assert kinds(out) == []
    assert sim.states[-1].mode is Mode.CLOSING
    assert 0.3 < sim.states[-1].progress < 0.95
    out = sim.hold(0.8)
    assert kinds(out) == ["CloseGrabbed"]
    # Ainda de punho, ou indo direto para uma pinça, nada mais dispara
    assert kinds(sim.go(to=(0.5, 0.5), secs=0.4) + sim.go(GRIP) + sim.hold(0.3)) == []
    assert kinds(sim.go(FIST) + sim.hold(0.3)) == []
    sim.go(OPEN)
    sim.hold(0.2)
    assert kinds(sim.go(PINCH) + sim.hold(0.1)) == ["ButtonDown"]


def test_leaving_or_opening_in_the_corner_cancels(sim):
    grab(sim)
    sim.go(to=(0.99, 0.02), secs=0.4)
    sim.hold(0.6)
    assert sim.mode is Mode.CLOSING
    assert kinds(sim.go(to=(0.7, 0.3), secs=0.3) + sim.hold(1.2)) == []
    assert sim.mode is Mode.GRABBING
    sim.go(to=(0.99, 0.02), secs=0.4)
    sim.hold(0.6)
    out = sim.go(OPEN) + sim.hold(1.2)
    assert kinds(out) == ["GrabEnd"]
    assert of(out, GrabEnd)[0].throw is None


def test_throw_through_the_corner_does_not_close(sim):
    grab(sim, (0.6, 0.4))
    out = sim.go(to=(0.95, 0.02), secs=0.12, linear=True)
    out += sim.go(OPEN, to=(1.3, -0.2), secs=0.18, linear=True) + sim.hold(1.2)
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
    sim.feed(sim.hand(at=(0.75, 0.5)))
    sim.hold(0.2)
    moves = of([c for _, c in sim.log], MoveTo)
    assert max((abs(c.x - 0.5) for c in moves), default=0) < 0.03


def test_second_hand_never_takes_over(sim):
    sim.arm((0.3, 0.5))
    other = render(joints(OPEN), sim.anchor((1.2, 0.5)), sim.view)
    for _ in range(10):
        sim.feed(other, sim.hand())
    assert abs(sim.states[-1].cursor[0] - 0.3) < 0.02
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
            elif isinstance(c, Scroll):
                assert self.held is None and math.isfinite(c.dx) and math.isfinite(c.dy)
            elif isinstance(c, MoveTo):
                assert self.held != "grab"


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
        elif action < 0.13:
            sim.feed(sim.hand(at=rng.uniform(-3, 4, 2)))
        elif sim.mode is Mode.IDLE:
            sim.go(OPEN, to=(0.5, 0.5))
            sim.hold(0.8)
        else:
            to = rng.uniform(-0.3, 1.4, 2) if rng.random() < 0.6 else (0.98, 0.03)
            pose = poses[rng.integers(len(poses))]
            sim.go(pose, to, float(rng.uniform(0.08, 0.6)), linear=bool(rng.random() < 0.5))
            if rng.random() < 0.5:
                sim.hold(float(rng.uniform(0.1, 1.4)))
        checker.feed(c for _, c in sim.log[start:])
        assert checker.held == HELD_IN.get(sim.mode)
        seen.update(s.mode for s in sim.states)
    checker.feed(sim.engine.reset().commands)
    assert checker.held is None
    assert {Mode.POINTING, Mode.GRABBING, Mode.PINCHING} <= seen
