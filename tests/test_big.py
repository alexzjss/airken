"""Gestos grandes com mãos, rosto e corpo sintéticos, em retrato e em paisagem."""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np
import pytest

from airken.big import BigGestures, BigOutput
from airken.config import BigConfig
from airken.types import (
    Action,
    BodyFrame,
    Face,
    Hand,
    HandFrame,
    Mode,
    ReleaseAll,
    Resize,
    ResizeEnd,
    ResizeStart,
    Shortcut,
    Zoom,
)

PORTRAIT, LANDSCAPE = 9 / 16, 16 / 9
P = Mode.POINTING

BASES = np.array([[-26, -88, 0], [-4, -92, 0], [17, -86, 0], [36, -75, 0]]) / 1000
BONES = np.array([[40, 25, 21], [44, 28, 22], [40, 27, 22], [32, 20, 19]]) / 1000
CURLS = {
    "open": (0, 0, 0, 0),
    "relaxed": (0.3, 0.35, 0.4, 0.4),
    "point": (0, 0.85, 0.95, 0.95),
    "fist": (1, 1, 1, 1),
    "pinch": (0.42, 0.15, 0.08, 0.05),
}


def shape(pose: str) -> np.ndarray:
    """21 pontos em metros: mão direita, palma para a câmera, imagem espelhada."""
    hand = np.zeros((21, 3))
    for i, curl in enumerate(CURLS[pose]):
        joint, angle = BASES[i], 0.0
        side = math.radians((-7, 0, 6, 14)[i]) * (1 - curl)
        hand[5 + 4 * i] = joint
        for j, limit in enumerate((80, 100, 65)):
            angle += math.radians(limit) * curl
            c = math.cos(angle)
            step = np.array([math.sin(side) * c, -math.cos(side) * c, -math.sin(angle)])
            joint = joint + BONES[i][j] * step
            hand[6 + 4 * i + j] = joint
    tip = {
        "open": [-0.09, -0.08, -0.015],
        "relaxed": [-0.07, -0.09, -0.02],
        "pinch": hand[8] + [-0.004, 0.004, -0.012],
    }.get(pose, hand[10] + [0, 0, -0.014])
    base = np.array([-0.025, -0.022, -0.012])
    hand[1:5] = base + np.linspace(0, 1, 4)[:, None] * (np.asarray(tip) - base)
    return hand


SHAPES = {pose: shape(pose) for pose in CURLS}


