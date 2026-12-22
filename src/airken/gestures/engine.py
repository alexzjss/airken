"""Máquina de estados: quadros de mão -> comandos de cursor e janela.

O cursor é relativo (``pointer``): só importa quanto a mão andou, em metros. Clique
(``pinch``) e rolagem (``scroll``) têm módulo próprio; aqui ficam a identidade da mão, a
ativação e as transições entre modos.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from airken.config import GestureConfig
from airken.gestures import features as ft
from airken.gestures.features import HandFeatures, Latch
from airken.gestures.pinch import PinchTracker, Press
from airken.gestures.pointer import BOX, Motion, Pointer
from airken.gestures.scroll import Scroller
from airken.gestures.twist import Twist
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Command,
    Direction,
    EngineOutput,
    EngineState,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    Hand,
    HandFrame,
    Mode,
    MoveTo,
    ReleaseAll,
    RingEnd,
    RingMove,
    RingStart,
    ScrollStart,
)

# Identidade da mão, em metros
FOLLOW_BASE, FOLLOW_SPEED = 0.08, 5.0  # alcance = base + velocidade * dt
FOLLOW_MAX = 0.35
# Salto que nenhuma mão faz em um quadro: m, mais aceleração (m/s²) * dt²
GLITCH_BASE, GLITCH_ACCEL = 0.05, 10.0
OTHER_SIDE_PENALTY = 2.0  # só com duas mãos à vista; o rótulo oscila e não decide sozinho

ARM_GRACE = 0.15  # palma pode falhar por este tempo sem zerar o progresso
ARM_MAX_SPEED = 0.5  # m/s; aceno não é pedido de ativação
REARM_WINDOW, REARM_FACTOR = 4.0, 0.5  # voltar logo depois de soltar o controle é mais rápido

# Baixar a mão: ela sai pela borda de baixo ou os dedos pendem. Uma mão baixa apoiada na
# mesa não faz nem uma coisa nem outra.
OUT_Y, OUT_SECONDS, OUT_SECONDS_GRAB = 0.98, 0.2, 0.6
HANG, HANG_SECONDS = -0.45, 0.35  # em palmas, como HandFeatures.upright
HANG_EASED = 0.35  # com a mão cansada o pulso pende sem querer dizer "parei"
DROP_FROM = 0.80  # altura na imagem de onde uma mão perdida conta como abaixada
DROP_TRAVEL, DROP_SPEED = 0.05, 0.15  # m, m/s

DRAG_EARLY, DRAG_START, EARLY_SECONDS = 0.012, 0.007, 0.25  # m; logo ao apertar, a mão treme
GRAB_MOVE_START = 0.006
AFTER_CLICK, AFTER_CLICK_SECONDS = 0.008, 0.35
# Polegar no médio: solto logo, é botão direito; segurado ou já levado para um lado, é o anel
RING_SECONDS, RING_TRAVEL = 0.38, 0.018
RING_TURN = 20.0  # graus; girar também abre sem esperar
TAP_OPENS = 0.13  # palmas; num toque rápido o polegar mal se afasta do médio
# Mira fina: o polegar encosta na lateral do indicador esticado, com a mão devagar. Nas gravações
# reais isso acontece sozinho umas poucas vezes por minuto; devagar, custa quase nada.
FINE_ON, FINE_OFF = 0.15, 0.26  # palmas
FINE_FINGER = 0.70  # extensão do indicador
FINE_SPEED = 0.22  # m/s
FINE_GAIN = 0.30
FINE_LINGER = 0.45  # s; o polegar sai da lateral para pinçar e o cursor não pode saltar
# Peteleco: liga nesta velocidade (m/s), acaba abaixo desta fração do pico, dura e anda isto
FLICK_ON, FLICK_END, FLICK_SECONDS = 0.32, 0.40, 0.32
FLICK_REST, FLICK_AGAIN = 0.20, 0.20  # m/s antes da arrancada; s entre dois petelecos
FLICK_SHORTEST, FLICK_LONGEST = 0.018, 0.13  # m
FLICK_WINDOW, FLICK_LEAD = 0.06, 0.08  # s; quando a velocidade acusa, a mão já saiu
FLICK_PINCH = 0.45  # dedos fechando: é um clique chegando, não um peteleco
# Foco que salta: sair desta distância do repouso leva ao elemento vizinho; ficar lá segue
# andando, mais depressa quanto mais longe; um curso longo vai direto aonde ele aponta.
STEP, STEP_LONG, STEP_LEASH = 0.022, 0.060, 0.070  # m
STEP_HOLD, STEP_SLOW, STEP_QUICK = 0.50, 0.30, 0.12  # s até repetir; entre repetições
STEP_THROW = 0.40  # s; curso longo mais demorado que isto é segurar, não lançar
STEP_ASIDE = 0.8  # desvio, em relação ao avanço, que já é outra direção
STEP_REST, STEP_DRIFT = 0.05, 1.0  # m/s, s; parada, o repouso acompanha a mão
STEP_SETTLE = 0.6  # s
STEP_STROKE = 0.02  # m; como o vizinho é pedido a quem conhece a tela
RECOIL, RECOIL_SPEED = 0.45, 0.10  # s, m/s; a mão recolhendo
# A mão que some por um instante (borda da imagem, movimento rápido) volta sem repetir a palma
RETURN_WITHIN, RETURN_REACH, RETURN_OPENNESS = 1.5, 0.30, 0.45  # s, m, 0..1
DOUBLE_CLICK_SECONDS, DOUBLE_CLICK_RADIUS = 0.6, 0.04
UP_REWIND = 0.02  # telas; soltar o arraste desfaz o tremor da abertura até aqui
# m/s. Quem mira para antes de pinçar. Nas gravações reais, pinças de verdade: até 0,10;
# dedos que se fecharam com a mão de passagem: 0,28 ou mais.
PASSING = 0.18
REWIND = 0.085  # alturas de tela; mais longe que isso, a mão ainda vinha chegando ao alvo
MIDDLE_SCORE = 0.85  # o indicador longe já confirma a intenção; exigir 1 perdia pinças reais
FOLDING, BECKON = 0.30, 0.08  # extensão perdida por anelar e mínimo, e pelo médio
MIDDLE_NEARER = 0.05  # palmas; com o médio mais perto do polegar, não é clique esquerdo
MIDDLE_BLOCK = 0.2  # s sem clique esquerdo depois de o polegar buscar o médio
PINCH_FREEZE_SPEED = 0.25  # m/s; mirando devagar, fechar os dedos freia o cursor

# Projeta o fechamento da mão para não clicar antes de agarrar. Mais que 0,2 s já engole
# toques rápidos feitos com os outros dedos dobrados.
FIST_LOOKAHEAD, OPENNESS_WINDOW = 0.20, 0.05  # s
CLOSING_NOISE = 0.4  # 1/s; com a mão longe, o ruído sozinho parece fechamento lento
FIRM, LOOSE_OPENNESS = 0.27, 0.68  # palmas; abertura projetada mínima sem contato firme
DRAG_RELEASE_SECONDS = 0.06

SCROLL_FAST, SCROLL_FAST_SECONDS = 0.35, 0.25  # apontando depressa, exige mais certeza
SCROLL_AGAIN = 1.2  # s; quem acabou de rolar volta a rolar já em movimento
AFTER_SCROLL = 0.25  # s sem clique: soltar os dois dedos parece uma pinça
RETURN_SECONDS, RETURN_AWAY, RETURN_REST = 1.0, 0.012, 0.15

THROW_SPEED = 0.5  # m/s
THROW_TRAVEL = 0.04  # m
THROW_BEFORE = 0.12  # s antes de a mão começar a abrir
THROW_OPENING = 0.15  # s; duração máxima esperada da abertura
THROW_SPAN = 0.06

CORNER_IN, CORNER_OUT = 0.08, 0.13  # distância às bordas superior e direita
CORNER_STILL, CORNER_MOVING = 0.15, 0.35  # m/s
CORNER_SETTLE = 0.15  # s parado antes de mostrar que vai fechar

_Vec = np.ndarray


@dataclass(slots=True)
class _Walk:
    """A mão conduzindo o foco: de onde ela saiu e para que lado foi."""

    home: _Vec
    t: float
    way: _Vec | None = None
    since: float = 0.0
    next: float = 0.0
    peak: float = 0.0
    thrown: bool = False
    start: _Vec | None = None  # onde o foco estava


class GestureEngine:
    """Sem relógio próprio: todo o tempo vem de ``HandFrame.t`` e de ``tick``.

    ``start``: onde o cursor aparece ao ativar (tela normalizada). O motor guarda ali a
    última posição; quem integra pode escrever a posição real do ponteiro.
    ``screen_aspect``: largura / altura do monitor controlado.
    """

    def __init__(self, config: GestureConfig):
        self.config = config
        self.start: tuple[float, float] = (0.5, 0.5)
        self.can_flick = False  # há elementos conhecidos na tela para onde pular
        self.can_step = False  # há bastante deles para andar só saltando
        self.anchored = False  # outra coisa move o cursor; a mão só clica, rola e escolhe
        self.screen_aspect = 16 / 9
        self.last_press: tuple[float, float] | None = None  # dedos antes e no fundo do clique
        self._t = self._released_t = -math.inf
        self._lost: tuple[float, tuple[float, float], float] | None = None
        self._aspect = 0.0
        self._clear()

    # --- API ---

    def process(self, frame: HandFrame) -> EngineOutput:
        t = frame.t
        if not math.isfinite(t) or t <= self._t:
            return EngineOutput(self._state())
        if not (math.isfinite(frame.aspect) and frame.aspect > 0):
            return EngineOutput(self._state())
        # Um buraco maior que a tolerância conta como mão perdida mesmo sem tick.
        out = self._expire(t)
        self._t = t
        if abs(frame.aspect - self._aspect) > 0.02 * frame.aspect:
            self._aspect = frame.aspect
            self._reframe(out)
        if self._came_back(frame, out):
            return EngineOutput(self._state(), tuple(out))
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
        self._t = self._released_t = -math.inf
        self._lost = None
        return EngineOutput(EngineState(), tuple(out))

    def suspend(self, t: float, since: float | None = None) -> EngineOutput:
        """Outro gesto ficou com a mão: solta tudo, mas o controle segue ativo.

        ``since``: quando esse gesto começou; o cursor volta para onde estava ali.
        """
        if not self._active:
            self._clear()
            return EngineOutput(EngineState(), (ReleaseAll(),))
        out: list[Command] = [ReleaseAll()]
        if self._mode is Mode.POINTING and since is not None:
            self._pointer.rewind(since)
            out.append(MoveTo(*self._xy()))
        self._mode = Mode.POINTING
        self._rest()
        self.hold(t)
        return EngineOutput(self._state(), tuple(out))

    def hold(self, t: float) -> EngineOutput:
        """Continua suspenso: a mão está ali, só não é daqui."""
        if self._active and t > self._t:
            self._t = self._seen_t = t
        return EngineOutput(self._state())

    # --- Ciclo de vida ---

    def _clear(self) -> None:
        self._lost = None
        self._active = False
        self._mode = Mode.IDLE
        self._pointer = Pointer(self.start)
        self._seen_t = 0.0
        self._side = ""
        self._votes = 0
        self._palm_t = self._arm_t = 0.0
        self._forget()

    def _forget(self) -> None:
        """Esquece movimento e gestos; preserva ativação e cursor."""
        self._progress = 0.0
        self._pinch = 0.0
        self._scale = 0.0
        self._last: tuple[float, float] | None = None  # âncora em alturas de imagem
        self._suspect = False
        self._jump_t = -math.inf
        self._motion = Motion()
        self._out_t: float | None = None
        self._hang_t: float | None = None

        self._right = Latch(0.08, 0.03)
        self._fist = Latch(0.05, 0.03)
        self._scrolling = Latch(0.09, 0.06)
        self._release = Latch(0.03, 0.03)
        self._index = PinchTracker()
        self._middle = PinchTracker()
        self._press: Press | None = None
        self._press_t = self._release_t = 0.0
        self._no_pinch_until = self._middle_t = -math.inf
        self._fist_ready = True
        self._must_open = False
        self._fingers: deque[tuple[float, tuple[float, ...], float]] = deque()
        self._fist_t = 0.0  # último instante com a mão realmente fechada

        self._hold_ref: _Vec | None = None  # mão quando o botão desceu / o punho fechou
        self._moved = self._beyond = False
        self._ring_at: _Vec | None = None  # mão quando o anel abriu
        self._twist = Twist()
        self._turned = 0.0  # giro da mão quando o polegar encostou no médio
        self._closest = 0.0  # menor distância polegar-médio neste toque
        self._ring_path: deque[tuple[float, _Vec]] = deque(maxlen=30)
        self._gate: tuple[_Vec, float] | None = None  # cursor preso: onde, até quando
        self._click: tuple[float, _Vec] | None = None
        self._corner_t: float | None = None
        self._scroller: Scroller | None = None
        self._scroll_ok_t = self._scrolled_t = -math.inf
        self._return: tuple[_Vec, _Vec, float] | None = None  # onde, curso, quando
        # Peteleco em curso: desde quando, de onde a mão e o cursor saíram
        self._stroke: tuple[float, _Vec, _Vec] | None = None
        self._stroke_peak = 0.0
        self._fine = Latch(0.20, 0.10)
        self._fine_t = -math.inf
        self._flick_t = -math.inf
        self._walk: _Walk | None = None
        self._flicked = False  # o _return em curso veio de um peteleco

    def _reframe(self, out: list[Command]) -> None:
        """O celular girou: a altura da imagem, unidade de tudo aqui, mudou de tamanho."""
        if not self._active:
            self._clear()
            return
        if self._mode is not Mode.POINTING:
            out.append(ReleaseAll())
            self._mode = Mode.POINTING
        self._rest()

    def _rest(self) -> None:
        """Recomeça a ler a mão de onde ela estiver, sem mexer o cursor nem agarrar nada."""
        self._pointer.detach()
        self._forget()
        self._fist_ready = False

    def _deactivate(self) -> list[Command]:
        out: list[Command] = [ReleaseAll()] if self._active else []
        if self._active:
            self.start = self._xy()
            self._released_t = self._t
        self._clear()
        return out

    def _expire(self, t: float) -> list[Command]:
        if self._mode is Mode.IDLE or t - self._seen_t <= self.config.lost_seconds:
            return []
        dropped = self._last is not None and self._last[1] > DROP_FROM
        lost = None
        if self._active and self._last is not None and not dropped:
            lost = (self._seen_t, self._last, self._scale)
        out = (self._undo_drop() if dropped else []) + self._deactivate()
        self._lost = lost
        return out

    def _came_back(self, frame: HandFrame, out: list[Command]) -> bool:
        """Retoma o controle de quem sumiu por um instante, sem ter baixado a mão."""
        if self._lost is None or self._active:
            return False
        lost_t, (x, y), scale = self._lost
        if frame.t - lost_t > RETURN_WITHIN:
            self._lost = None
            return False
        if len(frame.hands) != 1:
            return False
        hand = frame.hands[0]
        if self.config.control_side not in ("any", hand.side):
            return False
        f = ft.extract(hand, self._aspect)
        if f is None:
            return False
        away = math.hypot(f.anchor[0] * self._aspect - x, f.anchor[1] - y) / scale
        half = (self.config.pinch_open + self.config.pinch_closed) / 2
        ready = f.openness > RETURN_OPENNESS and f.upright > HANG and f.pinch_index > half
        if away > RETURN_REACH or not ready:
            return False
        self._clear()
        self._active = True
        self._mode = Mode.POINTING
        self._side = hand.side
        self._fist_ready = False  # quem volta de punho fechado não agarra nada
        self._track(hand, f)
        out.append(MoveTo(*self._xy()))
        return True

    @property
    def reading(self) -> tuple[np.ndarray, float, float]:
        """Caminho da mão em metros, velocidade em m/s e quanto uma pinça já se fecha (0..1)."""
        return self._motion.pos, self._motion.speed, self._index.score

    def jump(self, x: float, y: float) -> None:
        """Quem integra levou o cursor a outro ponto; o movimento segue de lá."""
        self.start = (x, y)
        self._pointer.jump(np.clip(np.array((x, y), dtype=float), 0.0, 1.0))
        if self._active and self._motion.trail:
            self._pointer.hold(self._motion.pos, self._t)

    def adopt(self, frames: Sequence[HandFrame]) -> EngineOutput:
        """O controle passa para outra mão, sem repetir a palma e sem mexer o cursor.

        ``frames``: os últimos instantes, só com a mão nova. Uma pinça só é reconhecida por
        quem viu os dedos se fecharem, e ela pode ter começado antes da troca.
        """
        held = self._mode not in (Mode.IDLE, Mode.ARMING, Mode.POINTING)
        found = next(
            ((i, h, f) for i, frame in enumerate(frames) for h in frame.hands
             if (f := ft.extract(h, frame.aspect)) is not None),
            None,
        )  # fmt: skip
        if not self._active or found is None:
            return EngineOutput(self._state())
        first, hand, f = found
        now = self._t
        self.start = self._xy()
        self._clear()
        self._active, self._mode, self._side = True, Mode.POINTING, hand.side
        self._fist_ready = False
        self._t, self._aspect = frames[first].t, frames[first].aspect
        self._track(hand, f)
        out: list[Command] = [ReleaseAll()] if held else []
        for frame in frames[first + 1 :]:
            out += self.process(frame).commands
        self._t = max(self._t, now)
        return EngineOutput(self._state(), tuple(out))

    def _undo_drop(self) -> list[Command]:
        """Baixar a mão é a embreagem do cursor: a descida em si não deve arrastá-lo."""
        trail = self._motion.trail
        if self._mode is not Mode.POINTING or len(trail) < 2:
            return []
        t1, _, y1 = trail[-1]
        top = min(p[2] for p in trail)
        t0 = max(p[0] for p in trail if p[2] <= top + max(0.01 * (y1 - top), 0.003))
        if y1 - top < DROP_TRAVEL or (y1 - top) / max(t1 - t0, 1e-3) < DROP_SPEED:
            return []
        self._pointer.rewind(t0)
        return [MoveTo(*self._xy())]

    def _state(self) -> EngineState:
        if self._mode is Mode.IDLE:
            return EngineState()
        fine = self._mode is Mode.POINTING and self._is_fine(self._t)
        step = self._mode is Mode.POINTING and self._stepping(self._t)
        return EngineState(self._mode, self._xy(), self._progress, self._pinch, fine, step)

    def _is_fine(self, t: float) -> bool:
        return self._fine.state or t - self._fine_t < FINE_LINGER

    @property
    def hand(self) -> tuple[float, float, float] | None:
        """Centro da mão que controla, em alturas de imagem, e quantas alturas há num metro."""
        return (*self._last, self._scale) if self._active and self._last is not None else None

    @property
    def moving(self) -> bool:
        return self._active and self._motion.speed > 0.12

    @property
    def travelled(self) -> tuple[float, float]:
        """Posição filtrada da mão, em metros, de uma origem qualquer."""
        x, y = self._motion.pos
        return float(x), float(y)

    def _xy(self) -> tuple[float, float]:
        x, y = self._pointer.xy
        return float(x), float(y)

    # --- Qual mão ---

    def _pick(self, frame: HandFrame) -> HandFeatures | None:
        aspect = frame.aspect
        seen = [(h, f) for h in frame.hands if (f := ft.extract(h, aspect)) is not None]
        if self._mode is Mode.IDLE:
            return self._pick_new(seen)
        if self._last is None:  # logo após girar o celular não há posição anterior
            if not seen:
                return None
            hand, f = max(seen, key=lambda p: (p[0].side == self._side, p[0].score))
            self._track(hand, f)
            return f
        x0, y0 = self._last
        reach = min(FOLLOW_BASE + FOLLOW_SPEED * (frame.t - self._seen_t), FOLLOW_MAX)
        best = None
        for hand, f in seen:
            d = math.hypot(f.anchor[0] * aspect - x0, f.anchor[1] - y0) / self._scale
            if len(seen) > 1 and hand.side != self._side:
                d *= OTHER_SIDE_PENALTY
            if d < reach:
                best, reach = (hand, f), d
        if best is None:
            return None
        # Um quadro implausível é descartado; se o seguinte confirmar, o rastreador se
        # corrigiu: segue dali, sem transformar o salto em movimento.
        jumped = self._jumped(best[1])
        if jumped and not self._suspect:
            self._suspect = True
            return None
        self._suspect = False
        self._track(*best, still=jumped)
        return best[1]

    def _jumped(self, f: HandFeatures) -> bool:
        trail = self._motion.trail
        dt = self._t - trail[-1][0]
        vx = vy = 0.0
        if len(trail) > 1:
            (t0, x0, y0), (t1, x1, y1) = trail[-2], trail[-1]
            vx, vy = (x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)
        dx, dy = self._step_of(f)
        limit = (GLITCH_BASE + GLITCH_ACCEL * dt * dt) * self._zoom
        return math.hypot(dx - vx * dt, dy - vy * dt) > limit

    def _step_of(self, f: HandFeatures) -> tuple[float, float]:
        """Deslocamento desde o último quadro, em metros.

        Para quem se move pouco, cada metro vale mais: cursor, petelecos, anel e arraste
        passam a pedir menos da mão, todos na mesma proporção.
        """
        x, y = self._last
        unit = self._scale / self._zoom
        return (f.anchor[0] * self._aspect - x) / unit, (f.anchor[1] - y) / unit

    def _pick_new(self, seen: list[tuple[Hand, HandFeatures]]) -> HandFeatures | None:
        wanted = self.config.control_side
        palms = [
            (h, f)
            for h, f in seen
            if wanted in ("any", h.side)
            and ft.is_palm(f, held=False, ease=self.config.ease)
            and f.anchor[1] < OUT_Y - 0.03
        ]
        if not palms:
            return None
        hand, f = max(palms, key=lambda p: p[0].score)
        self._side = hand.side
        self._track(hand, f)
        return f

    def _track(self, hand: Hand, f: HandFeatures, still: bool = False) -> None:
        self._seen_t = self._t
        self._votes += 1 if hand.side == self._side else -1
        if self._last is None:
            self._scale = f.scale
            self._last = (f.anchor[0] * self._aspect, f.anchor[1])
        # A escala oscila com a pose; suavizada, não vira velocidade falsa.
        self._scale += 0.2 * (f.scale - self._scale)
        self._twist.update(hand, self._t)
        step = np.zeros(2) if still else np.array(self._step_of(f))
        if still:
            self._jump_t = self._t
        self._last = (f.anchor[0] * self._aspect, f.anchor[1])
        self._motion.update(step, self._t, self._smoothing)

    @property
    def _zoom(self) -> float:
        return 1.0 / min(max(self.config.reach, 0.3), 1.0)

    @property
    def _steady(self) -> float:
        """Mover menos aumenta também o tremor: parte da firmeza vem junto."""
        return min(max(self.config.steady, 0.0) + 0.25 * (self._zoom - 1.0), 1.0)

    @property
    def _loose(self) -> float:
        """Folga extra de quem treme, nos limiares de arrastar."""
        return 1.0 + 1.2 * self._steady

    @property
    def _smoothing(self) -> float:
        return min(max(self.config.smoothing, 0.0), 1.0) + 0.45 * self._steady

    # --- Ativação ---

    def _arm(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        if self._mode is Mode.IDLE:
            self._mode = Mode.ARMING
            self._arm_t = self._palm_t = t
        speed = self._motion.average_speed()
        calm = (speed < ARM_MAX_SPEED * self._zoom or math.isinf(speed)) and t - self._jump_t > 0.2
        palm = ft.is_palm(f, held=True, ease=self.config.ease) and calm and f.anchor[1] < OUT_Y
        if palm:
            self._palm_t = t
        elif t - self._palm_t > ARM_GRACE:
            self._clear()
            return
        self._pointer.jump(np.clip(np.array(self.start, dtype=float), 0.0, 1.0))
        seconds = self.config.arm_seconds
        if t - self._released_t < REARM_WINDOW:
            seconds *= REARM_FACTOR
        self._progress = min((t - self._arm_t) / max(seconds, 1e-3), 1.0)
        # O rótulo oscila: vale o da maioria dos quadros, não o do primeiro.
        if self._progress >= 1.0 and self._votes < 0:
            self._clear()
        elif palm and self._progress >= 1.0 and len(self._motion.trail) > 2:
            self._active = True
            self._mode = Mode.POINTING
            self._progress = 0.0
            out.append(MoveTo(*self._xy()))

    # --- Controle ---

    def _step(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        if self._is_down(f, t):
            out.extend(self._undo_drop() + self._deactivate())
            return
        self._read_pose(f, t)
        if self._mode is Mode.PINCHING:
            self._step_pinch(f, t, out)
        elif self._mode in (Mode.GRABBING, Mode.CLOSING):
            self._step_grab(f, t, out)
        elif self._mode is Mode.SCROLLING:
            self._step_scroll(f, t, out)
        elif self._mode is Mode.CHOOSING:
            self._step_ring(f, t, out)
        else:
            self._step_point(f, t, out)
        if self._mode is Mode.PINCHING:
            self._pinch = 1.0
        elif self._mode is Mode.POINTING and f.openness > ft.PINCH_MIN_OPENNESS:
            self._pinch = _ramp(self._index.score, 0.15, 1.0)
        else:
            self._pinch = 0.0

    def _is_down(self, f: HandFeatures, t: float) -> bool:
        grabbing = self._mode in (Mode.GRABBING, Mode.CLOSING)
        self._out_t = _since(self._out_t, f.anchor[1] > OUT_Y, t)
        hanging = f.upright < HANG - HANG_EASED * self.config.ease
        self._hang_t = _since(self._hang_t, hanging and not grabbing, t)
        # Lançar para baixo sai da imagem de propósito; daí a tolerância maior.
        limit = OUT_SECONDS_GRAB if grabbing else OUT_SECONDS
        return (self._out_t is not None and t - self._out_t >= limit) or (
            self._hang_t is not None and t - self._hang_t >= HANG_SECONDS
        )

    def _read_pose(self, f: HandFeatures, t: float) -> None:
        self._fingers.append((t, f.fingers, f.openness))
        while self._fingers[0][0] < t - 0.6:
            self._fingers.popleft()
        if f.openness < ft.FIST_ON:
            self._fist_t = t
        if f.openness > ft.FIST_OFF:
            self._fist_ready = True
        if self._must_open and f.openness > 0.6:
            self._must_open = False
            self._clear_pinches(t)
        if self._mode is not Mode.POINTING:
            return
        c = self.config
        rush = _ramp(self._motion.speed, 0.35, 0.80)
        again = self._click is not None and t - self._click[0] < DOUBLE_CLICK_SECONDS
        index, middle, ring, pinky = f.fingers
        self._index.update(
            t,
            f.pinch_index,
            index,
            (middle, ring, pinky),
            c.pinch_open,
            c.pinch_closed,
            rush,
            again,
            c.ease,
        )
        self._middle.update(
            t,
            f.pinch_middle,
            middle,
            (index, ring, pinky),
            c.middle_open,
            c.middle_closed,
            rush,
            False,
            c.ease,
        )

    def _clear_pinches(self, t: float, block: float = 0.0) -> None:
        self._index.clear()
        self._middle.clear()
        self._right.reset()
        self._no_pinch_until = max(self._no_pinch_until, t + block)

    def _projected_openness(self, f: HandFeatures, t: float) -> float:
        t0, _, o0 = next(s for s in self._fingers if s[0] >= t - OPENNESS_WINDOW - 1e-6)
        if len(self._fingers) > 1 and t0 == t:
            t0, _, o0 = self._fingers[-2]
        if t - t0 < 1e-3:
            return f.openness
        rate = (f.openness - o0) / (t - t0) + CLOSING_NOISE
        return f.openness + min(rate, 0.0) * FIST_LOOKAHEAD

    def _step_point(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        if self.config.fine:
            edge = FINE_OFF if self._fine.state else FINE_ON
            calm = self._motion.speed < FINE_SPEED * (1.6 if self._fine.state else 1.0)
            self._fine.update(t, f.side < edge and f.fingers[0] > FINE_FINGER and calm)
            if self._fine.state:
                self._fine_t = t
            elif not calm:
                self._fine_t = -math.inf  # saiu andando: a velocidade normal volta na hora
        if self._stepping(t):
            if self._steps(t, out):
                return
        else:
            self._walk = None
            self._follow(t)
            if self._flicks(t, out):
                return
        if self._must_open:
            self._emit_move(out)
            return
        # Fechando o punho o polegar também passa pelo indicador: sem contato firme, o
        # clique só vale se a mão não vai continuar fechando.
        firm = min(f.pinch_index, f.pinch_middle) < FIRM
        least = ft.PINCH_MIN_OPENNESS if firm else LOOSE_OPENNESS
        solid = t >= self._no_pinch_until and self._projected_openness(f, t) > least
        middle = solid and self._middle_pinch(f)
        # Com o médio dobrado, o polegar descansa sobre ele e nada disso quer dizer "direito".
        near = f.pinch_middle + MIDDLE_NEARER < f.pinch_index and f.fingers[1] > ft.MIDDLE_FREE
        if near and self._middle.score >= MIDDLE_SCORE:
            self._middle_t = t  # mesmo sem valer o direito, ao soltar não pode virar esquerdo
        left = solid and self._index.closed and not near and t - self._middle_t > MIDDLE_BLOCK
        right = self._right.update(t, middle, 0.015 if self._beckons() else None)
        if (left or right) and self._motion.speed > PASSING:
            self._clear_pinches(t)
            left = right = False

        # Repetindo a rolagem os dedos já chegam correndo; apontando depressa, não.
        fast = self._motion.speed > SCROLL_FAST and t - self._scrolled_t > SCROLL_AGAIN
        since = self._scrolling.since
        if self._fist.update(t, self._fist_ready and ft.is_fist(f, held=False)):
            self._pointer.rewind(self._closing_since(t))
            self._begin_hold()
            self._mode = Mode.GRABBING
            self._corner_t = None
            self._fist_ready = False
            out.append(GrabStart(*self._xy()))
        elif left:
            self._begin_press(f, t, out)
        elif right:
            self._aim_back(self._middle.onset)
            self._begin_hold()
            self._mode = Mode.CHOOSING
            self._press = Press(f.pinch_middle, self._middle.peak)
            self._press_t = t
            self._ring_at = None
            self._turned = self._twist.angle
            self._closest = f.pinch_middle
        elif self._scrolling.update(
            t, ft.is_scroll(f, held=False), SCROLL_FAST_SECONDS if fast else None
        ):
            self._pointer.rewind(since)
            self._mode = Mode.SCROLLING
            self._scroller = Scroller(self._motion)
            out += (MoveTo(*self._xy()), ScrollStart())
        else:
            self._emit_move(out)
            return
        if self._mode is not Mode.POINTING:
            self._latch_mode()

    def _aim_back(self, onset: float) -> None:
        """Volta o cursor para onde se mirava quando os dedos começaram a fechar."""
        gap = self._pointer.xy - self._pointer.at(onset)
        if math.hypot(gap[0] * self.screen_aspect, gap[1]) <= REWIND:
            self._pointer.rewind(onset)

    def _middle_pinch(self, f: HandFeatures) -> bool:
        # Apontando, o polegar descansa sobre o médio dobrado: só vale o médio que estava
        # esticado e desceu até o polegar, com o indicador longe.
        return (
            self._middle.score >= (MIDDLE_SCORE if self._beckons() else 1.0)
            and f.pinch_index > f.pinch_middle + 0.18
            and f.fingers[1] > ft.MIDDLE_FREE
            and max(s[1][1] for s in self._fingers) > 0.6
        )

    def _beckons(self) -> bool:
        """Só o médio desce até o polegar. Dobrar anelar e mínimo junto, ou erguer o médio, é
        mudar de pose: também aproxima os dois, e aí a exigência é maior."""
        middle = [fingers[1] for _, fingers, _ in self._fingers]
        rest = [(fingers[2] + fingers[3]) / 2 for _, fingers, _ in self._fingers]
        return max(middle) - middle[-1] > BECKON and max(rest) - rest[-1] < FOLDING

    def _closing_since(self, t: float) -> float:
        high = max(s[2] for s in self._fingers)
        floor = high - 0.15 * (high - self._fingers[-1][2])
        return max((s[0] for s in self._fingers if s[2] >= floor), default=t)

    def _latch_mode(self) -> None:
        """Confirmações pela metade não atravessam a troca de modo."""
        self._fist.reset(self._mode is Mode.GRABBING)
        self._scrolling.reset(self._mode is Mode.SCROLLING)
        self._right.reset()
        self._release.reset()

    def _to_pointing(self, t: float) -> None:
        self._mode = Mode.POINTING
        self._progress = 0.0
        self._latch_mode()
        self._press = None
        self._scroller = None
        self._clear_pinches(t)
        self._pointer.hold(self._motion.pos, t)

    # --- Cursor ---

    def _follow(self, t: float) -> None:
        """Apontando: segue a mão, salvo logo depois de um clique ou na volta da rolagem."""
        pos = self._motion.pos
        if self._gate is not None:
            where, until = self._gate
            if t >= until or _dist(pos, where) > AFTER_CLICK * self._loose:
                self._gate = None
        if self._return is not None and not self._is_returning(t):
            self._return = None
        if self._gate is not None or self._return is not None:
            self._pointer.hold(pos, t)
            return
        closing = _ramp(self._index.score, 0.45, 0.95) if t >= self._no_pinch_until else 0.0
        closing *= 1.0 - _ramp(self._motion.speed, 0.5 * PINCH_FREEZE_SPEED, PINCH_FREEZE_SPEED)
        # Saltando de foco em foco, essa mesma pose chama o cursor: ele precisa andar
        fine = FINE_GAIN if self._is_fine(t) and not self._hops else 1.0
        self._advance(t, fine * (1.0 - 0.8 * closing))

    def _advance(self, t: float, factor: float = 1.0) -> None:
        speed = max(self.config.pointer_speed, 0.0) * factor
        if self.anchored:
            speed = 0.0
        aspect = max(self.screen_aspect, 0.1)
        direct = self.config.move in ("hand", "focus")
        self._pointer.follow(self._motion, t, speed, aspect, self._smoothing, self._steady, direct)

    @property
    def _hops(self) -> bool:
        return self.can_step and self.config.move == "focus" and not self.anchored

    def _stepping(self, t: float) -> bool:
        return self._hops and not self._is_fine(t)

    def _steps(self, t: float, out: list[Command]) -> bool:
        """O foco anda por direções, não por distância: a mão quase não sai do lugar."""
        pos, speed = self._motion.pos, self._motion.speed
        self._pointer.hold(pos, t)
        if self._gate is not None and t >= self._gate[1]:
            self._gate = None
        walk = self._walk
        closing = self._index.score > FLICK_PINCH or self._middle.closed
        if walk is None or closing or self._gate is not None or self._must_open:
            self._walk = _Walk(pos, t)
            return False
        dt, walk.t = t - walk.t, t
        away = pos - walk.home
        far = _dist(away, np.zeros(2))
        step = STEP * self._loose
        if walk.way is None:
            if far <= step:
                if speed < STEP_REST:
                    walk.home = walk.home + away * (1.0 - math.exp(-dt / STEP_DRIFT))
                return False
            return self._set_off(walk, away / far, t, out)
        along = float(away @ walk.way)
        if along < 0.5 * step:
            walk.way = None  # voltou ao repouso
            if far > step:
                walk.home = pos - away / far * step * 0.9
            return False
        if walk.thrown:
            # Quem lança costuma recolher a mão logo depois; só ficando por ali muda o repouso
            if speed > STEP_REST:
                walk.next = t + STEP_SETTLE
            elif t >= walk.next:
                self._walk = _Walk(pos, t)
            return False
        walk.peak = max(walk.peak, speed)
        if along > STEP_LONG and t - walk.since < STEP_THROW:
            if speed > 0.5 * walk.peak:
                return False  # ainda vai: o destino só se sabe quando a mão freia
            walk.thrown, walk.next = True, t + STEP_SETTLE
            self._hop(walk.start, away, out)
            return True
        if far > STEP_LEASH:
            walk.home = pos - away / far * STEP_LEASH
        if _dist(away, walk.way * along) > STEP_ASIDE * along:
            walk.home = pos - away / far * step
            return self._set_off(walk, away / far, t, out)
        if t < walk.next:
            return False
        hurry = _ramp(along, step, STEP_LEASH)
        walk.next = t + STEP_SLOW + (STEP_QUICK - STEP_SLOW) * hurry
        self._hop(self._pointer.xy, walk.way * STEP_STROKE, out)
        return True

    def _set_off(self, walk: _Walk, way: _Vec, t: float, out: list[Command]) -> bool:
        walk.way, walk.since, walk.next = way, t, t + STEP_HOLD
        walk.peak, walk.thrown, walk.start = self._motion.speed, False, self._pointer.xy.copy()
        self._hop(walk.start, way * STEP_STROKE, out)
        return True

    def _hop(self, start: _Vec, stroke: _Vec, out: list[Command]) -> None:
        aspect = max(self.screen_aspect, 0.1)
        end = np.clip(start + stroke * (aspect / BOX) / (aspect, 1.0), 0.0, 1.0)
        out.append(Flick(*(float(v) for v in (*start, *stroke, *end))))

    def _is_returning(self, t: float) -> bool:
        """A mão volta ao começo do curso para rolar de novo; o cursor não vai junto."""
        where, stroke, since = self._return
        length = _dist(stroke, np.zeros(2))
        if t - since > RETURN_SECONDS or length < 0.01:
            return False
        # Depois de um peteleco, voltar devagar é corrigir a mira, não recolher a mão
        if self._flicked and t - since > RECOIL and self._motion.speed < RECOIL_SPEED:
            return False
        moved = self._motion.pos - where
        way = stroke / length
        along = float(moved @ way)
        aside = abs(float(moved[0] * way[1] - moved[1] * way[0]))
        if along > RETURN_AWAY or along < -length - 0.03 or aside > max(0.03, 0.5 * -along):
            return False
        return not (t - since > 0.3 and self._motion.average_speed(RETURN_REST) < 0.04)

    def _flicks(self, t: float, out: list[Command]) -> bool:
        """Arrancada curta que freou: onde ela aponta importa mais que onde o cursor parou.

        O cursor segue a mão o tempo todo, então um movimento longo não sente diferença.
        """
        if self.anchored or not (self.can_flick and self.config.flick) or self._is_fine(t):
            self._stroke = None
            return False
        speed = self._motion.average_speed(FLICK_WINDOW)  # a filtrada atrasa demais
        speed = 0.0 if speed == math.inf else speed
        if self._stroke is None:
            since = t - FLICK_LEAD
            before = float(np.linalg.norm(self._motion.velocity(since)))
            ready = self._return is None and t - self._flick_t > FLICK_AGAIN
            if speed >= FLICK_ON * self.config.flick_need and before < FLICK_REST and ready:
                origin = next(np.array(p[1:]) for p in self._motion.trail if p[0] >= since - 1e-6)
                self._stroke, self._stroke_peak = (t, origin, self._pointer.at(since)), speed
            return False
        since, origin, cursor = self._stroke
        self._stroke_peak = max(self._stroke_peak, speed)
        stroke = self._motion.raw - origin
        length = _dist(stroke, np.zeros(2))
        if t - since > FLICK_SECONDS or length > FLICK_LONGEST:
            if speed < FLICK_ON:
                self._stroke = None  # acabou um movimento longo; o próximo pode ser peteleco
            return False
        if speed > FLICK_END * self._stroke_peak:
            return False
        self._stroke = None
        if length < FLICK_SHORTEST or self._index.score > FLICK_PINCH:
            return False
        end = self._pointer.xy
        values = (*cursor, *stroke, *end)
        out.append(Flick(*(float(v) for v in values)))
        self._pointer.hold(self._motion.pos, t)
        self._return, self._flicked = (self._motion.pos, stroke, t), True
        self._flick_t = t
        return True

    def _hold_cursor(self, t: float) -> None:
        """Abrir os dedos treme a mão, e o segundo toque de um duplo clique vem logo."""
        self._gate = (self._motion.pos, t + AFTER_CLICK_SECONDS)
        self._pointer.hold(self._motion.pos, t)

    def _emit_move(self, out: list[Command]) -> None:
        out.append(MoveTo(*self._xy()))

    def _begin_hold(self) -> None:
        self._hold_ref = self._motion.pos
        self._moved = self._beyond = False
        self._gate = self._return = None

    def _drag(self, t: float, threshold: float) -> bool:
        """Move o cursor depois de vencer o limiar; o percurso até ali é descartado."""
        if not self._moved:
            before = self._beyond
            self._beyond = _dist(self._motion.pos, self._hold_ref) >= threshold
            self._pointer.hold(self._motion.pos, t)
            if before and self._beyond:  # dois quadros: um ponto ruim não arrasta
                self._moved = True
            return False
        self._advance(t)
        return True

    # --- Pinça ---

    def _begin_press(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        self._aim_back(self._index.onset)
        if self._click is not None:
            # O Windows só reconhece o duplo clique a poucos pixels do primeiro.
            at, where = self._click
            near = _dist(where, self._pointer.xy) < DOUBLE_CLICK_RADIUS
            if near and t - at < DOUBLE_CLICK_SECONDS:
                self._pointer.jump(where)
        self._begin_hold()
        self._mode = Mode.PINCHING
        self._press = Press(f.pinch_index, self._index.peak)
        self._press_t = t
        out.append(ButtonDown(*self._xy()))

    def _step_pinch(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        opening = self._press.released(f.pinch_index, self._moved)
        if self._release.update(t, opening, DRAG_RELEASE_SECONDS if self._moved else None):
            if self._moved:
                before = self._pointer.at(self._release_t - 0.05)
                if _dist(before, self._pointer.xy) < UP_REWIND:
                    self._pointer.jump(before)
            self._click = None if self._moved else (t, self._pointer.xy)
            self.last_press = None if self._moved else self._press.depth
            out.append(ButtonUp(*self._xy()))
            self._to_pointing(t)
            self._hold_cursor(t)
            return
        # Abrindo os dedos o alvo treme; o botão deve subir onde a mão parou.
        if self._release.pending:
            self._release_t = self._release.since
            self._pointer.hold(self._motion.pos, t)
            return
        early = t - self._press_t < EARLY_SECONDS
        if self._drag(t, (DRAG_EARLY if early else DRAG_START) * self._loose):
            self._emit_move(out)

    # --- Botão direito e anel ---

    def _step_ring(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        """O cursor fica parado o tempo todo: a mão escolhe uma direção, não um lugar."""
        self._pointer.hold(self._motion.pos, t)
        opened = self._ring_at is not None
        if not opened and self._fist.update(t, self._fist_ready and ft.is_fist(f, held=False)):
            self._to_pointing(t)  # era o começo de um punho, não um clique
            return
        released = self._press.released(f.pinch_middle, opened)
        self._closest = min(self._closest, f.pinch_middle)
        if not opened:
            released = released or f.pinch_middle > self._closest + TAP_OPENS
        if self._release.update(t, released):
            if opened:
                out.append(RingEnd(*self._ring_moved(self._release_t)))
            else:
                x, y = self._xy()
                out += (ButtonDown(x, y, "right"), ButtonUp(x, y, "right"))
            self._to_pointing(t)
            self._clear_pinches(t, 0.3)
            self._hold_cursor(t)
            return
        if self._release.pending:  # abrindo os dedos, a mão treme
            self._release_t = self._release.since
            return
        self._release_t = t
        held = t - self._press_t
        wait = RING_SECONDS * self.config.ring_need
        self._progress = min(held / wait, 1.0)
        turn = self._twist.angle - self._turned
        far = _dist(self._motion.pos, self._hold_ref) >= RING_TRAVEL
        if opened:
            out.append(RingMove(*self._ring_moved(t), turn))
        elif held >= wait or far or abs(turn) >= RING_TURN:
            # Quem já sabe para onde vai não espera: o percurso feito até aqui conta
            self._ring_at = self._hold_ref
            if held >= wait:
                self._ring_at = self._motion.pos
            out.append(RingStart(*self._xy()))
            out.append(RingMove(*self._ring_moved(t), turn))

    def _ring_moved(self, t: float) -> tuple[float, float]:
        pos = self._motion.pos
        if t < self._t:  # onde a mão estava quando os dedos começaram a abrir
            pos = next((p for when, p in reversed(self._ring_path) if when <= t + 1e-6), pos)
        self._ring_path.append((self._t, self._motion.pos))
        dx, dy = pos - self._ring_at
        return float(dx), float(dy)

    # --- Agarrar ---

    def _step_grab(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        if self._fist.update(t, f.openness < ft.FIST_OFF):
            throw = None if self._mode is Mode.CLOSING else self._throw()
            out.append(GrabEnd(*self._xy(), throw))
            self._to_pointing(t)
            self._hold_cursor(t)
            return
        if self._fist.pending:
            self._pointer.hold(self._motion.pos, t)
            return
        if self._drag(t, GRAB_MOVE_START * self._loose):
            out.append(GrabMove(*self._xy()))
        self._check_corner(t, out)
        if self._must_open:
            self._to_pointing(t)

    def _check_corner(self, t: float, out: list[Command]) -> None:
        inside = self._corner_t is not None
        x, y = self._xy()
        margin, limit = (CORNER_OUT, CORNER_MOVING) if inside else (CORNER_IN, CORNER_STILL)
        if max(1.0 - x, y) > margin or self._motion.average_speed() > limit:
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
        points = [p for p in self._motion.trail if p[0] >= opening - THROW_BEFORE - 1e-6]
        best, best_speed = None, THROW_SPEED
        for i, (t0, x0, y0) in enumerate(points):
            for j in range(i + 2, len(points)):
                t1, x1, y1 = points[j]
                if t1 - t0 < THROW_SPAN - 1e-6:
                    continue
                dx, dy = x1 - x0, y1 - y0
                travel = math.hypot(dx, dy)
                biggest = max(
                    math.dist(a[1:], b[1:])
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

    def _step_scroll(self, f: HandFeatures, t: float, out: list[Command]) -> None:
        self._pointer.hold(self._motion.pos, t)
        factor = max(self.config.scroll_speed, 0.0)
        if self._scrolling.update(t, ft.is_scroll(f, held=True)):
            out += self._scroller.finish(self._scroll_ok_t, factor)
            self._return, self._flicked = (self._motion.pos, self._scroller.stroke, t), False
            self._scrolled_t = t
            self._to_pointing(t)
            self._clear_pinches(t, AFTER_SCROLL)
        elif not self._scrolling.pending:  # dedos se separando não rolam a página
            self._scroll_ok_t = t
            out += self._scroller.update(t, factor)


def _dist(a: _Vec, b: _Vec) -> float:
    return float(np.linalg.norm(a - b))


def _since(start: float | None, on: bool, t: float) -> float | None:
    if not on:
        return None
    return t if start is None else start


def _ramp(value: float, start: float, end: float) -> float:
    """0 em ``start``, 1 em ``end``, suave nas pontas."""
    x = min(max((value - start) / (end - start), 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)
