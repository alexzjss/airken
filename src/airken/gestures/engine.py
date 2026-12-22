"""Máquina de estados: quadros de mão -> comandos de cursor e janela.

Espaços usados aqui:
- alvo: posição da mão na tela, 0..1 mas SEM limitar às bordas, para que arrastar e rolar
  continuem coerentes quando a mão passa um pouco da zona;
- metros: posição física estimada, para limiares de velocidade que valham perto e longe da
  câmera e para qualquer tamanho de zona.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np

from airken.config import GestureConfig
from airken.gestures import features as ft
from airken.gestures.features import HandFeatures, Latch
from airken.gestures.filters import OneEuroFilter
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Command,
    Direction,
    EngineOutput,
    EngineState,
    GrabEnd,
    GrabMove,
    GrabStart,
    Hand,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    Scroll,
)

# O beta usual do One Euro supõe pixels; o filtro roda numa tela virtual desta largura.
FILTER_UNITS = 1000.0
MIN_ZONE = 0.02  # evita ganho infinito com uma zona degenerada na configuração
OVERSHOOT = 1.0  # quanto o alvo pode passar da tela, em telas

# Identidade da mão, em metros
FOLLOW_BASE, FOLLOW_SPEED = 0.08, 5.0  # alcance = base + velocidade * dt
FOLLOW_MAX = 0.35
# Salto que nenhuma mão faz em um quadro: m, mais aceleração (m/s²) * dt²
GLITCH_BASE, GLITCH_ACCEL = 0.05, 10.0
OTHER_SIDE_PENALTY = 2.0  # o rótulo esquerda/direita oscila; pesa, mas não decide sozinho

ARM_GRACE = 0.15  # palma pode falhar por este tempo sem zerar o progresso
ARM_MAX_SPEED = 0.5  # m/s; aceno não é pedido de ativação
LOW_SECONDS = 0.15
LOW_SECONDS_GRAB = 0.5  # lançar para baixo passa da zona de propósito

# Coleira: o cursor só anda quando o alvo se afasta mais que o raio
LEASH_PINCH, LEASH_FIST = 0.03, 0.05
LEASH_AFTER_CLICK, AFTER_CLICK_SECONDS = 0.025, 0.4
LEASH_DECAY = 0.10  # s; como a folga some quando deixa de ser necessária
DRAG_START, GRAB_MOVE_START = 0.018, 0.010
DOUBLE_CLICK_SECONDS, DOUBLE_CLICK_RADIUS = 0.6, 0.04

# Projeta o fechamento da mão para não clicar antes de agarrar. Mais que 0,2 s já engole
# toques rápidos feitos com os outros dedos dobrados.
FIST_LOOKAHEAD, OPENNESS_WINDOW = 0.20, 0.05  # s
CLOSING_NOISE = 0.4  # 1/s; com a mão longe, o ruído sozinho parece fechamento lento
TAP_RELEASE = 0.15  # abertura, a partir do mínimo, que solta um clique ainda parado
TAP_REPRESS = 0.12
DRAG_RELEASE_SECONDS = 0.06

SCROLL_X, SCROLL_Y = 17.0, 10.0  # ~100 px por clique em 16:9: o conteúdo segue a mão
SCROLL_START = 0.015
SCROLL_RAIL = 1.7  # razão entre eixos acima da qual a rolagem trava em um deles
SCROLL_PAUSE = 0.25

THROW_SPEED = 0.5  # m/s
THROW_TRAVEL = 0.04  # m
THROW_BEFORE = 0.12  # s antes de a mão começar a abrir
THROW_OPENING = 0.15  # s; duração máxima esperada da abertura
THROW_SPAN = 0.06

CORNER_IN, CORNER_OUT = 0.08, 0.13  # distância às bordas superior e direita
CORNER_STILL, CORNER_MOVING = 0.15, 0.35  # m/s
CORNER_SETTLE = 0.15  # s parado antes de mostrar que vai fechar

_Vec = np.ndarray


class GestureEngine:
    """Sem relógio próprio: todo o tempo vem de ``HandFrame.t`` e de ``tick``."""

    def __init__(self, config: GestureConfig):
        self.config = config
        self._filter = OneEuroFilter()
        self._clear()
        self._t = -math.inf

    # --- API ---

    def process(self, frame: HandFrame) -> EngineOutput:
        t = frame.t
        if not math.isfinite(t) or t <= self._t:
            return EngineOutput(self._state())
        # Um buraco maior que a tolerância conta como mão perdida mesmo sem tick.
        out = self._expire(t)
        self._t = t
        hand = self._pick(frame)
        if hand is not None:
            if self._active:
                self._step(hand, t, out)
            else:
                self._arm(hand, t, out)
        elif self._mode is Mode.ARMING and t - self._palm_t > ARM_GRACE:
            self._clear()
        return EngineOutput(self._state(), tuple(out))

    def tick(self, t: float) -> EngineOutput:
        out = self._expire(t) if math.isfinite(t) else []
        return EngineOutput(self._state(), tuple(out))

    def reset(self) -> EngineOutput:
        out = self._deactivate()
        self._t = -math.inf
        return EngineOutput(EngineState(), tuple(out))

    # --- Ciclo de vida ---

    def _clear(self) -> None:
        self._mode = Mode.IDLE
        self._active = False
        self._progress = 0.0
        self._pinch = 0.0
        self._cursor: _Vec | None = None
        self._seen_t = 0.0
        self._scale = 0.0
        self._side = ""
        self._suspect = False
        self._trail: deque[tuple[float, float, float]] = deque()  # t, posição (alturas)
        self._palm_t = self._arm_t = 0.0
        self._low_t: float | None = None
        self._zone: tuple[float, float, float, float] | None = None
        self._filter.reset()

        self._left = Latch(0.03, 0.03)
        self._right = Latch(0.06, 0.03)
        self._fist = Latch(0.05, 0.03)
        self._scrolling = Latch(0.08, 0.05)
        self._left_ready = self._right_ready = self._fist_ready = True
        self._must_open = False
        self._pinch_low = 0.0  # mínimo durante a pinça
        self._pinch_high = math.inf  # máximo desde a última
        self._open_trail: deque[tuple[float, float]] = deque()
        self._fist_t = 0.0  # último instante com a mão realmente fechada

        self._slack = 0.0
        self._last_t = 0.0
        self._hold_ref: _Vec | None = None  # alvo quando o botão desceu / a mão fechou
        self._offset = np.zeros(2)
        self._moved = False
        self._beyond = False
        self._click: tuple[float, _Vec] | None = None
        self._corner_t: float | None = None
        self._scroll_pose = False
        self._scroll_ref = np.zeros(2)
        self._scroll_t = 0.0
        self._scroll_axes = (0.0, 0.0)

    def _deactivate(self) -> list[Command]:
        out: list[Command] = [ReleaseAll()] if self._active else []
        self._clear()
        return out

    def _expire(self, t: float) -> list[Command]:
        if self._mode is Mode.IDLE or t - self._seen_t <= self.config.lost_seconds:
            return []
        return self._deactivate()

    def _state(self) -> EngineState:
        if self._mode is Mode.IDLE:
            return EngineState()
        cursor = None if self._cursor is None else self._xy()
        return EngineState(self._mode, cursor, self._progress, self._pinch)

    def _xy(self) -> tuple[float, float]:
        x, y = np.clip(self._cursor, 0.0, 1.0)
        return float(x), float(y)

    # --- Qual mão ---

    def _pick(self, frame: HandFrame) -> HandFeatures | None:
        aspect = frame.aspect
        if not (math.isfinite(aspect) and aspect > 0):
            return None
        seen = [(h, f) for h in frame.hands if (f := ft.extract(h, aspect)) is not None]
        if self._mode is Mode.IDLE:
            return self._pick_new(seen, aspect)
        _, x0, y0 = self._trail[-1]
        dt = frame.t - self._seen_t
        reach = min(FOLLOW_BASE + FOLLOW_SPEED * dt, FOLLOW_MAX)
        best, best_d = None, reach
        for hand, f in seen:
            d = math.hypot(f.anchor[0] * aspect - x0, f.anchor[1] - y0) / self._scale
            if hand.side != self._side:
                d *= OTHER_SIDE_PENALTY
            if d < best_d:
                best, best_d = f, d
        if best is None:
            return None
        # Um quadro implausível é descartado; se o seguinte confirmar, era movimento mesmo.
        self._suspect = not self._suspect and self._jumped(best, frame.t, aspect)
        if self._suspect:
            return None
        self._track(best, frame.t, aspect)
        return best

    def _jumped(self, f: HandFeatures, t: float, aspect: float) -> bool:
        t1, x1, y1 = self._trail[-1]
        vx = vy = 0.0
        if len(self._trail) > 1:
            t0, x0, y0 = self._trail[-2]
            vx, vy = (x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)
        dt = t - t1
        off = math.hypot(f.anchor[0] * aspect - x1 - vx * dt, f.anchor[1] - y1 - vy * dt)
        return off / self._scale > GLITCH_BASE + GLITCH_ACCEL * dt * dt

    def _pick_new(self, seen: list[tuple[Hand, HandFeatures]], aspect: float):
        wanted = self.config.control_side
        palms = [
            (h.score, h.side, f)
            for h, f in seen
            if wanted in ("any", h.side) and ft.is_palm(f, held=False) and not self._is_low(f)
        ]
        if not palms:
            return None
        _, self._side, f = max(palms, key=lambda p: p[0])
        self._scale = f.scale
        self._track(f, self._t, aspect)
        return f

    def _track(self, f: HandFeatures, t: float, aspect: float) -> None:
        self._seen_t = t
        # A escala oscila com a pose; suavizada, não vira velocidade falsa.
        self._scale += 0.2 * (f.scale - self._scale)
        self._trail.append((t, f.anchor[0] * aspect, f.anchor[1]))
        while self._trail[0][0] < t - 0.5:
            self._trail.popleft()

    def _speed(self, t: float, window: float = 0.15) -> float:
        """Velocidade média em m/s na janela; infinita sem histórico suficiente."""
        old = next((p for p in self._trail if p[0] >= t - window - 1e-6), None)
        if old is None or t - old[0] < window * 0.5:
            return math.inf
        _, x, y = self._trail[-1]
        return math.hypot(x - old[1], y - old[2]) / self._scale / (t - old[0])

    def _is_low(self, f: HandFeatures) -> bool:
        y0, y1 = sorted((self.config.zone_y0, self.config.zone_y1))
        # Com a zona perto do rodapé, o limite ainda precisa caber dentro da imagem.
        return f.anchor[1] > min(y1 + 0.5 * (y1 - y0), max(0.93, y1 + 0.04))

    # --- Ativação ---

    def _arm(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        if self._mode is Mode.IDLE:
            self._mode = Mode.ARMING
            self._arm_t = self._palm_t = t
        speed = self._speed(t)
        calm = speed < ARM_MAX_SPEED or math.isinf(speed)
        palm = ft.is_palm(f, held=True) and calm and not self._is_low(f)
        if palm:
            self._palm_t = t
        elif t - self._palm_t > ARM_GRACE:
            self._clear()
            return
        self._last_t = t
        self._cursor = self._target(f, t)
        elapsed = t - self._arm_t
        self._progress = min(elapsed / max(self.config.arm_seconds, 1e-3), 1.0)
        if palm and self._progress >= 1.0 and len(self._trail) > 1:
            self._active = True
            self._mode = Mode.POINTING
            self._progress = 0.0
            out.append(MoveTo(*self._xy()))

    # --- Controle ---

    def _step(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        if self._check_low(f, t):
            out.extend(self._deactivate())
            return
        dt = t - self._last_t
        self._last_t = t
        target = self._target(f, t)
        self._read_pose(f, t)

        if self._mode is Mode.PINCHING:
            self._step_pinch(f, t, target, out)
        elif self._mode in (Mode.GRABBING, Mode.CLOSING):
            self._step_grab(t, target, out)
        elif self._mode is Mode.SCROLLING:
            self._step_scroll(t, target, out)
        else:
            self._step_point(f, t, dt, target, out)
        self._pinch = self._pinch_value(f)

    def _check_low(self, f: HandFeatures, t: float) -> bool:
        if not self._is_low(f):
            self._low_t = None
            return False
        if self._low_t is None:
            self._low_t = t
        grabbing = self._mode in (Mode.GRABBING, Mode.CLOSING)
        return t - self._low_t >= (LOW_SECONDS_GRAB if grabbing else LOW_SECONDS)

    def _target(self, f: HandFeatures, t: float) -> _Vec:
        c = self.config
        zone = (c.zone_x0, c.zone_y0, c.zone_x1, c.zone_y1)
        changed = self._zone is not None and zone != self._zone
        self._zone = zone
        x0, x1 = sorted((c.zone_x0, c.zone_x1))
        y0, y1 = sorted((c.zone_y0, c.zone_y1))
        raw = np.array(
            [
                (f.anchor[0] - x0) / max(x1 - x0, MIN_ZONE),
                (f.anchor[1] - y0) / max(y1 - y0, MIN_ZONE),
            ]
        )
        raw = np.clip(raw, -OVERSHOOT, 1.0 + OVERSHOOT)
        if changed:
            self._rebase(raw)
        self._filter.min_cutoff = c.filter_min_cutoff
        self._filter.beta = c.filter_beta
        return self._filter(raw * FILTER_UNITS, t) / FILTER_UNITS

    def _rebase(self, raw: _Vec) -> None:
        """Zona trocada em uso: o cursor fica onde está em vez de saltar."""
        self._filter.reset()
        self._scroll_ref = raw
        self._scroll_axes = (0.0, 0.0)
        if self._cursor is not None:
            self._slack = _dist(raw, self._cursor)
            self._offset = self._cursor - raw
            self._hold_ref = raw

    def _read_pose(self, f: HandFeatures, t: float) -> None:
        self._open_trail.append((t, f.openness))
        while len(self._open_trail) > 2 and self._open_trail[1][0] <= t - OPENNESS_WINDOW:
            self._open_trail.popleft()
        self._scroll_pose = ft.is_scroll(f, held=True)
        if f.openness < ft.FIST_ON:
            self._fist_t = t
        # Reabilitações: cada gesto exige que o anterior tenha sido desfeito de verdade.
        if f.pinch_index > ft.PINCH_OFF and f.openness > ft.FIST_OFF:
            self._left_ready = True
        # Apontando, o polegar descansa sobre o médio dobrado: esse contato não é um toque.
        if f.fingers[1] < ft.MIDDLE_FREE:
            self._right_ready = False
        elif f.pinch_middle > ft.RIGHT_OFF:
            self._right_ready = True
        if f.openness > ft.FIST_OFF:
            self._fist_ready = True
        if self._must_open and f.openness > 0.6 and f.pinch_index > ft.PINCH_OFF:
            self._must_open = False

    def _projected_openness(self, f: HandFeatures, t: float) -> float:
        t0, o0 = self._open_trail[0]
        if t - t0 < 1e-3:
            return f.openness
        rate = (f.openness - o0) / (t - t0) + CLOSING_NOISE
        return f.openness + min(rate, 0.0) * FIST_LOOKAHEAD

    def _step_point(
        self, f: HandFeatures, t: float, dt: float, target: _Vec, out: list[Command]
    ) -> None:
        self._follow(f, t, dt, target)
        if self._must_open:
            self._emit_move(out)
            return

        self._pinch_high = max(self._pinch_high, f.pinch_index)
        closing = self._projected_openness(f, t) < ft.PINCH_MIN_OPENNESS
        left = (
            self._left_ready
            and not closing
            and ft.is_left_pinch(f)
            and f.pinch_index < self._pinch_high - TAP_REPRESS
        )
        right = self._right_ready and not closing and ft.is_right_pinch(f, held=False)
        fist = self._fist_ready and ft.is_fist(f, held=False)

        if self._fist.update(t, fist):
            self._hold(target)
            self._mode = Mode.GRABBING
            self._corner_t = None
            self._left_ready = self._right_ready = self._fist_ready = False
            out.append(GrabStart(*self._xy()))
        elif self._left.update(t, left):
            if self._click is not None:
                # O Windows só reconhece o duplo clique a poucos pixels do primeiro.
                at, where = self._click
                near = _dist(where, self._cursor) < DOUBLE_CLICK_RADIUS
                if near and t - at < DOUBLE_CLICK_SECONDS:
                    self._cursor = where.copy()
            self._hold(target)
            self._mode = Mode.PINCHING
            self._pinch_low = f.pinch_index
            self._fist_ready = self._right_ready = False
            out.append(ButtonDown(*self._xy()))
        elif self._right.update(t, right):
            self._right.reset()
            self._right_ready = False
            out += (ButtonDown(*self._xy(), "right"), ButtonUp(*self._xy(), "right"))
        elif self._scrolling.update(t, ft.is_scroll(f, held=False)):
            self._mode = Mode.SCROLLING
            self._scroll_ref = target
            self._scroll_t = t
            self._scroll_axes = (0.0, 0.0)
        else:
            self._emit_move(out)
            return
        if self._mode is not Mode.POINTING:
            self._idle_latches()

    def _idle_latches(self) -> None:
        """Confirmações pela metade não atravessam a troca de modo."""
        self._left.reset(self._mode is Mode.PINCHING)
        self._fist.reset(self._mode is Mode.GRABBING)
        self._scrolling.reset(self._mode is Mode.SCROLLING)
        self._right.reset()

    def _to_pointing(self, target: _Vec) -> None:
        self._mode = Mode.POINTING
        self._progress = 0.0
        self._idle_latches()
        self._hold_ref = None
        self._open_trail.clear()
        # A folga atual some aos poucos: o cursor desliza até a mão em vez de saltar.
        self._slack = _dist(target, self._cursor)

    # --- Cursor ---

    def _pinch_value(self, f: HandFeatures) -> float:
        if self._mode is Mode.PINCHING:
            return 1.0
        if self._mode is not Mode.POINTING or f.openness < ft.PINCH_MIN_OPENNESS:
            return 0.0
        return _ramp(f.pinch_index, 0.80, ft.PINCH_ON)

    def _follow(self, f: HandFeatures, t: float, dt: float, target: _Vec) -> None:
        gap = f.pinch_index
        if f.fingers[1] > ft.MIDDLE_FREE:
            gap = min(gap, f.pinch_middle)
        radius = LEASH_PINCH * _ramp(gap, 0.62, 0.42)
        radius = max(radius, LEASH_FIST * _ramp(f.openness, 0.65, 0.35))
        if self._click is not None and t - self._click[0] < AFTER_CLICK_SECONDS:
            radius = max(radius, LEASH_AFTER_CLICK)
        self._slack = max(radius, self._slack * math.exp(-dt / LEASH_DECAY))
        if self._slack < 5e-4:
            self._slack = 0.0
        gap_vec = target - self._cursor
        distance = float(np.linalg.norm(gap_vec))
        if distance > self._slack:
            self._cursor = target - gap_vec * (self._slack / distance)

    def _emit_move(self, out: list[Command]) -> None:
        out.append(MoveTo(*self._xy()))

    def _hold(self, target: _Vec) -> None:
        self._cursor = np.clip(self._cursor, 0.0, 1.0)
        self._hold_ref = target
        self._moved = self._beyond = False

    def _drag(self, target: _Vec, threshold: float) -> bool:
        """Move o cursor com deslocamento fixo depois de vencer o limiar, sem salto."""
        if not self._moved:
            before, self._beyond = self._beyond, _dist(target, self._hold_ref) >= threshold
            if not (before and self._beyond):  # dois quadros: um ponto ruim não arrasta
                return False
            self._moved = True
            # Desconta só o limiar: o resto do percurso até aqui foi movimento de verdade.
            step = target - self._hold_ref
            step *= threshold / np.linalg.norm(step)
            self._offset = self._cursor - self._hold_ref - step
        self._cursor = target + self._offset
        return True

    # --- Pinça ---

    def _step_pinch(self, f: HandFeatures, t: float, target: _Vec, out: list[Command]) -> None:
        gap = f.pinch_index
        self._pinch_low = min(self._pinch_low, gap)
        if self._moved:
            released = gap > ft.PINCH_OFF
        else:
            # Entre os toques de um duplo clique os dedos mal se afastam.
            released = gap > min(max(self._pinch_low + TAP_RELEASE, ft.PINCH_ON), ft.PINCH_OFF)
        delay = DRAG_RELEASE_SECONDS if self._moved else None
        if self._left.update(t, not released, delay):
            out.append(ButtonUp(*self._xy()))
            self._click = None if self._moved else (t, self._cursor.copy())
            self._pinch_high = gap
            self._to_pointing(target)
        # Abrindo os dedos o alvo treme; o botão deve subir onde a mão parou.
        elif not self._left.pending and self._drag(target, DRAG_START):
            self._emit_move(out)

    # --- Agarrar ---

    def _step_grab(self, t: float, target: _Vec, out: list[Command]) -> None:
        _, openness = self._open_trail[-1]
        if self._fist.update(t, openness < ft.FIST_OFF):
            throw = None if self._mode is Mode.CLOSING else self._throw()
            out.append(GrabEnd(*self._xy(), throw))
            self._to_pointing(target)
            return
        if self._fist.pending:
            return
        if self._drag(target, GRAB_MOVE_START):
            out.append(GrabMove(*self._xy()))
        self._check_corner(t, out)
        if self._must_open:
            self._to_pointing(target)

    def _check_corner(self, t: float, out: list[Command]) -> None:
        inside = self._corner_t is not None
        x, y = self._xy()
        margin, limit = (CORNER_OUT, CORNER_MOVING) if inside else (CORNER_IN, CORNER_STILL)
        if max(1.0 - x, y) > margin or self._speed(t) > limit:
            self._corner_t = None
            self._mode = Mode.GRABBING
            self._progress = 0.0
            return
        if not inside:
            self._corner_t = t
        dwell = t - self._corner_t
        self._progress = min(dwell / max(self.config.close_seconds, 1e-3), 1.0)
        if self._progress >= 1.0:
            out.append(CloseGrabbed())
            self._must_open = True
        elif dwell >= CORNER_SETTLE:
            self._mode = Mode.CLOSING
        else:
            self._progress = 0.0

    def _throw(self) -> Direction | None:
        """Maior velocidade média pouco antes de a mão abrir.

        Abrir leva vários quadros e a mão já desacelera, então a velocidade no instante da
        soltura não serve. A janela parte do último quadro com o punho fechado, para que um
        movimento rápido que PAROU antes de abrir não vire lançamento.
        """
        # Punho frouxo pode passar muito tempo sem contar como fechado; daí o segundo limite.
        opening = max(self._fist_t, self._t - THROW_OPENING)
        points = [p for p in self._trail if p[0] >= opening - THROW_BEFORE - 1e-6]
        best, best_speed = None, THROW_SPEED
        for i, (t0, x0, y0) in enumerate(points):
            for j in range(i + 2, len(points)):
                t1, x1, y1 = points[j]
                if t1 - t0 < THROW_SPAN - 1e-6:
                    continue
                dx, dy = (x1 - x0) / self._scale, (y1 - y0) / self._scale
                travel = math.hypot(dx, dy)
                biggest = max(
                    math.hypot(b[1] - a[1], b[2] - a[2]) / self._scale
                    for a, b in zip(points[i:j], points[i + 1 : j + 1], strict=True)
                )
                # Quase todo o percurso em um único passo é erro do rastreador.
                if travel < THROW_TRAVEL or biggest > 0.85 * travel:
                    continue
                if travel / (t1 - t0) > best_speed:
                    best, best_speed = (dx, dy), travel / (t1 - t0)
        if best is None:
            return None
        dx, dy = best
        if abs(dx) > abs(dy):
            return Direction.RIGHT if dx > 0 else Direction.LEFT
        return Direction.DOWN if dy > 0 else Direction.UP

    # --- Rolagem ---

    def _step_scroll(self, t: float, target: _Vec, out: list[Command]) -> None:
        if self._scrolling.update(t, self._scroll_pose):
            self._to_pointing(target)
            return
        if self._scrolling.pending:
            self._scroll_ref = target  # dedos se fechando não rolam a página
            return
        delta = target - self._scroll_ref
        if self._scroll_axes == (0.0, 0.0):
            ax, ay = abs(delta[0]) * SCROLL_X, abs(delta[1]) * SCROLL_Y
            if np.linalg.norm(delta) < SCROLL_START:
                return
            self._scroll_axes = (float(ax * SCROLL_RAIL > ay), float(ay * SCROLL_RAIL > ax))
            self._scroll_ref = target
            self._scroll_t = t
            return
        if np.linalg.norm(delta) < 2e-3:
            if t - self._scroll_t > SCROLL_PAUSE:  # após uma pausa, escolhe o eixo de novo
                self._scroll_axes = (0.0, 0.0)
            return
        self._scroll_ref = target
        self._scroll_t = t
        # O conteúdo acompanha a mão: mão para baixo mostra o topo (roda positiva) e mão
        # para a direita mostra o que está à esquerda (roda horizontal negativa).
        k = self.config.scroll_speed
        dx = -float(delta[0]) * SCROLL_X * self._scroll_axes[0] * k
        dy = float(delta[1]) * SCROLL_Y * self._scroll_axes[1] * k
        if dx or dy:
            out.append(Scroll(dx, dy))


def _dist(a: _Vec, b: _Vec) -> float:
    return float(np.linalg.norm(a - b))


def _ramp(value: float, start: float, end: float) -> float:
    """0 em ``start``, 1 em ``end``, suave nas pontas."""
    x = min(max((value - start) / (end - start), 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)