class User:
    """Pessoa a ~60 cm do celular. Mãos em metros a partir do centro da imagem."""

    def __init__(self, aspect: float = LANDSCAPE, fps: float = 30, **flags: bool):
        self.big = BigGestures(BigConfig(**{"two_hands": True, "body": True, **flags}))
        self.aspect, self.fps, self.scale = aspect, fps, 1.4
        self.t, self.n = 50.0, 0
        self.rng = np.random.default_rng(3)
        self.noise = 0.0015
        self.flicker = 0.0
        self.mode = P
        self.yaw = self.pitch = 0.0
        self.size = 1.0
        self.face = True
        self.arms = "down"
        self.body: BodyFrame | None = None
        self.cursor: tuple[float, float] | None = None
        self.at = np.zeros(2)
        self.log: list[object] = []
        self.outs: list[BigOutput] = []

    def _hand(self, side: str, pose: str, xy) -> Hand:
        world = SHAPES[pose].copy()
        if side == "left":
            world[:, 0] *= -1
        pivot = 0.75 * world[[5, 9, 13, 17]].mean(axis=0) + 0.25 * world[0]
        image = (world - pivot)[:, :2] * self.scale + np.asarray(xy) * self.scale
        image += self.rng.normal(0, self.noise, image.shape)
        world += self.rng.normal(0, 0.0015, world.shape)
        if self.rng.random() < self.flicker:
            side = "left" if side == "right" else "right"
        points = image / (self.aspect, 1) + 0.5
        return Hand(side, 0.9, points.astype(np.float32), world.astype(np.float32))

    def _pose(self) -> np.ndarray:
        w = 0.4 * self.size
        k = np.zeros((33, 3))
        k[:, 2] = 0.9
        k[0, :2] = (0, -0.6)
        k[[11, 12], :2] = (-0.5, 0), (0.5, 0)
        k[[13, 14], :2] = (-0.65, 0.7), (0.65, 0.7)
        k[[15, 16], :2] = (-0.4, 1.2), (0.4, 1.2)
        if self.arms == "crossed":
            k[[15, 16], :2] = (0.4, 0.55), (-0.4, 0.6)
        if self.arms in ("raised", "both"):
            k[[14, 16], :2] = (0.7, -0.5), (0.65, -1.4)
        if self.arms == "both":
            k[[13, 15], :2] = (-0.7, -0.5), (-0.65, -1.4)
        if self.arms == "chin":
            k[[13, 15], :2] = (-0.5, 0.6), (0.0, -0.2)
        k[:, :2] = k[:, :2] * w / (self.aspect, 1) + 0.5
        k[:, :2] += self.rng.normal(0, 0.002, (33, 2))
        return k.astype(np.float32)

    def step(self, *hands: tuple[str, str, tuple[float, float]]) -> BigOutput:
        self.t += 1 / self.fps
        self.n += 1
        if self.n % max(round(self.fps / 9), 1) == 0:
            jitter = self.rng.normal(0, 1.0, 2)
            size = 0.25 * self.size * (1 + self.rng.normal(0, 0.01))
            face = Face(self.yaw + jitter[0], self.pitch + jitter[1], 0, 0.5, 0.4, size)
            self.body = BodyFrame(self.t - 0.05, self.aspect, face if self.face else None)
            if self.arms != "none":
                self.body = BodyFrame(self.body.t, self.aspect, self.body.face, self._pose())
        frame = HandFrame(self.n, self.t, self.aspect, tuple(self._hand(*h) for h in hands))
        out = self.big.update(frame, self.body, self.mode, self.cursor)
        self.outs.append(out)
        self.log += out.commands
        return out

    def run(self, seconds: float, hands: Callable[[float], list] | None = None) -> None:
        frames = max(round(seconds * self.fps), 1)
        for i in range(frames):
            self.step(*(hands((i + 1) / frames) if hands else []))

    def hold(self, pose: str, seconds: float) -> None:
        self.run(seconds, lambda _: [("right", pose, self.at)])

    def move(self, pose: str, dx: float, dy: float, seconds: float) -> None:
        """Perfil de velocidade em sino, como o de um braço de verdade."""
        start = self.at.copy()

        def hands(u: float) -> list:
            self.at = start + np.array([dx, dy]) * (10 * u**3 - 15 * u**4 + 6 * u**5)
            return [("right", pose, self.at)]

        self.run(seconds, hands)

    def both(self, pose: str, seconds: float, a, b, a2=None, b2=None) -> None:
        a, b = np.array(a), np.array(b)
        a2, b2 = (a if a2 is None else np.array(a2)), (b if b2 is None else np.array(b2))
        self.run(
            seconds,
            lambda u: [
                ("left", pose, a + (a2 - a) * u),
                ("right", pose, b + (b2 - b) * u),
            ],
        )

    @property
    def actions(self) -> list[Action]:
        return [c.action for c in self.log if isinstance(c, Shortcut)]


@pytest.fixture(params=[(PORTRAIT, 24), (LANDSCAPE, 30), (PORTRAIT, 60)], ids=str)
def user(request) -> User:
    return User(*request.param)


# --- palma ---


