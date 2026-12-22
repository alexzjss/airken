"""Braços e tronco: cruzar pausa, levantar um braço abre a visão de tarefas, inclinar dá zoom."""

from __future__ import annotations

import math

import numpy as np

from airken.types import Action, BodyFrame, Command, Mode, Shortcut, Zoom

NOSE = 0
L_SHOULDER, R_SHOULDER, L_ELBOW, R_ELBOW, L_WRIST, R_WRIST = 11, 12, 13, 14, 15, 16
VISIBLE = 0.5
GAP = 0.5  # buraco nas leituras que zera a contagem
CROSS, UNCROSS = 0.8, 0.4
RAISE, LOWER = 0.5, 0.4
ABOVE_HEAD = 0.60  # larguras de ombro acima do nariz: ~10 cm acima do topo da cabeça

LEAN_IN, LEAN_OUT = 1.22, 0.83
LEAN_ONE = 0.06  # exigência extra quando só o rosto ou só os ombros aparecem
LEAN_END = 0.10
LEAN_NEUTRAL = 0.08
LEAN_QUICK = 1.2  # s do neutro até o limiar; mais lento que isso é mudança de postura
LEAN_HOLD = 0.5
LEAN_LEARN = 1.0
LEAN_TAU = 12.0
LEAN_REST = 1.0
STEP_EVERY = 0.4
MAX_STEPS = 6


class _Pose:
    """Pose mantida por um tempo, contada uma vez até ser desfeita."""

    def __init__(self, hold: float, release: float) -> None:
        self._hold, self._release = hold, release
        self._on: float | None = None
        self._off: float | None = None
        self.used = False

    def restart(self) -> None:
        self._on = self._off = None

    def update(self, t: float, raw: bool) -> bool:
        if not raw:
            self._on = None
            self._off = self._off if self._off is not None else t
            if t - self._off >= self._release:
                self.used = False
            return False
        self._off = None
        self._on = self._on if self._on is not None else t
        if self.used or t - self._on < self._hold - 1e-6:
            return False
        self.used = True
        return True


class Body:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.paused = False
        self.arm_t = -math.inf  # última vez com um braço erguido
        self._t: float | None = None
        self._crossed = _Pose(CROSS, UNCROSS)
        self._raised = _Pose(RAISE, LOWER)
        self._rest = -math.inf
        self.forget()

    def forget(self) -> None:
        """A imagem mudou de geometria: medidas antigas não valem. A pausa pedida fica."""
        self._crossed.restart()
        self._raised.restart()
        self._base: dict[str, float] = {}
        self._learning: float | None = None
        self._neutral_t = -math.inf
        self._lean = self._steps = 0
        self._lean_since: float | None = None
        self._step_t = 0.0

    def update(
        self, body: BodyFrame, mode: Mode, busy: bool, held: bool, recent: bool
    ) -> tuple[tuple[Command, ...], str]:
        """``busy``: arrasto ou duas mãos em curso; ``held``: pausado pela cabeça;
        ``recent``: outro atalho acabou de disparar."""
        t = body.t
        if self._t is not None and t - self._t > GAP:
            self._crossed.restart()
            self._raised.restart()
            self._stop_lean(t)
            self._learning = None
        dt = min(t - self._t, GAP) if self._t is not None else 0.0
        self._t = t
        p = _points(body)

        if self._crossed.update(t, not busy and p is not None and _is_crossed(p)):
            self.paused = not self.paused
            self._stop_lean(t)
            return (), "Pausado" if self.paused else "Retomado"
        raised = p is not None and _is_raised(p)
        if raised:
            self.arm_t = t
        fired = self._raised.update(t, raised and not busy)
        if self.paused or held:
            self._stop_lean(t)
            return (), ""
        if fired and not recent:
            return (Shortcut(Action.TASK_VIEW),), "Visão de tarefas"
        return self._leaning(t, dt, _sizes(body, p), mode, busy or raised)

    def _stop_lean(self, t: float) -> None:
        if self._lean:
            self._rest = t + LEAN_REST
        self._lean = self._steps = 0
        self._lean_since = None

    def _leaning(
        self, t: float, dt: float, sizes: dict[str, float], mode: Mode, busy: bool
    ) -> tuple[tuple[Command, ...], str]:
        if mode is not Mode.POINTING or busy or not sizes:
            self._stop_lean(t)
            self._neutral_t = -math.inf
            return (), ""
        self._learning = self._learning if self._learning is not None else t
        learning = t - self._learning < LEAN_LEARN
        ratios = [size / self._base.setdefault(key, size) for key, size in sizes.items()]
        if not self._lean:
            # Acompanha também fora do neutro: quem mudou de posição ganha outra referência
            rate = min(dt / (0.4 if learning else LEAN_TAU), 1.0)
            for key, size in sizes.items():
                self._base[key] *= (size / self._base[key]) ** rate
        if learning:
            return (), ""
        # Os dois sinais têm de concordar: virar o rosto ou os ombros altera só um deles
        low, high = min(ratios), max(ratios)
        if max(abs(low - 1), abs(high - 1)) < LEAN_NEUTRAL:
            self._neutral_t = t
        margin = LEAN_ONE if len(ratios) == 1 else 0.0

        if self._lean:
            if low < 1 + LEAN_END if self._lean > 0 else high > 1 - LEAN_END:
                self._stop_lean(t)
                return (), ""
        else:
            way = 1 if low > LEAN_IN + margin else -1 if high < LEAN_OUT - margin else 0
            if not way or t < self._rest:
                self._lean_since = None
                return (), ""
            if self._lean_since is None:
                if t - self._neutral_t > LEAN_QUICK:
                    return (), ""
                self._lean_since = t
            if t - self._lean_since < LEAN_HOLD - 1e-6:
                return (), ""
            self._lean, self._step_t = way, -math.inf
        if self._steps >= MAX_STEPS or t - self._step_t < STEP_EVERY - 1e-6:
            return (), ""
        self._steps += 1
        self._step_t = t
        label = "Aproximando" if self._lean > 0 else "Afastando"
        return (Zoom(float(self._lean)),), label


