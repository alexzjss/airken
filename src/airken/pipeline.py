"""Liga câmera, visão, gestos e desktop em uma única thread de baixa latência.

A interface não recebe eventos: ela consulta ``snapshot()`` no próprio ritmo. Assim uma
interface lenta nunca forma fila nem atrasa o cursor.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Literal, Protocol

import numpy as np

from airken import eyes
from airken.aim import Aim, Click, Wink, aside
from airken.around import NAMES, Around, Glance
from airken.big import BigGestures, BigOutput, HeadPointer, People
from airken.big.arms import Sweep, Throw
from airken.big.gaze import Gaze
from airken.big.grip import Grip
from airken.big.hands import look, raised
from airken.big.pair import Pair, PairOutput
from airken.big.steer import Steer, Steering
from airken.config import BigConfig, ComfortConfig, EyesConfig, GestureConfig
from airken.context import ContextMapper
from airken.gestures.answer import Nod, Thumb
from airken.gestures.comfort import ComfortTest
from airken.gestures.desk import Desk
from airken.gestures.engine import GestureEngine
from airken.gestures.habit import Habit
from airken.gestures.poses import Poses
from airken.gestures.support import Support
from airken.gestures.talk import Talk
from airken.gestures.training import TrainingSession, TrainingStatus
from airken.hints import Hints
from airken.mine import Mine
from airken.offers import Offers
from airken.session import SessionRecorder
from airken.slips import Slips
from airken.stage import Stage, fingers
from airken.stage.menus import palm_menu
from airken.stage.reach import Reach
from airken.types import (
    Action,
    BodyFrame,
    ButtonDown,
    ButtonUp,
    Command,
    Context,
    Desktop,
    EngineOutput,
    EngineState,
    Flick,
    Frame,
    FrameSlot,
    GrabEnd,
    GrabStart,
    Hand,
    HandFrame,
    Mode,
    MoveTo,
    Option,
    PipelineStats,
    ReleaseAll,
    Scene,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
    StageView,
    Target,
)
from airken.undo import Undo
from airken.usage import Usage
from airken.vision.stats import RollingStats
from airken.zones import LABELS as ZONE_LABELS
from airken.zones import ZONES

log = logging.getLogger(__name__)

IDLE_TICK = 0.03
STALL_SECONDS = 0.8
ASPECT_CHANGE = 0.05
BODY_MAX_AGE = 1.0  # s
# O que a palma parada anuncia; num campo de texto ela dita
DICTATION_LABELS = {"Tocar/pausar": "Ditado", "Segure para tocar ou pausar": "Segure para ditar"}
GLANCE = (45.0, 32.0)  # graus de rosto que cobrem a tela, na horizontal e na vertical
GLANCE_FAR = 0.3
SWEEP_LABELS = {
    (Scene.BROWSER, "Próxima janela"): "Próxima aba",
    (Scene.BROWSER, "Janela anterior"): "Aba anterior",
    (Scene.VIDEO, "Próxima janela"): "Avançar",
    (Scene.VIDEO, "Janela anterior"): "Voltar",
    (Scene.PHOTOS, "Próxima janela"): "Próxima foto",
    (Scene.PHOTOS, "Janela anterior"): "Foto anterior",
}
TYPED, YIELD = 1.0, 1.5  # s desde o nosso último envio, para saber que foi a pessoa; s cedidos
CARRY = 0.25  # alturas de tela que o olhar anda até a mão fechada estar levando a janela
SHOWN_AFTER = 0.35  # s de punho até mostrar para onde a janela vai
RISEN = 0.07  # m; subindo assim, abrir a mão é lançar
WATCHING, ENGAGED = 1.0, 1.0  # s desde a última leitura do olhar e desde o controle ativo
LIMB_AGAIN = 0.6  # s entre um gesto grande e outro
PAIR_TAIL = 1.2  # s em que uma das duas mãos, sozinha, ainda é o resto daquele gesto
LIMBS = {
    "up": ("maximize", "Tela cheia"),
    "down": ("minimize", "Minimizada"),
    "both-left": ("left", "Metade esquerda"),
    "both-right": ("right", "Metade direita"),
}
ASIDE = (Action.NEXT_WINDOW, Action.PREV_WINDOW)
UNAIMED, NEAR = 2.0, 0.05  # s e telas entre erguer a mão e fechá-la
SEEK_TRAVEL = 0.05  # m de varredura por passo num vídeo
FORM_SECONDS = 60.0  # s em que um botão em foco ainda é o fim do formulário
THUMB_LABELS = {
    ("", "yes"): "Segure: sim",
    ("", "no"): "Segure: não",
    ("edit", "yes"): "Segure: próximo campo",
    ("edit", "no"): "Segure: campo anterior",
    ("button", "yes"): "Segure: apertar o botão",
    ("button", "no"): "Segure: campo anterior",
}
OUTSIDE = 0.2
SIDE_SECONDS, SIDE_AGAIN = 0.25, 1.2  # s de rosto virado com a palma; s depois de agir
GOING_BACK = 2.5  # s em que o movimento contrário é só a mão voltando
OPEN_SECONDS = 0.6  # de palma aberta antes de empurrar ou puxar; nas gravações, puxar nunca enganou
FACE_TURN, FACE_STILL, FACE_SECONDS = 9.0, 4.0, 0.30  # graus desde a última vez; graus; s parado
TAPS = ("tap_index", "tap_middle", "tap_ring", "tap_pinky")
LOOK_PAUSE, LOOK_WAIT = 0.35, 1.5  # s sem tecla para mudar o foco; s que o olhar espera por isso
REST_AFTER, REST_PERIOD = 6.0, 0.075  # s sem mão até descansar; s entre olhadas descansando
MANY_HANDS = 4  # as de duas pessoas
TYPING_PAUSE = 0.6  # s sem tecla nem mouse antes de aceitar a mão


# O que a interface mostra sem controle ativo
IDLE_VIEW = {"state": EngineState(), "paused": False, "side": None, "label": "", "hint": ""}


class Tracker(Protocol):
    delegate: str

    def process(self, frame: Frame) -> HandFrame: ...

    def set_num_hands(self, count: int) -> None: ...

    def close(self) -> None: ...


class BodySource(Protocol):
    def submit(self, frame: Frame) -> None: ...

    def latest(self) -> BodyFrame | None: ...


class ContextSource(Protocol):
    def latest(self) -> Context: ...


@dataclass(frozen=True, slots=True, eq=False)
class Snapshot:
    ready: bool = False
    busy: str | None = None
    error: str | None = None
    enabled: bool = False
    state: EngineState = EngineState()
    frame: Frame | None = None
    hands: HandFrame | None = None
    training: TrainingStatus | None = None
    stats: PipelineStats = PipelineStats()
    paused: bool = False  # olhando para fora ou braços cruzados
    side: Literal["left", "right"] | None = None  # para onde o rosto virou
    label: str = ""  # nome do último comando grande
    stage: StageView = StageView()  # menus e encaixes por cima da tela
    hint: str = ""  # dica de gesto que cabe agora
    seen: bool = False  # há mão na imagem
    acting: Hand | None = None  # a que controla, quando há controle
    scene: Scene = Scene.GENERAL
    practice: bool = False  # os gestos vão para o tutorial, não para o Windows


class Practice(Protocol):
    def feed(self, commands: tuple[Command, ...], state: EngineState, t: float) -> None: ...

    def pose(self, name: str) -> None: ...


class SightPractice(Practice, Protocol):
    """Prática do olhar: diz o que há na tela dela e acompanha a mira."""

    sight: bool
    seeing: EyesConfig

    @property
    def items(self) -> Sequence[Target]: ...

    def see(self, aim: Aim, t: float) -> None: ...

    def hit(self, place: tuple[float, float]) -> bool: ...


class Pipeline:
    def __init__(
        self,
        slot: FrameSlot,
        make_tracker: Callable[[Callable[[str], None]], Tracker],
        desktop: Desktop,
        gestures: GestureConfig,
        recorder: SessionRecorder | None = None,
        pointer: Callable[[], tuple[float, float] | None] = lambda: None,
        big: BigConfig | None = None,
        body: BodySource | None = None,
        context: ContextSource | None = None,
        idle_seconds: Callable[[], float] = lambda: math.inf,
        stage: Stage | None = None,
        on_pose: Callable[[str], None] = lambda name: None,
        hints: Hints | None = None,
        habit: Habit | None = None,
        on_look: Callable[[str], None] = lambda side: None,
        mine: Mine | None = None,
        on_rest: Callable[[bool], None] = lambda resting: None,
        economy: Callable[[], bool] = lambda: False,
        comfort: ComfortConfig | None = None,
        usage: Usage | None = None,
        seeing: EyesConfig | None = None,
    ) -> None:
        self._slot = slot
        self._make_tracker = make_tracker
        self._desktop = desktop
        self._engine = GestureEngine(gestures)
        self._config = gestures
        self._recorder = recorder
        self._pointer = pointer
        self._big_config = big or BigConfig(palm=False, head=False, two_hands=False, body=False)
        self._big = BigGestures(self._big_config)
        self._body = body
        self._context = context
        self._mapper = ContextMapper()
        self._idle_seconds = idle_seconds
        self._stage = stage
        self._reach = Reach()
        self._comfort = comfort or ComfortConfig()
        self._head = HeadPointer()
        self.sight: eyes.Sight | None = None
        self.calibrating = False  # os olhos estão sendo medidos: nenhuma imagem é pulada
        self._fixed = eyes.Watch()
        self._seeing = seeing or EyesConfig()
        self._aim, self._grip, self._wink = Aim(self._seeing), Grip(), Wink()
        self._sight_state = EngineState()  # vale também entre um quadro e outro
        self._first_look: np.ndarray | None = None  # medidas de quando a dúvida apareceu
        self._from: tuple | None = None  # onde o punho fechou
        self._wished: list[tuple[str, int]] = []  # cliques e números falados
        self._sent_t = self._typed_t = self._blink_t = -math.inf
        self._sweep, self._throw = Sweep(), Throw()
        # Controle ativo, último gesto grande e último das duas mãos
        self._engaged = self._acted = self._paired = -math.inf
        self._people = People()
        self._own_body: BodyFrame | None = None  # só o de quem manda, se há mais gente
        self._hand_state = EngineState()  # o do motor fino, sem a cabeça por cima
        self._poses = Poses()
        self._on_pose = on_pose
        self._hints = hints
        self._usage = usage
        self._habit = habit
        self._desk = Desk()
        self._support = Support()
        self._undo = Undo()
        self._slips = Slips()
        self._pair = Pair()
        self._thumb, self._nod, self._talk = Thumb(), Nod(), Talk()
        self.offers: Offers | None = None
        self._pushes = Reach()
        self._walked = -math.inf  # quando o polegar andou pelos campos
        self.around: Around | None = None
        self.on_place: Callable[[str, str], None] = lambda side, way: None
        self._aside = Reach()
        self._glimpse = Glance()
        self._side, self._side_t = "", -math.inf
        self._steer = Steer()
        self._steering = ""
        # Há mídia tocando, mesmo com o player atrás de tudo
        self.playing: Callable[[], bool] = lambda: False
        self._came: tuple[float, tuple[float, float]] | None = None  # quando e onde a mão chegou
        self._open_t = math.inf  # desde quando a palma está aberta
        self._pushed = ("", -math.inf)  # o último empurrão ou puxão aceito
        # Rosto na última vez em que levou o foco, o de agora e desde quando está assim
        self._faced: tuple[tuple[float, float], tuple[float, float], float] | None = None
        self._gaze = Gaze()
        self._gaze_t = -math.inf
        self._looked: tuple[str, float] = ("", 0.0)
        self._on_look = on_look
        self._mine = mine or Mine()
        self._on_rest, self._economy = on_rest, economy
        self._resting = False
        self._seen_t = time.perf_counter()
        self._looked_at = -math.inf  # quando a última imagem passou pelo modelo
        self._tune()
        if stage is not None:
            stage.on_press, stage.on_number = self._press, self._number
        self._stage_kind = ""
        self._captured = False
        self._starved = False
        self._hands_t = 0.0
        self._asked_hands = 0
        self._training: TrainingSession | None = None
        self._practice: Practice | None = None
        self._frame_tap: Callable[[Frame], None] | None = None
        self._snapshot = Snapshot()
        # Cobre "ainda habilitado?" + execução: depois que disable() retorna, nenhum
        # comando atrasado consegue apertar um botão.
        self._control = threading.RLock()
        self._state = threading.Lock()
        self._enabled = False
        self._needs_reset = False
        self._stop = threading.Event()
        self._beat = time.perf_counter()
        self._threads: list[threading.Thread] = []
        self._inference = RollingStats()
        self._latency = RollingStats()

    # --- controle, de qualquer thread ---

    def start(self) -> None:
        for target in (self._run, self._watch):
            thread = threading.Thread(target=target, name=f"airken{target.__name__}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self) -> None:
        self.set_enabled(False)
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=3)

    def snapshot(self) -> Snapshot:
        with self._state:
            return self._snapshot

    def set_enabled(self, enabled: bool) -> None:
        if not enabled:
            # Antes do lock: uma chamada presa no Windows não pode impedir a emergência.
            self._enabled = False
            self._desktop.release_all()
        with self._control:
            # No treino e no teste de latência a mão pinça sem querer controlar nada.
            busy = self._training is not None or self._frame_tap is not None
            self._practice = None
            self._enabled = enabled and self.snapshot().ready and not busy
            self._needs_reset = True
            if self._enabled:
                self._publish(enabled=True, practice=False)
            else:
                self._desktop.release_all()
                if self._stage is not None:
                    self._stage.reset()
                self._publish(enabled=False, practice=False, stage=StageView(), **IDLE_VIEW)

    def set_practice(self, practice: Practice | None) -> None:
        """Gestos de verdade, sem efeito no Windows. Ligar o controle ou o F8 encerram."""
        self.set_enabled(False)
        with self._control:
            busy = self._training is not None or self._frame_tap is not None
            if practice is None or busy or not self.snapshot().ready:
                return
            self._practice, self._enabled, self._needs_reset = practice, True, True
            self._publish(practice=True)

    def set_screen_aspect(self, aspect: float) -> None:
        with self._control:
            self._engine.screen_aspect = self._head.aspect = aspect
            if self._stage is not None:
                self._stage.aspect = aspect

    def set_gestures(self, config: GestureConfig) -> None:
        with self._control:
            self._config = config
            self._tune()

    def _tune(self) -> None:
        """Os ajustes da pessoa com o que o uso ensinou por cima."""
        habit = self._habit
        self._engine.config = habit.apply(self._config) if habit else self._config

    def relearn_head(self) -> None:
        """Outro monitor passa a ser o centro: o que era "olhar para fora" vira neutro."""
        with self._control:
            self._big.recenter()
            self._publish(paused=False, side=None)

    def start_training(self, comfort: bool = False) -> None:
        self.set_enabled(False)
        with self._control:
            session = ComfortTest if comfort else TrainingSession
            self._training = session(self._config)
            self._publish(training=None)

    def cancel_training(self) -> None:
        with self._control:
            self._training = None
            self._publish(training=None)

    def set_frame_tap(self, tap: Callable[[Frame], None] | None) -> None:
        """Desvia os quadros para o teste de latência, sem inferência no caminho."""
        if tap is not None:
            self.set_enabled(False)
        with self._control:
            self._frame_tap = tap

    # --- threads ---

    def _publish(self, **changes: object) -> None:
        with self._state:
            self._snapshot = replace(self._snapshot, **changes)

    def _run(self) -> None:
        try:
            self._publish(busy="Preparando o rastreamento…")
            tracker = self._make_tracker(lambda text: self._publish(busy=text))
        except Exception as error:
            log.exception("Falha ao preparar o rastreamento")
            self._publish(busy=None, error=str(error) or type(error).__name__)
            return
        self._publish(busy=None, ready=True)
        failures = 0
        try:
            while not self._stop.is_set():
                self._beat = time.perf_counter()
                frame = self._slot.take(IDLE_TICK)
                try:
                    self._step(tracker, frame)
                    if frame is not None:
                        failures = 0
                except Exception as error:
                    failures += 1
                    log.exception("Falha ao processar um quadro")
                    self.set_enabled(False)
                    if failures >= 3:
                        self._publish(error=f"O rastreamento parou: {error}")
                        return
        finally:
            self._publish(ready=False)
            self._desktop.release_all()
            tracker.close()

    def _step(self, tracker: Tracker, frame: Frame | None) -> None:
        if frame is None:
            output = self._apply(lambda: self._with_head(self._tick(), None))
            if output.commands and self._recorder is not None and not self._typing:
                names = [type(command).__name__ for command in output.commands]
                self._recorder.event("tick", {"commands": names})
            return
        with self._control:
            tap = self._frame_tap
        if self._rests(frame.t_recv, busy=tap is not None):
            self._publish(frame=frame)
            return
        if tap is not None:
            tap(frame)
            self._publish(frame=frame, hands=None)
            return
        started = time.perf_counter()
        if self._body is not None:
            self._body.submit(frame)
        support = self._stage is not None and self._stage.config.support
        count = 2 if self._big_config.two_hands or support else 1
        if self._comfort.owner:
            count = MANY_HANDS
        if count != self._asked_hands:  # só na mudança: cada pedido pode recriar o modelo
            self._asked_hands = count
            tracker.set_num_hands(count)
        hands = self._only_owner(tracker.process(frame))
        if hands.hands:
            self._seen_t = frame.t_recv
            self._rest(False)
        self._inference.add(time.perf_counter(), (time.perf_counter() - started) * 1000)
        with self._control:
            session = self._training
            training = session.update(hands) if session else None
            if training is not None:
                if training.step in ("done", "failed"):
                    self._training = None
                self._publish(training=training)  # no lock: não pode vir depois do cancelar
        output = EngineOutput(EngineState())
        if session is None:
            output = self._apply(lambda: self._advance(hands))
        if self._recorder is not None and not self._typing:
            body = self._body_for(hands)
            self._recorder.record(hands, output.state, output.commands, self._enabled, body)
        now = time.perf_counter()
        self._latency.add(now, (now - frame.t_recv) * 1000)
        changes: dict[str, object] = {"frame": frame, "hands": hands, "seen": bool(hands.hands)}
        changes["acting"] = self._acting(hands)
        changes["scene"] = self._scene().scene
        changes["stats"] = PipelineStats(
            fps=self._latency.fps(now),
            inference_ms=self._inference.median(now) or 0.0,
            pipeline_ms=self._latency.median(now) or 0.0,
            delegate=tracker.delegate,
            resting=self._resting,
        )
        self._publish(**changes)

    def _acting(self, hands: HandFrame) -> Hand | None:
        place = self._engine.hand
        if place is None or not hands.hands or self._typing:
            return None

        def away(hand: Hand) -> float:
            x, y = hand.points.mean(axis=0)
            return math.hypot(x * hands.aspect - place[0], y - place[1])

        return min(hands.hands, key=away)

    def _rests(self, t: float, busy: bool) -> bool:
        """Verdadeiro se esta imagem pode ser pulada: ninguém mostra a mão há um tempo."""
        recording = self._recorder is not None and self._recorder.active
        teaching = self._training is not None or self._practice is not None
        head = self._head_on and self._enabled
        head = head or (self._eyes_on and self._enabled and t - self._fixed.t < REST_AFTER)
        if busy or recording or teaching or head or self.calibrating or not self._economy():
            self._seen_t = t
        self._rest(t - self._seen_t > REST_AFTER)
        if self._resting and t - self._looked_at < REST_PERIOD:
            return True
        self._looked_at = t
        return False

    def _rest(self, resting: bool) -> None:
        if resting != self._resting:
            self._resting = resting
            self._on_rest(resting)

    def _apply(self, advance: Callable[[], EngineOutput]) -> EngineOutput:
        with self._control:
            if self._needs_reset:
                self._needs_reset = False
                self._engine.reset()
                self._big.reset()
                self._mapper.reset()
                self._poses.reset()
                self._desk.reset()
                self._support.reset()
                self._pair.reset()
                self._steer.reset()
                self._steering, self._came = "", None
                self._side, self._walked = "", -math.inf
                self._glimpse.reset()
                if self._stage is not None:
                    self._stage.surround(None)
                self._thumb.reset()
                self._nod.reset()
                self._talk.reset()
                self._undo.forget()
                self._gaze.reset()
                self._fixed.reset()
                self._forget_sight()
                self._head.reset()
                self._head.asleep = False
                self._people.reset()
                self._hand_state = EngineState()
                self._captured = False
                self._desktop.release_all()
                self._publish(**IDLE_VIEW)
            if not self._enabled:
                output = EngineOutput(EngineState())
            elif self._practice is not None:
                self._engine.can_flick = getattr(self._practice, "flicks", True)
                self._engine.can_step = False
                output = advance()
                self._practice.feed(output.commands, output.state, time.perf_counter())
            else:
                # O mouse físico pode ter andado: o cursor continua de onde ele está.
                if self._snapshot.state.mode is Mode.IDLE and (start := self._pointer()):
                    self._engine.start = start
                if self._stage is not None:
                    held = self._support.pose in ("fist", "two")
                    self._engine.can_flick = self._stage.can_flick and not held
                    self._engine.can_step = self._stage.can_step and not held
                output = advance()
                if any(isinstance(c, ReleaseAll) for c in output.commands):
                    self._support.reset()
                output = self._on_stage(self._in_context(output))
                for command in output.commands:
                    if not self._enabled:
                        break
                    self._desktop.execute(command)
            self._publish(state=output.state)
        return output

    @property
    def _typing(self) -> bool:
        """Com o teclado no ar aberto, até o caminho da mão diria o que se digita."""
        return self._stage is not None and self._stage.view.kind == "keys"

    def _action(self, name: str) -> str:
        """O que uma pose ou um toque na mesa faz agora, neste programa."""
        return self._mine.action(name, getattr(self._stage.config, name))

    def _tick(self) -> EngineOutput:
        now = time.perf_counter()
        if self._eyes_on:
            if now - self._hands_t > eyes.STALE:  # o vídeo parou
                self._sight_state = EngineState()
            return EngineOutput(self._sight_state)
        if self._captured and not self._starved:
            # O motor fino está parado; sem isto a janela ficaria presa se o vídeo caísse.
            if now - self._hands_t > self._config.lost_seconds:
                self._starved = True
                return EngineOutput(EngineState(), (ReleaseAll(),))
        return self._engine.tick(now)

    def _body_for(self, hands: HandFrame) -> BodyFrame | None:
        body = self._body.latest() if self._body else None
        if body is not None and self._comfort.owner:
            body = self._own_body
        if body is None or hands.t - body.t > BODY_MAX_AGE:
            return None
        return body if abs(body.aspect / hands.aspect - 1) <= ASPECT_CHANGE else None

    def _in_context(self, output: EngineOutput) -> EngineOutput:
        """Os mesmos gestos fazem o que cabe no aplicativo em primeiro plano."""
        # Sempre passa pelo mapa, mesmo sem comandos: passos e petelecos dependem do tempo.
        now = time.perf_counter()
        mapped = self._mapper.map(tuple(output.commands), self._scene(), now)
        if self._undo.shook and self._stage is not None and self._stage.undo_scene():
            self._undo.forget()
        self._undo.shook = False
        self._undo.note(mapped, now)
        mapped += self._undo.take()
        return EngineOutput(output.state, mapped)

    def _on_stage(self, output: EngineOutput) -> EngineOutput:
        """Com um menu aberto, a mão escolhe nele em vez de mexer no Windows."""
        stage = self._stage
        if stage is None:
            return output
        self._suggest()
        self._arrived(output.state)
        commands = tuple(self._shown(c) for c in output.commands)
        mapped = stage.map(commands, output.state, time.perf_counter(), self._scene())
        kind = stage.view.kind
        if kind != self._stage_kind and self._recorder is not None:
            self._recorder.event("stage", {"kind": kind})  # só o tipo: opções têm nomes
        self._stage_kind = kind
        if (place := stage.moved_to) is not None:
            stage.moved_to = None
            self._engine.jump(*place)
        hint = ""
        if self._hints is not None and not self._eyes_on:  # falam da mão como mouse
            hint = self._hints.update(commands, output.state, stage.view, time.perf_counter())
        if self._usage is not None:
            now = time.perf_counter()
            self._usage.update(commands, output.state, kind, now)
            for slip in self._slips.watch(commands, now, self._engine.screen_aspect):
                self._usage.count(slip)
        self._publish(stage=stage.view, hint=hint)
        return EngineOutput(output.state, mapped)

    def _shown(self, command: Command) -> Command:
        """O peteleco parte do cursor que se vê, que difere do calculado após uma correção."""
        if isinstance(command, GrabStart):
            return replace(command, front=self._unaimed(command))
        if not isinstance(command, Flick) or not (seen := getattr(self._desktop, "cursor", None)):
            return command
        dx, dy = seen[0] - command.end_x, seen[1] - command.end_y
        return replace(command, x=command.x + dx, y=command.y + dy, end_x=seen[0], end_y=seen[1])

    def _unaimed(self, grab: GrabStart) -> bool:
        """A mão subiu e fechou sem ir a lugar nenhum: é a janela ativa que ela quer."""
        if self._came is None:
            return False
        since, place = self._came
        return self._hands_t - since < UNAIMED and math.dist(place, (grab.x, grab.y)) < NEAR

    def _arrived(self, state: EngineState) -> None:
        if state.mode in (Mode.IDLE, Mode.ARMING):
            self._came = None
        elif self._came is None and state.cursor is not None:
            self._came = self._hands_t, state.cursor

    def _scene(self) -> Context:
        if self._context is None or not self._big_config.context:
            return Context()
        return self._context.latest()

    def _label(self, label: str) -> str:
        scene = self._scene()
        if scene.editing and scene.scene is not Scene.VIDEO:
            return DICTATION_LABELS.get(label, label)
        return SWEEP_LABELS.get((scene.scene, label), label)

    def _advance(self, hands: HandFrame) -> EngineOutput:
        if self._eyes_on:
            return self._by_sight(hands)
        output = self._with_head(self._by_hand(hands), hands)
        stage = self._stage
        if stage is None or not stage.config.talk or self._practice is not None or self._head_on:
            return output
        if output.state.mode is not Mode.POINTING or stage.view.kind:
            self._talk.reset()
        elif self._talk.update(hands, output.commands):
            self._engine.reset()
            self._big.say(hands.t, "Conversa: pausei. Palma parada retoma")
            return EngineOutput(EngineState(), (*output.commands, ReleaseAll()))
        return output

    def _by_hand(self, hands: HandFrame) -> EngineOutput:
        """Gestos grandes têm preferência; sem eles, o quadro segue para o motor fino."""
        state = self._hand_state
        body = self._body_for(hands)
        if self._head_on:
            # Virar o rosto é mover o cursor, não olhar para fora nem trocar de janela
            body = replace(body, face=None) if body is not None else None
        elif self._practice is None:
            self._look(hands.t, body, state)
        if self._people.passed or self._people.passing > 0.25:
            return self._hand_over(hands)
        self._nodded(body)
        self._big.crossing = False
        idle = state.mode in (Mode.IDLE, Mode.ARMING)
        # Para o Windows, o cursor que a cabeça move também é alguém usando o mouse
        if idle and not self._head_on and self._idle_seconds() < TYPING_PAUSE:
            # Mãos no teclado ou no mouse: quem está usando o PC de verdade tem a vez.
            self._engine.reset()
            self._big.update(HandFrame(hands.seq, hands.t, hands.aspect), None, Mode.IDLE, None)
            self._desk.reset()
            return EngineOutput(EngineState())
        stage = self._stage.config if self._stage is not None else None
        if self._practice is not None:
            return self._practise(hands, state)
        if stage is not None and stage.desk and state.mode is Mode.IDLE:
            if (finger := self._desk.update(hands)) >= 0:
                self._on_pose(self._action(TAPS[finger]))
        self._undo.see(hands)
        support = self._support
        support.update(hands, self._engine.hand if stage is not None and stage.support else None)
        swap: tuple[Command, ...] = ()
        if frames := support.takeover(state.mode):
            swap = self._engine.adopt(frames).commands
            support.update(hands, self._engine.hand)
        self._hands_t, self._starved = hands.t, False
        # O cursor exibido difere do calculado depois de um clique corrigido pelo ímã.
        cursor = getattr(self._desktop, "cursor", None) or state.cursor
        big = self._big.update(hands, body, state.mode, cursor, support.hand)
        label = self._label(big.label) or support.label or self._undo.label(hands.t)
        self._publish(paused=big.paused, side=big.side, label=label)
        if self._usage is not None and any(isinstance(c, Shortcut) for c in big.commands):
            self._usage.count("palm")
        if self._stage is not None:
            gesture = self._reach.update(hands) if self._stage.open else self._reach.forget()
            if gesture:
                self._stage.gesture(gesture)
        big = self._around(self._replied(big, hands), hands, state)
        big = self._depth(self._both(big, hands, state), hands, state)
        big = self._limbs(big, hands, state, body)
        big = self._steered(self._measured(big), hands, state)
        since, posing = self._big.since, False
        if not (big.capture or big.paused):
            posing = self._pose(hands, state)
            since = self._poses.since
        if not (big.capture or big.paused or posing):
            self._captured = False
            output = self._engine.process(support.alone(hands))
            release = tuple(c for c in swap if isinstance(c, ReleaseAll))
            if swap:
                later = tuple(c for c in swap if not isinstance(c, ReleaseAll))
                output = EngineOutput(output.state, (*later, *output.commands))
            if support.busy or support.pose:
                output = support.map(output, self._engine.travelled[1])
                if support.back_to is not None:
                    self._engine.jump(*support.back_to)
                    support.back_to = None
            elif self._habit is not None and self._habit.watch(
                hands.t,
                self._judged(output.commands),
                output.state,
                self._engine.last_press,
                self._config,
                self._engine.screen_aspect,
            ):
                self._tune()
            glance = self._glance(state, output.state)
            commands = (*release, *big.commands, *output.commands, *glance)
            return EngineOutput(output.state, commands)
        # O motor fino pode estar segurando algo; solta antes do gesto grande começar.
        first, self._captured = not self._captured, True
        support.reset()  # as duas mãos são do gesto grande
        if big.paused:
            # Quem volta a olhar mostra a palma de novo: a mão pode estar em qualquer pose.
            self._engine.reset()
            fine = EngineOutput(EngineState(), (ReleaseAll(),) if first else ())
        elif first:
            fine = self._engine.suspend(hands.t, since)
        elif hands.hands:
            fine = self._engine.hold(hands.t)
        else:
            fine = EngineOutput(state)
        return EngineOutput(fine.state, (*fine.commands, *big.commands))

    @property
    def _head_on(self) -> bool:
        return self._comfort.head != "off" and self._body is not None and self._practice is None

    def _with_head(self, output: EngineOutput, hands: HandFrame | None) -> EngineOutput:
        """A cabeça leva o cursor; a mão, se estiver ativa, só clica, rola e escolhe."""
        self._hand_state = output.state
        self._engine.anchored = self._head_on
        if not self._head_on:
            return output
        head, mode = self._head, output.state.mode
        body = self._body_for(hands) if hands is not None else None
        busy = mode in (Mode.SCROLLING, Mode.CHOOSING, Mode.GRABBING, Mode.CLOSING)
        dragging = mode is Mode.PINCHING
        moves: tuple[Command, ...] = ()
        if not busy:
            moves = head.update(
                body,
                self._pointer(),
                self._comfort.head_speed,
                clicks=self._comfort.head == "blink" and not dragging,
                steady=self._engine.config.steady,
            )
        if head.xy is None:
            return output
        if mode in (Mode.IDLE, Mode.ARMING):
            self._engine.start = head.xy
            state = EngineState(Mode.POINTING, head.xy) if mode is Mode.IDLE else output.state
        else:
            if moves:
                self._engine.jump(*head.xy)
            state = output.state if busy else replace(output.state, cursor=head.xy)
        # O motor repete a posição dele a cada quadro; quem diz onde o cursor está é a cabeça
        kept = tuple(c for c in output.commands if not isinstance(c, MoveTo))
        return EngineOutput(state, (*moves, *kept))

    def _only_owner(self, hands: HandFrame) -> HandFrame:
        """Com mais gente na imagem, o resto do programa nem fica sabendo das outras mãos."""
        if not self._comfort.owner or self._body is None:
            return hands
        acting = self._engine.hand if self._hand_state.mode is not Mode.ARMING else None
        hands, self._own_body = self._people.update(hands, self._body.latest(), acting)
        self._body.owner = self._people.head
        return hands

    def _hand_over(self, hands: HandFrame) -> EngineOutput:
        """As duas palmas à mostra: nada age até a vez passar, e aí a outra pessoa assume."""
        if self._people.passed:
            self._engine.reset()
            self._big.reset()
            self._captured = False
            self._publish(label="Controle passado")
            return EngineOutput(EngineState(), (ReleaseAll(),))
        first, self._captured = not self._captured, True
        self._hands_t, self._starved = hands.t, False
        self._publish(label="Passando o controle…")
        return self._engine.suspend(hands.t) if first else self._engine.hold(hands.t)

    def _judged(self, commands: Sequence[Command]) -> Sequence[Command]:
        """Com um menu aberto, petelecos de ida e volta são escolha, não engano."""
        if self._stage is None or not self._stage.view.kind:
            return commands
        return [c for c in commands if not isinstance(c, Flick)]

    def _practise(self, hands: HandFrame, state: EngineState) -> EngineOutput:
        """Só o motor fino e as poses: varrer a palma ou olhar para fora confundiria a lição."""
        self._hands_t, self._starved = hands.t, False
        if self._pose(hands, state):
            first, self._captured = not self._captured, True
            if first:
                return self._engine.suspend(hands.t, self._poses.since)
            return self._engine.hold(hands.t)
        self._captured = False
        return self._engine.process(hands)

    def _look(self, t: float, body: BodyFrame | None, state: EngineState) -> None:
        """Com as mãos livres, o rosto escolhe a janela que recebe o teclado."""
        if self._stage is None or not self._stage.config.gaze or state.mode is not Mode.IDLE:
            self._gaze.reset()
            self._looked = ("", 0.0)
            return
        if body is not None and body.t > self._gaze_t:
            self._gaze_t = body.t
            if side := self._gaze.update(body.t, body.face):
                self._looked = (side, t)
        side, since = self._looked
        if side and self._idle_seconds() >= LOOK_PAUSE:  # nunca no meio de uma palavra
            self._looked = ("", 0.0)
            if t - since < LOOK_WAIT:
                self._on_look(side)

    def _pose(self, hands: HandFrame, state: EngineState) -> bool:
        """Uma pose escolhida pela pessoa; vale só com o controle já ativo."""
        ready = state.mode in (Mode.POINTING, Mode.CHOOSING, Mode.PINCHING, Mode.SCROLLING)
        config = self._stage.config if self._stage is not None else None
        if config is None or not (ready or self._captured) or self._stage.open:
            self._poses.reset()
            return False
        practising = self._practice is not None
        wanted = frozenset(
            name
            for name in ("horns", "three", "pinky")
            if (getattr(config, name) if practising else self._action(name))
        )
        own = () if practising else self._mine.gestures
        taught = [(g.id, g.shape) for g in own if self._mine.action(g.id, g.action)]
        name, mine = self._poses.update(hands, wanted, taught)
        if name and self._practice is not None:
            self._practice.pose(name)
        elif name.startswith("own:"):
            self._on_pose(self._mine.own_action(name))
        elif name:
            self._on_pose(self._action(name))
        if name and self._practice is None and self._usage is not None:
            self._usage.count(name)
        return mine

    @property
    def _eyes_on(self) -> bool:
        if self._config.move != "eyes" or self.sight is None or not self.sight.ready:
            return False
        plain = self._practice is None or self._lesson is not None
        return self._stage is not None and plain and not self._head_on

    @property
    def _lesson(self) -> SightPractice | None:
        """A prática em curso, se for a do olhar."""
        return self._practice if getattr(self._practice, "sight", False) else None

    def _read_eyes(self, body: BodyFrame | None) -> None:
        if not self._eyes_on:
            self._fixed.reset()
        elif body is not None and body.t > self._fixed.t:
            row = eyes.measure(body.face, body.aspect)
            if row is not None:
                self._fixed.update(body.t, self.sight.see(row), row, self.sight.error)

    def _limbs(
        self, big: BigOutput, hands: HandFrame, state: EngineState, body: BodyFrame | None
    ) -> BigOutput:
        """O braço inteiro troca, leva, amplia e minimiza a janela para onde se olha."""
        t, sweep, throw = hands.t, self._sweep, self._throw
        busy = state.mode not in (Mode.IDLE, Mode.ARMING, Mode.POINTING, Mode.GRABBING)
        if not self._eyes_on or not self._big.config.arms or big.paused or busy or self._stage.open:
            sweep.reset()
            throw.reset()
            return big
        if state.mode not in (Mode.IDLE, Mode.ARMING):
            self._engaged = t
        way, side = throw.update(t, look(hands)), sweep.update(body)
        # O braço já conta a varredura; a palma contaria a mesma de novo
        kept = tuple(c for c in big.commands if not (isinstance(c, Shortcut) and c.action in ASIDE))
        if kept:
            self._acted = t
        big = replace(big, commands=kept, capture=big.capture or throw.busy)
        place, aspect = self._fixed.place, self._engine.screen_aspect
        watching = place is not None and t - self._fixed.t < WATCHING
        watching = watching and -OUTSIDE < place[0] < aspect + OUTSIDE and abs(place[1] - 0.5) < 0.7
        engaged = t - self._engaged < ENGAGED
        if t - self._acted < LIMB_AGAIN or not watching or state.mode is Mode.GRABBING and side:
            return big
        if way and engaged and t - self._paired > PAIR_TAIL:
            what, label = LIMBS[way]
        elif side.startswith("both-"):
            what, label = LIMBS[side]
        elif side:
            action = Action.NEXT_WINDOW if side == "right" else Action.PREV_WINDOW
            self._acted = t
            self._big.say(t, "Próxima janela" if side == "right" else "Janela anterior")
            return replace(big, commands=(*big.commands, Shortcut(action)), capture=True)
        else:
            return big
        self._acted = t
        sweep.reset()
        self._big.say(t, label)
        # Com o controle ativo o cursor está onde se olha; sem ele, só a janela em uso é certa
        act = self._on_pose if self._practice is None else self._practice.pose
        act(f"{'here' if engaged else 'front'}:{what}")
        return replace(big, capture=True)

    # --- só o olhar ---

    def _forget_sight(self) -> None:
        self._aim.reset()
        self._grip.reset()
        self._wink.reset()
        self._first_look = self._from = None
        self._wished.clear()
        self._sight_state = EngineState()
        if self._stage is not None:
            self._stage.closer = None

    def _press(self, button: str, count: int) -> bool:
        """Clique falado: vale para onde se olha, com a mesma dúvida dos outros."""
        if not self._eyes_on or not self._enabled:
            return False
        with self._control:
            self._wished.append((button, count))
        return True

    def _number(self, n: int) -> bool:
        with self._control:
            view = self._aim.view
            if view is None or not 0 < n <= len(view.boxes):
                return False
            self._wished.append(("number", n))
        return True

    def _typing_now(self, t: float) -> bool:
        """Teclado ou mouse de verdade em uso. O Windows conta também o que nós enviamos."""
        idle = self._idle_seconds()
        if idle < TYPING_PAUSE and t - idle > self._sent_t + TYPED:
            self._typed_t = t
        return t - self._typed_t < YIELD

    def _by_sight(self, hands: HandFrame) -> EngineOutput:
        """O olhar leva e escolhe; a mão, sem mover nada, confirma, pega e rola."""
        t, stage, lesson = hands.t, self._stage, self._lesson
        self._hands_t, self._starved, self._captured = t, False, False
        self._aim.config = lesson.seeing if lesson else self._seeing
        body = self._body_for(hands)
        if self._people.passed or self._people.passing > 0.25:
            return self._hand_over(hands)
        self._nodded(body)
        self._read_eyes(body)
        if self._typing_now(t):
            self._forget_sight()
            self._big.update(HandFrame(hands.seq, t, hands.aspect), None, Mode.IDLE, None)
            return EngineOutput(EngineState())
        state, seen = self._sight_state, look(hands)
        # O rosto acompanha o olhar: aqui ele não pausa nem abre a mesa em volta
        rest = replace(body, face=None) if body is not None else None
        self._big.crossing = self._big.config.arms
        big = self._big.update(hands, rest, state.mode, state.cursor, None)
        self._publish(paused=big.paused, side=None, label=self._label(big.label))
        big = self._both(self._replied(big, hands), hands, state)
        acted = self._acted
        big = self._limbs(big, hands, state, body)
        big = self._steered(self._measured(big), hands, state)
        if big.paused:
            self._forget_sight()
            return EngineOutput(EngineState(), big.commands)
        if self._acted != acted or self._throw.busy or big.capture:
            self._grip.void()
            self._from = None
        ask = self._grip.update(t, seen)
        items, menu = (lesson.items, False) if lesson else stage.known
        place = self._watching(t)
        head = (body.face.yaw, body.face.pitch) if body is not None and body.face else None
        fresh = place is not None and t - self._fixed.t < eyes.STALE
        gaze = (float(place[0]), float(place[1])) if fresh else None
        before = self._aim.cursor
        row, had = self._fixed.row, self._aim.view is not None
        click = self._aim.update(
            t, gaze, self.sight.error, items, self._engine.screen_aspect, head, menu
        )
        click = self._confirmed(t, body, seen, ask, menu, big) or click
        out: list[Command] = list(big.commands)
        out += self._carried(t, ask)
        if self._aim.view is not None and not had:
            self._first_look = row  # é este olhar que o clique final corrige
        cursor = self._aim.cursor
        if click is not None:
            learnt = self._first_look if self._first_look is not None else row
            if learnt is not None and not menu and (lesson is None or lesson.hit(click.place)):
                spot = np.array(click.place) * (self._engine.screen_aspect, 1.0)
                self.sight.learn(learnt, spot)
            out.append(MoveTo(*click.place, exact=True))
            down, up = ButtonDown(*click.place, click.button), ButtonUp(*click.place, click.button)
            out += (down, up) * click.count
        elif cursor is not None and cursor != before and self._aim.view is None:
            out.append(MoveTo(*cursor, exact=True))
        if self._aim.view is None:
            self._first_look = None
        if lesson is not None:
            lesson.see(self._aim, t)
        else:
            stage.closer = self._aim.view and replace(self._aim.view, progress=self._aim.dwell)
        mode = Mode.IDLE
        if cursor is not None and (place is not None or self._from is not None):
            mode = Mode.GRABBING if self._from is not None else Mode.POINTING
        if mode is Mode.IDLE:
            cursor = None
        self._sight_state = EngineState(mode, cursor, pinch=self._aim.dwell)
        self._hand_state = self._sight_state
        if out:
            self._sent_t = t
        return EngineOutput(self._sight_state, tuple(out))

    def _watching(self, t: float) -> np.ndarray | None:
        """O ponto olhado, se for mesmo na tela."""
        place = self._fixed.place
        if place is None or t - self._fixed.t > WATCHING:
            return None
        inside = -OUTSIDE < place[0] < self._engine.screen_aspect + OUTSIDE
        return place if inside and abs(place[1] - 0.5) < 0.5 + OUTSIDE else None

    def _confirmed(self, t, body, seen, ask, menu: bool, big: BigOutput) -> Click | None:
        """Pinça, punho rápido, piscada longa, número nos dedos ou voz."""
        aim, stage = self._aim, self._stage
        wished, self._wished = self._wished, []
        for what, n in wished:
            if what == "number":
                return aim.number(t, n)
            return aim.confirm(t, button=what, count=n, menu=menu)
        if stage.asking:
            if ask.kind == "take":
                stage.answer(False)
                self._grip.void()
            return None
        if aim.config.blink and body is not None and body.t > self._blink_t:
            self._blink_t = body.t
            shut = self._wink.update(body.t, body.face.blink if body.face else None)
            if shut:
                return aim.confirm(t, shut + 0.15, menu=menu)
        if big.capture:
            return None
        if ask.kind in ("click", "right"):
            return aim.confirm(t, ask.back, "right" if ask.kind == "right" else "left", menu=menu)
        if ask.kind == "drop" and ask.still and self._from is not None and not self._went():
            return aim.confirm(t, ask.back, menu=menu)
        if aim.view is not None and aim.config.numbers and (n := self._grip.count(t, seen)):
            return aim.number(t, n)
        return None

    def _went(self) -> bool:
        gaze = self._aim.gaze
        return gaze is not None and math.dist(gaze, self._from[1]) > CARRY

    def _carried(self, t: float, ask) -> tuple[Command, ...]:
        """Fechar a mão pega a janela olhada; abrir a deixa para onde se olha."""
        aim, stage = self._aim, self._stage
        if ask.kind == "take" and aim.gaze is not None and aim.cursor is not None:
            free = aim.view is None and not stage.view.kind
            self._from = (aim.cursor, np.array(aim.gaze), t, free) if free else None
            return ()
        if self._from is None:
            return ()
        source, _, since, _ = self._from
        going, zone = self._went(), aside(aim.gaze, self._engine.screen_aspect)
        if ask.kind == "drop" or not self._grip.closed:
            self._from = None
            if ask.kind != "drop" or not going or ask.moved > RISEN:
                return ()
            self._acted = t
            self._big.say(t, ZONE_LABELS[zone])
            return (MoveTo(*source, exact=True), GrabStart(*source), GrabEnd(*source, zone=zone))
        if going and t - since > SHOWN_AFTER and self._practice is None:
            box = Target(*ZONES[zone], kind=zone)
            stage.lend(StageView("zone", ZONE_LABELS[zone], boxes=(box,)))
        return ()

    def _glance(self, before: EngineState, after: EngineState) -> tuple[Command, ...]:
        """O rosto leva o foco à parte da tela para onde aponta; a mão só ajusta."""
        off = self._stage is None or not self._stage.config.glance
        if off or after.mode is not Mode.POINTING:
            self._faced = None
            return ()
        turn = self._big.turn
        if before.mode is not Mode.ARMING:
            if turn is None or not self._faces(turn):
                return ()
        if turn is None or after.cursor is None:
            return ()
        place = tuple(
            min(max(0.5 + angle / full, 0.12), 0.88)
            for angle, full in zip((turn[0], -turn[1]), GLANCE, strict=True)
        )
        if math.dist(place, after.cursor) < GLANCE_FAR:
            return ()  # já está por ali: mexer só confundiria
        place = self._stage.near(place)
        self._engine.jump(*place)
        return (MoveTo(*place, exact=True),)

    def _nodded(self, body: BodyFrame | None) -> None:
        """Com uma pergunta na tela, a cabeça responde, mesmo com as mãos no teclado."""
        stage = self._stage
        if stage is None or not stage.asking or not stage.config.answers:
            self._nod.reset()
        elif body is not None and (way := self._nod.update(body.t, body.face)):
            stage.answer(way == "yes")

    def _replied(self, big: BigOutput, hands: HandFrame) -> BigOutput:
        """O polegar responde ao que houver para responder; varrer dispensa uma sugestão."""
        stage = self._stage
        if stage is None or not stage.config.answers or self._practice is not None:
            return big
        offer = self.offers.current()[0] if self.offers is not None else None
        dialog = self._scene().dialog
        form = "" if offer or dialog or stage.asking else self._form(hands.t)
        if not (offer or dialog or stage.asking or form) or big.paused:
            if not self._thumb.done:
                self._thumb.reset()
                return big
        way = self._thumb.update(hands)
        if way:
            if stage.asking:
                stage.answer(way == "yes")
            elif dialog:
                action = Action.CONFIRM if way == "yes" else Action.CANCEL
                return replace(big, commands=(Shortcut(action),), capture=True)
            elif offer:
                self.offers.answer(way == "yes")
            elif form:
                return replace(big, commands=(self._walk(form, way, hands.t),), capture=True)
        if self._thumb.way:  # também o resto da pose que já respondeu
            if not self._thumb.done:
                self._publish(label=THUMB_LABELS[form if form else "", self._thumb.way])
            return replace(big, commands=(), capture=True)
        swept = [c for c in big.commands if isinstance(c, Shortcut) and c.action in ASIDE]
        if offer and swept and not (dialog or stage.asking):
            self.offers.answer(False)
            self._big.say(hands.t, "Dispensado")
            return replace(big, commands=tuple(c for c in big.commands if c not in swept))
        return big

    def _form(self, t: float) -> str:
        """Numa página ou caixa com campos: ``edit`` ou ``button``, onde está o teclado."""
        context = self._scene()
        if not self._stage.config.forms or context.scene is not Scene.BROWSER:
            return ""
        if context.field == "button":  # só se foi o polegar que chegou ali
            return "button" if t - self._walked < FORM_SECONDS else ""
        return "edit" if context.field == "edit" and (context.editing or context.secret) else ""

    def _walk(self, form: str, way: str, t: float) -> Command:
        if self._stage.keyboard is not None:
            self._stage.keyboard.next_field()
        if way == "no":
            self._walked = t
            return Shortcut(Action.PREV_FIELD)
        if form == "button":
            self._walked = -math.inf
            return Shortcut(Action.PRESS)
        self._walked = t
        return Shortcut(Action.NEXT_FIELD)

    def _around(self, big: BigOutput, hands: HandFrame, state: EngineState) -> BigOutput:
        """De rosto virado, a mão aberta deixa algo naquele lado ou traz o que está lá."""
        stage = self._stage
        on = stage is not None and stage.config.places and self.around is not None
        self._big.patient = on
        side = ""
        if on and self._big.config.head and not self._head_on and not stage.open:
            seen = look(hands)
            palm = len(seen) == 1 and seen[0].flat(True) and raised(seen[0])
            moving = state.mode not in (Mode.IDLE, Mode.ARMING, Mode.POINTING)
            faced = self._glimpse.update(hands.t, self._big.turn)
            if palm and not moving:
                side = faced
        if side != self._side:
            self._side, self._side_t = side, hands.t
            self._aside.forget()
            if stage is not None:
                stage.surround(None)
        if not side or hands.t - self._side_t < SIDE_SECONDS:
            return big
        pin = self.around.card(side)
        stage.surround(StageView("place", NAMES[side], options=(pin,), reading=side))
        way = self._aside.update(hands)
        if way:
            self._side_t = hands.t + SIDE_AGAIN
            stage.surround(None)
            self.on_place(side, way)
        # O rosto parado de lado com a palma à mostra é um pedido: nada mais age
        kept = tuple(c for c in big.commands if not isinstance(c, Shortcut))
        return replace(big, commands=kept, capture=True)

    def _suggest(self) -> None:
        if self.offers is None or self._stage is None:
            return
        offer, count = self.offers.current()
        view = None
        if offer is not None:
            more = f"mais {count - 1}" if count > 1 else ""
            view = StageView(
                "offer", offer.title, options=(Option("", offer.detail),), reading=more
            )
        self._stage.offer(view)

    def _both(self, big: BigOutput, hands: HandFrame, state: EngineState) -> BigOutput:
        """Gestos em que as duas mãos dizem uma coisa só."""
        stage, config = self._stage, self._big.config
        off = stage is None or not config.two_hands or self._practice is not None
        if off or big.capture or big.paused:
            self._pair.reset()
            if stage is not None:
                stage.lend(None)
            return big
        space = stage.showing == "space"
        busy = bool(stage.showing) and not space
        pair = PairOutput()
        if busy:
            self._pair.reset()
        else:
            pair = self._pair.update(
                hands.t,
                look(hands),
                state.mode,
                self._support.hand,
                hands.aspect,
                self._engine.screen_aspect,
                menu=not space and stage.config.support and not self._eyes_on,
            )
        view = None
        if pair.event:
            self._acted = self._paired = hands.t
        if pair.event in ("spread", "gather"):
            if (pair.event == "spread") != space:
                stage.show("space")  # de novo, fecha
            elif pair.event == "gather" and pair.thrown:
                big = replace(big, commands=(*big.commands, Shortcut(Action.SHOW_DESKTOP)))
                self._big.say(hands.t, "Área de trabalho")
        elif pair.event == "shot" and pair.frame is not None:
            box = pair.frame
            stage.on_object(f"shot:{box.x0:.4f},{box.y0:.4f},{box.x1:.4f},{box.y1:.4f}")
        elif pair.event == "tap":
            stage.pick(palm_menu(self._scene())[pair.finger])
        elif pair.frame is not None:
            title = "Segure para capturar"
            view = StageView("zone", title, boxes=(pair.frame,), progress=pair.progress)
        elif pair.finger >= 0:
            options = palm_menu(self._scene())
            view = StageView(
                "grid", "Junte os dedos para escolher", options=options,
                selected=pair.finger, boxes=fingers(len(options), pair.flip),
            )  # fmt: skip
        stage.lend(view)
        return replace(
            big, commands=(*big.commands, *pair.commands), capture=big.capture or pair.capture
        )

    def _depth(self, big: BigOutput, hands: HandFrame, state: EngineState) -> BigOutput:
        """No navegador, a palma aberta empurra a página e puxa a aba para fora."""
        reach = self._pushes
        free = state.mode is Mode.POINTING and not (big.capture or big.paused or big.commands)
        here = self._big.config.context and self._scene().scene is Scene.BROWSER
        if not free or not here or self._stage_kind:
            reach.forget()
            self._open_t = math.inf
            return big
        seen = look(hands)
        if len(seen) != 1 or not seen[0].flat(True) or not raised(seen[0]):
            self._open_t = math.inf
        elif math.isinf(self._open_t):
            self._open_t = hands.t
        way = reach.update(hands)
        if hands.t - self._open_t < OPEN_SECONDS:
            return big
        last, when = self._pushed
        lean = way or reach.lean
        if not lean or (lean != last and hands.t - when < GOING_BACK):
            return big
        if not way:
            self._publish(label="Avançar uma tela" if lean == "push" else "Fechar a aba")
            return big
        self._pushed = (way, hands.t)
        action = Action.NEXT_SLIDE if way == "push" else Action.CLOSE_TAB  # Page Down
        self._big.say(hands.t, "Avançou uma tela" if way == "push" else "Aba fechada")
        return replace(big, commands=(Shortcut(action),))

    def _measured(self, big: BigOutput) -> BigOutput:
        """Num vídeo, a varredura avança tanto quanto a mão andou."""
        if self._scene().scene is not Scene.VIDEO:
            return big
        times = max(round(self._big.travel / SEEK_TRAVEL), 1)
        return replace(
            big,
            commands=tuple(
                Shortcut(c.action, times) if isinstance(c, Shortcut) and c.action in ASIDE else c
                for c in big.commands
            ),
        )

    def _steered(self, big: BigOutput, hands: HandFrame, state: EngineState) -> BigOutput:
        """A palma parada vira botão de volume ao girar e alavanca de rolagem ao inclinar."""
        scene, now = self._scene().scene, Steering()
        if self._practice is not None:
            scene = Scene.GENERAL
        config = self._big.config
        free = state.mode is Mode.POINTING and not (big.paused or big.commands or big.capture)
        if free and config.palm and config.context and not self._stage_kind:
            playing = self._practice is None and self._steer.settling and self.playing()
            media = scene is Scene.VIDEO or playing
            now = self._steer.update(
                hands.t, look(hands), media, scene in (Scene.BROWSER, Scene.GENERAL)
            )
        else:
            self._steer.reset()
        before, self._steering = self._steering, now.kind
        out: list[Command] = []
        if before == "tilt" and now.kind != "tilt":
            out.append(ScrollEnd(0.0, 0.0))
        if now.kind:
            self._big.busy()
        if now.kind == "tilt":
            if before != "tilt":
                out.append(ScrollStart())
            if now.scroll:
                out.append(Scroll(0.0, -now.scroll * self._config.scroll_speed))
            self._publish(label="Rolando: volte a mão para parar")
        elif now.kind == "turn":
            step = Action.VOLUME_UP if now.steps > 0 else Action.VOLUME_DOWN
            out += [Shortcut(step)] * abs(now.steps)
            self._mapper.music(time.perf_counter())
            self._publish(label="Volume · dois dedos para o lado trocam a faixa")
        if not (out or now.kind):
            return big
        return replace(big, commands=(*big.commands, *out), capture=bool(now.kind))

    def _faces(self, turn: tuple[float, float]) -> bool:
        """O rosto virou de vez, parou, e a mão não está levando o foco a outro lugar."""
        now = self._hands_t
        if self._faced is None:
            self._faced = (turn, turn, now)
            return False
        last, seen, since = self._faced
        if math.dist(turn, seen) > FACE_STILL or self._engine.moving:
            self._faced = (last, turn, now)
            return False
        if now - since < FACE_SECONDS or math.dist(turn, last) < FACE_TURN:
            return False
        self._faced = (turn, turn, now)
        return True

    def _watch(self) -> None:
        """Inferência travada não pode deixar um botão pressionado."""
        tripped = False
        while not self._stop.wait(0.2):
            stalled = self._enabled and time.perf_counter() - self._beat > STALL_SECONDS
            if stalled and not tripped:
                log.warning("Pipeline parado; soltando os controles")
                self._needs_reset = True
                self._desktop.release_all()
            tripped = stalled