@pytest.mark.parametrize(
    ("dx", "dy", "action"),
    [
        (0.2, 0.02, Action.NEXT_WINDOW),
        (-0.2, 0.02, Action.PREV_WINDOW),
        (0.02, -0.22, Action.TASK_VIEW),
        (-0.02, 0.22, Action.SHOW_DESKTOP),
    ],
)
@pytest.mark.parametrize("mode", [P, Mode.IDLE])
def test_swipe_fires_once_and_return_is_ignored(user, dx, dy, action, mode):
    user.mode = mode
    user.flicker = 0.15
    user.at = np.array([-dx / 2, -dy / 2])
    user.hold("open", 0.4)
    user.move("open", dx, dy, 0.28)
    assert any(o.capture for o in user.outs)
    user.hold("open", 0.3)
    assert user.actions == [action]
    user.move("open", -dx, -dy, 0.28)
    user.hold("open", 0.4)
    assert user.actions == [action]
    user.move("open", dx, dy, 0.28)
    user.hold("open", 0.3)
    assert user.actions == [action] * 2
    labels = [o.label for o in user.outs]
    flashes = sum(bool(b) and b != a for a, b in zip(labels, labels[1:], strict=False))
    assert flashes == 2


def test_swipe_leaving_the_narrow_portrait_frame():
    user = User(PORTRAIT)
    user.hold("open", 0.4)
    user.run(0.13, lambda u: [("right", "open", (0.18 * u, 0.0))])
    user.run(0.4)
    assert user.actions == [Action.NEXT_WINDOW]


def test_raising_and_lowering_the_hand(user):
    for mode in (Mode.IDLE, P):
        user.mode = mode
        user.at = np.array([0.0, 0.45])
        user.move("open", 0, -0.4, 0.3)
        user.hold("open", 0.7)
        user.move("open", 0.03, 0.42, 0.35)
        user.run(0.5)
    assert user.log == []


@pytest.mark.parametrize("pose", ["point", "relaxed", "fist"])
def test_fast_movement_with_other_poses(user, pose):
    for dx, dy in ((0.2, 0), (-0.2, 0), (0, -0.2), (0, 0.2)):
        user.hold(pose, 0.3)
        user.move(pose, dx, dy, 0.25)
    user.hold(pose, 1.5)
    assert user.log == []


def test_throwing_a_window_with_the_hand_opening(user):
    user.mode = Mode.GRABBING
    user.hold("fist", 0.5)
    user.move("fist", 0.1, 0, 0.15)
    user.mode = P
    user.move("open", 0.15, 0, 0.2)
    user.hold("open", 0.5)
    assert user.log == []


def test_waving_hello_does_nothing(user):
    user.mode = Mode.IDLE
    user.hold("open", 0.4)
    for sign in (1, -1, 1, -1, 1):
        user.move("open", 0.2 * sign, 0, 0.25)
    user.run(0.3)
    assert user.log == []


def test_holding_a_fresh_palm_plays_once_until_released(user):
    user.hold("open", 2.0)  # ainda a palma que armou o controle
    assert user.log == []
    user.hold("point", 1.2)
    user.hold("open", 3.0)
    assert user.actions == [Action.PLAY_PAUSE]
    user.hold("point", 0.6)
    user.hold("open", 1.3)
    assert user.actions == [Action.PLAY_PAUSE] * 2


def test_pointing_with_open_hand_does_not_play(user):
    user.hold("point", 1.2)
    user.move("open", 0.1, 0.05, 1.0)
    user.hold("open", 1.5)
    assert user.log == []


# --- duas mãos ---


def start_two(user: User, pose: str) -> None:
    user.arms = "none"
    user.both("open", 0.4, (-0.1, 0), (0.1, 0))
    user.both(pose, 0.4, (-0.1, 0), (0.1, 0))