def _points(body: BodyFrame) -> np.ndarray | None:
    if body.pose is None:
        return None
    p = np.asarray(body.pose, dtype=float)
    if p.shape != (33, 3) or not np.isfinite(p).all():
        return None
    return p * (body.aspect, 1.0, 1.0)


def wrists(body: BodyFrame) -> list[tuple[float, float]] | None:
    """Pulsos em alturas de imagem, se os dois estiverem bem visíveis."""
    p = _points(body)
    if p is None or min(p[L_WRIST, 2], p[R_WRIST, 2]) < 0.7:
        return None
    return [(float(p[i, 0]), float(p[i, 1])) for i in (L_WRIST, R_WRIST)]


def _width(p: np.ndarray) -> float | None:
    """Largura dos ombros; None sem os dois visíveis ou com o corpo de lado."""
    if min(p[L_SHOULDER, 2], p[R_SHOULDER, 2]) < VISIBLE:
        return None
    width = float(p[R_SHOULDER, 0] - p[L_SHOULDER, 0])
    return width if width > 0.05 else None


def _is_crossed(p: np.ndarray) -> bool:
    width = _width(p)
    if width is None or p[[L_ELBOW, R_ELBOW, L_WRIST, R_WRIST], 2].min() < VISIBLE:
        return False
    middle = (p[L_SHOULDER, :2] + p[R_SHOULDER, :2]) / 2
    left, right = (p[L_WRIST, :2] - middle) / width, (p[R_WRIST, :2] - middle) / width
    return (
        left[0] > 0.12
        and right[0] < -0.12
        and all(0.0 < w[1] < 1.3 for w in (left, right))
        and math.dist(p[L_WRIST, :2], p[R_ELBOW, :2]) < 0.6 * width
        and math.dist(p[R_WRIST, :2], p[L_ELBOW, :2]) < 0.6 * width
    )


def _is_raised(p: np.ndarray) -> bool:
    """Um braço só: com os dois erguidos a pessoa está se espreguiçando."""
    width = _width(p)
    if width is None or p[NOSE, 2] < VISIBLE:
        return False
    limit = p[NOSE, 1] - ABOVE_HEAD * width

    def up(shoulder: int, elbow: int, wrist: int) -> bool:
        return (
            p[wrist, 1] < limit
            and p[elbow, 1] < p[shoulder, 1] - 0.05 * width
            and min(p[wrist, 2], p[elbow, 2]) > VISIBLE
        )

    left, right = up(L_SHOULDER, L_ELBOW, L_WRIST), up(R_SHOULDER, R_ELBOW, R_WRIST)
    other = p[R_WRIST if left else L_WRIST, 1]
    return left != right and other > p[NOSE, 1]


def _sizes(body: BodyFrame, p: np.ndarray | None) -> dict[str, float]:
    sizes = {}
    if body.face is not None and math.isfinite(body.face.size) and body.face.size > 0.02:
        sizes["face"] = body.face.size
    if p is not None and (width := _width(p)) is not None:
        sizes["shoulders"] = width
    return sizes
