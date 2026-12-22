"""Desktop que fica entre os gestos e o Windows, movendo o cursor entre os quadros da câmera.

Uma thread só fala com o desktop real, então a ordem dos comandos é a ordem de chegada e uma
chamada presa no Windows nunca prende quem manda comandos nem a parada de emergência.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections import deque
from collections.abc import Callable

from airken.config import AssistConfig
from airken.output.aim import FRESH_SECONDS, STILL, AimAssist
from airken.output.motion import SmoothMotion
from airken.output.places import Places
from airken.output.scroll import ScrollMotion, Spreader
from airken.output.ticker import create_waker
from airken.types import (
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Command,
    Desktop,
    GrabEnd,
    GrabMove,
    GrabStart,
    MoveTo,
    ReleaseAll,
    Resize,
    ResizeEnd,
    ResizeStart,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Target,
    TargetSet,
    TargetSource,
    Zoom,
)

log = logging.getLogger(__name__)

TICK = 1 / 120
WINDOW_TICK = 1 / 75  # mover janela custa caro para o programa dono dela
RELEASE_WAIT = 0.1
STALE_SECONDS = 1.0  # comando mais velho que isso ficou preso; executá-lo surpreenderia
LOOK_MOVING, LOOK_STILL = 1 / 15, 0.25
SETTLE_SECONDS = 0.12  # leitura que terminou logo após a tela mudar pode ter visto a antiga
CLICK_SLOP = 0.008  # alturas; tremor da pinça sobre um alvo corrigido não é arraste
BLEED = 0.3  # fração do percurso usada para devolver o deslocamento da mira
FRESH_GAP = 0.45  # sem comandos por mais que isso, o motor pode ter recomeçado de outro ponto

Point = tuple[float, float]


class _Superseded(Exception):
    """Um release_all chegou no meio do trabalho: o resto não vale mais."""


def _clamp(value: float) -> float:
    return min(max(value, 0.0), 1.0)


class OutputDriver:
    def __init__(
        self,
        desktop: Desktop,
        config: AssistConfig,
        targets: TargetSource | None = None,
        on_click: Callable[[dict], None] | None = None,
        places: Places | None = None,
    ) -> None:
        self._inner = desktop
        self._config = config
        self._source = targets
        self._places = places
        self._seen: TargetSet | None = None
        self._on_click = on_click  # diagnóstico: o que o ímã fez em cada clique
        self.screen_aspect = 16 / 9

        # Compartilhado entre threads, sob _lock
        self._lock = threading.Condition()
        self._queue: deque[tuple[float, Command]] = deque()
        self._generation = 0  # muda a cada release_all; trabalho de geração antiga é descartado
        self._release = False
        self._busy = False
        self._closing = False
        self._thread: threading.Thread | None = None
        self._waker = create_waker()

        # Lidos pela interface; cada atribuição é atômica
        self._shown: Point | None = None
        self._highlight: tuple[Target, float] | None = None  # alvo e validade

        # Daqui para baixo, só a thread de saída
        self._current = 0
        self._motion = SmoothMotion()
        self._stretch = SmoothMotion(bounded=False)  # escala do redimensionamento
        self._shift = SmoothMotion(bounded=False)  # deslocamento do redimensionamento
        self._scroll = ScrollMotion()
        self._zoom = Spreader()
        self._aim = AimAssist()
        self._holding: type | None = None  # GrabMove ou Resize durante uma janela na mão
        self._sent: Command | None = None  # último movimento entregue
        self._engine: Point | None = None  # posição do motor já suavizada
        self._offset: Point = (0.0, 0.0)  # mostrado - motor
        self._pressed: dict[str, tuple[Point, Point, bool]] = {}  # motor, clicado, preso ali
        self._fresh = True
        self._last_command = -math.inf
        self._changed = -math.inf  # última vez que o conteúdo da tela pode ter mudado
        self._looked = -math.inf
        self._due = 0.0
        self._failed: set[tuple[type, type]] = set()

    # --- Protocolo Desktop, de outras threads ---

    @property
    def cursor(self) -> Point | None:
        return self._shown

    @property
    def target(self) -> Target | None:
        highlight = self._highlight
        if highlight is None or time.perf_counter() > highlight[1]:
            return None
        return highlight[0]

    def start(self) -> None:
        with self._lock:
            if self._thread is not None or self._closing:
                return
            self._thread = threading.Thread(target=self._run, name="airken-output", daemon=True)
            self._thread.start()

    def execute(self, command: Command) -> None:
        with self._lock:
            if self._closing:
                return
            # Só acontece com a saída atrasada: o movimento mais novo substitui o anterior
            if (
                self._queue
                and isinstance(command, MoveTo | GrabMove | Resize)
                and type(self._queue[-1][1]) is type(command)
            ):
                self._queue.pop()
            self._queue.append((time.perf_counter(), command))
            self._waker.set()

    def release_all(self) -> None:
        with self._lock:
            self._generation += 1
            self._queue.clear()
            self._highlight = None
            if self._thread is not None:
                if self._closing:
                    return
                self._release = True
                self._waker.set()
                # Espera a chamada em andamento terminar, mas não uma que travou: essa thread
                # solta tudo assim que voltar, antes de qualquer outra coisa.
                if threading.current_thread() is not self._thread and not self._lock.wait_for(
                    lambda: not self._release and not self._busy, RELEASE_WAIT
                ):
                    log.warning("O desktop não respondeu; os controles serão soltos quando voltar")
                return
        self._inner.release_all()

    def close(self) -> None:
        self.release_all()
        with self._lock:
            if self._closing:
                return
            self._closing = True
            thread = self._thread
            self._waker.set()
        if thread is None:
            self._inner.close()
        elif thread is not threading.current_thread():
            thread.join(timeout=1)

    # --- Thread de saída ---

    def _run(self) -> None:
        alive = True
        while alive:
            self._waker.wait(self._pause(time.perf_counter()))
            alive = self._cycle()
        try:
            self._inner.close()
        except Exception:
            log.exception("Falha ao fechar o desktop")
        # O waker não é fechado: um execute atrasado ainda poderia usá-lo

    def _cycle(self) -> bool:
        """Atende o que chegou e dá um passo, se for hora. Falso quando é para encerrar."""
        with self._lock:
            self._current = self._generation
            release, closing = self._release, self._closing
            batch, self._queue = self._queue, deque()
        if release or closing:
            self._drop()
            self._call_release()
        if closing:
            return False
        try:
            for received, command in batch:
                self._accept(received, command)
            now = time.perf_counter()
            if self._active and now >= self._due - 0.0005:
                self._due = now + (WINDOW_TICK if self._holding else TICK)
                self._tick(now)
        except _Superseded:
            self._waker.set()
        except Exception:
            log.exception("Falha na saída; soltando os controles")
            self._drop()
            self._call_release()
        return True

    def _pause(self, now: float) -> float | None:
        return max(self._due - now, 0.0) if self._active else None

    @property
    def _active(self) -> bool:
        return (
            self._motion.moving
            or self._stretch.moving
            or self._shift.moving
            or self._scroll.active
            or self._zoom.active
        )

    def _send(self, command: Command) -> None:
        with self._lock:
            if self._generation != self._current:
                raise _Superseded
            self._busy = True
        try:
            self._inner.execute(command)
        except Exception as error:
            if (key := (type(command), type(error))) not in self._failed:
                self._failed.add(key)  # 120 vezes por segundo encheriam o log
                log.exception("Falha ao executar %s", command)
        finally:
            with self._lock:
                self._busy = False
                self._lock.notify_all()

    def _call_release(self) -> None:
        try:
            self._inner.release_all()
        except Exception:
            log.exception("Falha ao soltar os controles")
        with self._lock:
            # Outro release_all durante a chamada é atendido por ela mesma: nada saiu depois
            self._release = False
            self._lock.notify_all()

    def _drop(self) -> None:
        """Para tudo onde está. O deslocamento da mira é decidido no próximo movimento."""
        self._motion.reset(self._motion.goal)
        self._stretch.reset()
        self._shift.reset()
        self._scroll.stop()
        self._zoom.take()
        self._aim.restart()
        self._aim.forget()
        self._highlight = None
        self._holding = None
        self._pressed.clear()
        self._fresh = True

    def _accept(self, received: float, command: Command) -> None:
        now = time.perf_counter()
        if now - received > STALE_SECONDS:
            log.warning("Comando preso por %.1f s; soltando os controles", now - received)
            with self._lock:
                if self._generation == self._current:
                    self._generation += 1
                    self._queue.clear()
                    self._release = True
            raise _Superseded
        if now - self._last_command > FRESH_GAP and not self._pressed and not self._holding:
            self._fresh = True
        self._last_command = now
        # Depois de um release_all o motor ainda pode terminar um gesto que já não segura nada
        match command:
            case GrabMove() | GrabEnd() | CloseGrabbed() if self._holding is not GrabMove:
                pass
            case Resize() | ResizeEnd() if self._holding is not Resize:
                pass
            case ButtonUp() if command.button not in self._pressed:
                pass
            case MoveTo() if self._holding:
                pass
            case MoveTo(x, y, exact) if exact and not self._pressed:
                self._jump((x, y))
            case MoveTo(x, y):
                self._move(received, now, (x, y))
            case ButtonDown(x, y, button, plain):
                self._button_down(now, (x, y), button, plain)
            case ButtonUp(x, y, button):
                self._button_up(now, (x, y), button)
            case ScrollStart():
                self._scroll.touch(now)
                self._content_changed(now)
            case Scroll(dx, dy):
                self._scroll.feed(now, dx, dy)
                self._content_changed(now)
            case ScrollEnd(vx, vy):
                self._scroll.fling(now, vx, vy, self._config.scroll_inertia)
            case Zoom(amount):
                self._scroll.stop()  # com Ctrl apertado, o embalo viraria zoom
                self._zoom.feed(now, amount)
                self._content_changed(now)
            case GrabStart(x, y, front):
                self._halt()
                self._holding = GrabMove
                self._sent = None
                self._send(GrabStart(*self._place((x, y)), front))
            case GrabMove(x, y):
                self._feed(received, (x, y))
            case GrabEnd(x, y, throw, zone):
                self._flush()
                self._holding = None
                self._send(GrabEnd(*self._place((x, y)), throw, zone))
                self._content_changed(now)
            case CloseGrabbed():
                self._flush()
                self._holding = None
                self._send(command)
                self._content_changed(now)
            case ResizeStart(x, y):
                self._halt()
                self._holding = Resize
                self._sent = None
                self._stretch.reset((1.0, 1.0))
                self._shift.reset((0.0, 0.0))
                self._send(ResizeStart(*self._place((x, y))))
            case Resize(scale_x, scale_y, dx, dy):
                self._stretch.feed(received, scale_x, scale_y)
                self._shift.feed(received, dx, dy)
            case ResizeEnd():
                self._flush()
                self._holding = None
                self._stretch.reset()
                self._shift.reset()
                self._send(command)
                self._content_changed(now)
            case ReleaseAll():
                self._drop()
                self._send(command)
            case _:
                self._halt()
                self._send(command)
                self._content_changed(now)

    # --- Posição ---

    def _feed(self, received: float, point: Point) -> None:
        self._motion.aspect = self.screen_aspect
        if self._engine is None or self._motion.goal is None or self._fresh:
            self._place(point)
        else:
            self._motion.feed(received, *point, max(self._config.predict_ms, 0.0) / 1000)

    def _place(self, point: Point) -> Point:
        """Põe o motor exatamente em ``point`` e devolve onde o cursor fica."""
        if self._fresh:
            self._fresh = False
            if self._shown is not None:
                # O motor pode ter recomeçado do cursor real: aí o deslocamento já está nele
                kept = self._shown_at(point)
                if self._apart(self._shown, point) <= self._apart(self._shown, kept):
                    self._offset = (0.0, 0.0)
        self._motion.reset(point)
        self._engine = point
        self._shown = self._shown_at(point)
        return self._shown

    def _jump(self, point: Point) -> None:
        self._halt()
        self._offset = (0.0, 0.0)
        self._fresh = False
        self._send_new(MoveTo(*self._place(point)))
        self._aim.restart()

    def _shown_at(self, point: Point) -> Point:
        return _clamp(point[0] + self._offset[0]), _clamp(point[1] + self._offset[1])

    def _apart(self, a: Point, b: Point) -> float:
        return math.hypot((a[0] - b[0]) * self.screen_aspect, a[1] - b[1])

    def _halt(self) -> None:
        """Encerra o que estava em curso antes de um comando que depende da posição."""
        self._scroll.stop()
        self._flush()

    def _flush(self) -> None:
        """Entrega já a última posição pedida, sem esperar a curva terminar."""
        if (left := self._zoom.take()[0]) != 0.0:
            self._send(Zoom(left))
        if self._holding is Resize:
            scale, shift = self._stretch.goal, self._shift.goal
            self._stretch.reset(scale)
            self._shift.reset(shift)
            if scale is not None and shift is not None and scale + shift != (1.0, 1.0, 0.0, 0.0):
                self._send_new(Resize(*scale, *shift))
        elif self._motion.moving and self._motion.goal is not None:
            shown = self._place(self._motion.goal)
            self._send_new(GrabMove(*shown) if self._holding else MoveTo(*shown))

    def _send_new(self, command: Command) -> None:
        if command != self._sent:
            self._send(command)
            self._sent = command

    def _move(self, received: float, now: float, point: Point) -> None:
        for button, (engine, clicked, pinned) in self._pressed.items():
            if pinned:
                if self._apart(engine, point) <= CLICK_SLOP:
                    return
                self._pressed[button] = (engine, clicked, False)
        direct = self._engine is None or self._fresh
        self._feed(received, point)
        if direct and self._shown is not None:
            self._send_new(MoveTo(*self._shown))
            self._aim.restart()
        if not self._motion.moving and self._shown is not None:
            # Parado também precisa de alvos em dia: é parado que se clica
            self._aim_at(now, self._shown)

    def _tick(self, now: float) -> None:
        if self._holding is Resize:
            scale, shift = self._stretch.sample(now), self._shift.sample(now)
            if scale is not None and shift is not None:
                self._send_new(Resize(*scale, *shift))
        elif self._motion.moving:
            point = self._motion.sample(now)
            assert point is not None
            self._shown = self._advance(point)
            if self._holding:
                self._send_new(GrabMove(*self._shown))
            else:
                self._send_new(MoveTo(*self._shown))
                self._aim_at(now, self._shown)
        delta = self._scroll.advance(now)
        if delta != (0.0, 0.0):
            self._content_changed(now)
            self._send(Scroll(*delta))
        amount = self._zoom.advance(now)[0]
        if amount != 0.0:
            self._content_changed(now)
            self._send(Zoom(amount))

    def _advance(self, point: Point) -> Point:
        """Um passo do motor vira um passo do cursor, devolvendo o deslocamento do clique.

        O deslocamento só muda junto com a mão, então nunca há movimento sem causa.
        """
        before = self._engine or point
        self._engine = point
        aspect = self.screen_aspect
        step = ((point[0] - before[0]) * aspect, point[1] - before[1])
        travel = math.hypot(*step)
        offset = [self._offset[0] * aspect, self._offset[1]]
        if travel == 0.0:
            return self._shown_at(point)
        if not self._pressed and not self._holding:
            size = math.hypot(*offset)
            if size > 0.0 and self._aim.speed > STILL:
                keep = max(1 - BLEED * travel / size, 0.0)
                offset = [o * keep for o in offset]
        # O motor para na borda; o deslocamento precisa sumir até lá para o cursor alcançá-la
        for axis, limit in ((0, aspect), (1, 1.0)):
            position = point[axis] * limit
            room = position if step[axis] < 0 else limit - position
            if step[axis] != 0.0 and abs(offset[axis]) > room:
                share = min(abs(step[axis]) / (room + abs(step[axis])), 1.0)
                offset[axis] *= 1 - share
        shown = _clamp(point[0] + offset[0] / aspect), _clamp(point[1] + offset[1])
        # O que passou da borda se perde: guardá-lo criaria uma zona morta na volta
        self._offset = (shown[0] - point[0], shown[1] - point[1])
        return shown

    # --- Botões ---

    def _button_down(self, now: float, point: Point, button: str, plain: bool = False) -> None:
        self._scroll.stop()
        spot = self._place(point)
        snapped = spot
        targets = None if self._pressed or plain else self._targets(now)
        if targets is not None:
            self._aim.aspect = self.screen_aspect
            snapped = self._aim.snap(*spot, targets, self._config.magnet)
            if self._places is not None and button == "left" and (hit := self._aim.hit(*snapped)):
                self._places.learn(hit, self.screen_aspect)
            if snapped != spot:
                self._offset = (snapped[0] - point[0], snapped[1] - point[1])
                self._shown = snapped
        self._pressed[button] = (point, snapped, snapped != spot)
        self._sent = MoveTo(*snapped)
        self._send(ButtonDown(*snapped, button))
        if self._on_click is not None:
            self._on_click(self._describe(button, spot, snapped, targets))

    def _describe(self, button: str, spot: Point, final: Point, targets: TargetSet | None) -> dict:
        """Só geometria e tipo do elemento; nunca nomes nem textos."""
        hit = None if targets is None else self._aim.hit(*final)
        if self._source is None or self._config.magnet <= 0:
            magnet = "off"
        elif targets is None:
            magnet = "unread"  # nenhuma leitura recente da tela
        elif final != spot:
            magnet = "snapped"
        else:
            magnet = "inside" if hit else "none"
        diagnosis = getattr(self._source, "diagnosis", None)
        return {
            "read": diagnosis() if diagnosis else None,
            "button": button,
            "magnet": magnet,
            "at": [round(v, 5) for v in spot],
            "final": [round(v, 5) for v in final],
            "near": 0 if targets is None else len(targets.targets),
            "target": hit and [*(round(v, 5) for v in (hit.x0, hit.y0, hit.x1, hit.y1)), hit.kind],
        }

    def _button_up(self, now: float, point: Point, button: str) -> None:
        engine, clicked, pinned = self._pressed.pop(button)
        if pinned and self._apart(engine, point) <= CLICK_SLOP:
            self._motion.reset(point)
            self._engine = point
            self._offset = (clicked[0] - point[0], clicked[1] - point[1])
            self._shown = spot = clicked
        else:
            spot = self._place(point)
        self._sent = MoveTo(*spot)
        self._send(ButtonUp(*spot, button))
        self._content_changed(now)

    # --- Alvos ---

    def _content_changed(self, now: float) -> None:
        self._changed = now
        self._highlight = None
        self._aim.forget()

    def _targets(self, now: float) -> TargetSet | None:
        if self._source is None or self._config.magnet <= 0:
            return None
        targets = self._source.latest()
        if now - targets.t > FRESH_SECONDS or targets.t < self._changed + SETTLE_SECONDS:
            return None
        if self._places is not None and targets is not self._seen:
            self._seen = targets  # uma vez por leitura, e não a cada passo
            self._aim.usual = self._places.scorer(self.screen_aspect)
        return targets

    def _aim_at(self, now: float, shown: Point) -> None:
        self._aim.aspect = self.screen_aspect
        self._aim.observe(now, *shown)
        if self._source is None or self._config.magnet <= 0 or self._pressed:
            self._aim.forget()
            self._highlight = None
            return
        if now - self._looked >= (LOOK_MOVING if self._motion.moving else LOOK_STILL):
            self._looked = now
            self._source.look_at(*self._aim.region())
        targets = self._targets(now)
        target = self._aim.update(targets, self._config.magnet) if targets else None
        if target is None or targets is None:
            self._aim.forget()
            self._highlight = None
        else:
            self._highlight = (target, targets.t + FRESH_SECONDS)