def test_two_fists_resize_and_end(user):
    user.cursor = (0.3, 0.4)
    start_two(user, "fist")
    assert user.log == [ResizeStart(0.3, 0.4)]
    user.both("fist", 0.6, (-0.1, 0), (0.1, 0), (-0.17, 0), (0.17, 0))
    assert user.outs[-1].capture and user.outs[-1].label == "Redimensionando"
    user.both("fist", 0.3, (-0.17, 0), (0.17, 0))
    sizes = [c for c in user.log if isinstance(c, Resize)]
    assert sizes[-1].scale_x == pytest.approx(1 + 0.115 / 0.35, abs=0.06)
    assert sizes[-1].scale_y == pytest.approx(1, abs=0.03)
    assert abs(sizes[-1].dx) < 0.03
    user.both("open", 0.4, (-0.17, 0), (0.17, 0))
    assert user.log[-1] == ResizeEnd()
    assert not user.outs[-1].capture


def test_resize_survives_a_blink_and_ends_when_hands_are_lost(user):
    start_two(user, "fist")
    user.run(0.1, lambda _: [("left", "fist", (-0.1, 0))])
    user.both("fist", 0.2, (-0.1, 0), (0.1, 0))
    assert ResizeEnd() not in user.log
    user.run(0.4)
    assert user.log.count(ResizeEnd()) == 1


def test_two_pinches_zoom_both_ways(user):
    start_two(user, "pinch")
    assert user.log == []
    user.both("pinch", 0.8, (-0.1, 0), (0.1, 0), (-0.18, 0), (0.18, 0))
    user.both("pinch", 0.3, (-0.18, 0), (0.18, 0))
    total = sum(c.amount for c in user.log if isinstance(c, Zoom))
    assert total == pytest.approx(5 * (math.log2(1.8) - 0.06), abs=0.4)
    user.both("pinch", 0.8, (-0.18, 0), (0.18, 0), (-0.1, 0), (0.1, 0))
    user.both("pinch", 0.3, (-0.1, 0), (0.1, 0))
    assert sum(c.amount for c in user.log) == pytest.approx(0, abs=0.4)


def test_resize_releases_what_the_first_hand_was_holding(user):
    user.arms = "none"
    user.both("open", 0.4, (-0.1, 0), (0.1, 0))
    user.mode = Mode.GRABBING
    user.run(0.3, lambda _: [("left", "open", (-0.1, 0)), ("right", "fist", (0.1, 0))])
    user.both("fist", 0.3, (-0.1, 0), (0.1, 0))
    assert user.log[:2] == [ReleaseAll(), ResizeStart(0.5, 0.5)]


def test_two_hands_false_starts(user):
    user.arms = "none"
    # punho apoiado na mesa enquanto a outra mão agarra
    user.run(1.0, lambda _: [("left", "fist", (-0.1, 0)), ("right", "open", (0.1, 0))])
    user.mode = Mode.GRABBING
    user.both("fist", 1.0, (-0.1, 0), (0.1, 0))
    # a mesma mão detectada duas vezes
    user.mode = P
    user.run(0.5)
    user.both("open", 0.4, (0, 0), (0.03, 0))
    user.both("fist", 0.6, (0, 0), (0.03, 0))
    # sem controle ativo e sem mostrar as palmas
    user.run(0.5)
    user.mode = Mode.IDLE
    user.both("relaxed", 1.5, (-0.1, 0), (0.1, 0))
    user.both("fist", 0.8, (-0.1, 0), (0.1, 0))
    assert user.log == []


def test_hands_must_match_the_visible_wrists(user):
    user.big.config.palm = False
    user.both("open", 0.4, (-0.1, -0.5), (0.1, -0.5))  # pulsos do corpo estão bem abaixo
    user.both("fist", 0.5, (-0.1, -0.5), (0.1, -0.5))
    assert user.log == []


# --- cabeça ---


@pytest.mark.parametrize(("yaw", "side"), [(45, "right"), (-45, "left")])
def test_looking_away_pauses_and_looking_back_resumes(user, yaw, side):
    user.yaw = 12  # celular ao lado do monitor
    user.hold("point", 2)
    user.yaw += yaw
    user.hold("point", 0.4)
    assert not user.outs[-1].paused
    user.hold("point", 0.8)
    assert user.outs[-1].paused and user.outs[-1].side == side
    user.yaw = 12
    user.hold("point", 0.7)
    assert not user.outs[-1].paused and user.outs[-1].side is None
    assert user.log == []


def test_glances_keyboard_and_hidden_face_do_not_pause(user):
    user.hold("point", 2)
    for yaw, pitch, seconds in ((40, 0, 0.4), (0, 0, 0.5), (0, -22, 2), (20, 10, 2), (0, 0, 0.5)):
        user.yaw, user.pitch = yaw, pitch
        user.hold("point", seconds)
    user.face = False
    user.hold("point", 4)
    assert not any(o.paused for o in user.outs)


def test_face_lost_while_turning_pauses(user):
    user.hold("point", 2)
    user.yaw = 34
    user.hold("point", 0.25)
    user.face = False
    user.hold("point", 1.6)
    assert user.outs[-1].paused and user.outs[-1].side == "right"


def test_drag_is_never_interrupted(user):
    user.hold("point", 2)
    user.mode, user.yaw = Mode.PINCHING, 50
    user.hold("point", 2)
    assert not any(o.paused for o in user.outs)
    user.mode = P
    user.hold("point", 0.3)
    assert user.outs[-1].paused


def test_palm_or_recenter_accepts_the_new_direction(user):
    for accept in ("palm", "recenter"):
        user.yaw = 0
        user.hold("point", 2.0)
        user.yaw = 50
        user.hold("point", 1.2)
        assert user.outs[-1].paused
        user.mode = Mode.IDLE
        if accept == "palm":
            user.hold("open", 1.0)
        else:
            user.big.recenter()
        user.mode = P
        user.hold("point", 1.5)
        assert not user.outs[-1].paused
        user.yaw = 0
        user.hold("point", 1.2)
        assert user.outs[-1].side == "left"
        user.big.reset()


# --- corpo ---


def test_crossed_arms_toggle_once_per_crossing(user):
    for paused in (True, False):
        user.arms = "crossed"
        user.run(2.5)
        assert user.outs[-1].paused is paused
        user.arms = "down"
        user.run(1)
        assert user.outs[-1].paused is paused
    assert "Retomado" in [o.label for o in user.outs]
    assert user.log == []


def test_one_raised_arm_opens_task_view_once(user):
    user.arms = "raised"
    user.run(2)
    assert user.actions == [Action.TASK_VIEW]
    for arms in ("down", "both", "down", "chin"):
        user.arms = arms
        user.run(1.5)
    assert user.actions == [Action.TASK_VIEW]


@pytest.mark.parametrize(("size", "sign"), [(1.35, 1), (0.74, -1)])
def test_leaning_zooms_gently_and_stops(user, size, sign):
    user.hold("point", 2)
    user.size = size
    user.hold("point", 5)
    zooms = [c.amount for c in user.log]
    assert zooms == [sign] * 6
    user.size = 1.0
    user.hold("point", 3)
    assert len(user.log) == 6


def test_posture_changes_do_not_zoom(user):
    user.hold("point", 2)
    for _ in range(40):
        user.size *= 1.01
        user.hold("point", 0.25)
    user.size *= 1.12
    user.hold("point", 3)
    user.mode = Mode.IDLE
    user.size *= 1.4
    user.run(3)
    assert user.log == []


# --- geral ---


@pytest.mark.parametrize(("a", "b"), [(PORTRAIT, LANDSCAPE), (LANDSCAPE, PORTRAIT)])
def test_rotating_the_phone_is_not_a_gesture(a, b):
    user = User(a)
    user.at = np.array([0.08, 0.1])
    user.hold("open", 1.5)
    user.aspect, user.scale = b, 1.4 * (a / b) ** 0.5
    user.size, user.yaw = (a / b) ** 0.5, 40.0
    user.at = np.array([-0.1, 0.1])
    user.hold("open", 0.3)
    user.hold("point", 3)
    assert user.log == [] and not any(o.paused for o in user.outs)
    user.at = np.array([-0.1, 0.0])
    user.hold("open", 0.4)
    user.move("open", 0.2, 0, 0.28)
    user.hold("open", 0.2)
    assert user.actions == [Action.NEXT_WINDOW]


def test_rotation_ends_a_resize_and_keeps_a_requested_pause():
    user = User(PORTRAIT)
    start_two(user, "fist")
    user.aspect = LANDSCAPE
    user.both("fist", 0.5, (-0.1, 0), (0.1, 0))
    assert user.log == [ResizeStart(0.5, 0.5), ResizeEnd()]
    user.arms = "crossed"
    user.run(1.5)
    assert user.outs[-1].paused
    user.arms = "down"
    user.aspect = PORTRAIT
    user.run(0.5)
    assert user.outs[-1].paused


def test_flags_apply_live(user):
    start_two(user, "fist")
    user.big.config.two_hands = False
    out = user.step(("left", "fist", (-0.1, 0)), ("right", "fist", (0.1, 0)))
    assert out.commands == (ResizeEnd(),) and not out.capture
    user.arms = "crossed"
    user.run(1.5)
    assert user.outs[-1].paused
    user.big.config.body = False
    assert not user.step().paused
    user.arms, user.yaw = "down", 0
    user.hold("point", 2)
    user.yaw = 50
    user.hold("point", 1.2)
    assert user.outs[-1].paused
    user.big.config.head = False
    assert not user.step().paused
    user.big.config.palm = False
    user.log.clear()
    user.hold("open", 0.4)
    user.move("open", 0.2, 0, 0.28)
    user.hold("open", 0.4)
    assert user.log == []


def test_stale_or_broken_body_is_ignored():
    user = User()
    user.hold("point", 2)
    nan = np.full((33, 3), np.nan, dtype=np.float32)
    old = BodyFrame(user.t - 1, user.aspect, Face(80, 0, 0, 0.5, 0.5, 0.2))
    for i in range(60):
        t = user.t + i / 30
        for body in (old, BodyFrame(t, user.aspect, None, nan)):
            out = user.big.update(HandFrame(i, t, user.aspect), body, P)
            assert out == BigOutput()


@pytest.mark.parametrize("seed", range(6))
def test_two_minutes_of_ordinary_use_do_nothing(seed):
    """Apontar, clicar, arrastar, coçar o rosto, olhar o teclado, ajeitar-se na cadeira."""
    user = User(PORTRAIT if seed % 2 else LANDSCAPE, 24)
    user.flicker = 0.05
    rng = user.rng = np.random.default_rng(seed)
    for _ in range(80):
        user.mode = P
        user.pitch, user.yaw = rng.uniform(-20, 10), rng.uniform(-15, 15)
        user.size = rng.uniform(0.94, 1.07)
        user.arms = rng.choice(["down", "down", "none", "chin"])
        user.face = rng.random() > 0.15
        dx, dy = rng.uniform(-0.15, 0.15, 2) - 0.6 * user.at
        match rng.integers(5):
            case 0 | 1:
                user.move(rng.choice(["point", "relaxed"]), dx, dy, rng.uniform(0.2, 0.8))
                user.hold("point", 0.5)
            case 2:
                user.mode = Mode.PINCHING
                user.hold("pinch", 0.2)
                user.move("pinch", dx, dy, 0.5)
            case 3:
                user.mode = Mode.GRABBING
                user.move("fist", dx, dy, 0.4)
                user.mode = P
                user.move("open", dx / 2, dy / 2, 0.2)
                user.hold("relaxed", 0.4)
            case 4:
                user.move("open", 0, 0.35, 0.4)
                user.mode = Mode.IDLE
                user.run(1.0)
                user.move("open", 0, -0.35, 0.4)
                user.hold("open", 0.6)
    assert user.log == []
    assert not any(o.paused for o in user.outs)
