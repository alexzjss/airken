"""Liga câmera, visão, gestos e desktop em uma única thread de baixa latência.

A interface não recebe eventos: ela consulta ``snapshot()`` no próprio ritmo. Assim uma
interface lenta nunca forma fila nem atrasa o cursor.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Protocol

from airken.config import GestureConfig
from airken.gestures.calibration import CalibrationSession, CalibrationStatus
from airken.gestures.engine import GestureEngine
from airken.types import (
    Desktop,
    EngineOutput,
    EngineState,
    Frame,
    FrameSlot,
    HandFrame,
    PipelineStats,
)
from airken.vision.stats import RollingStats

log = logging.getLogger(__name__)

IDLE_TICK = 0.03
STALL_SECONDS = 0.8


class Tracker(Protocol):
    delegate: str

    def process(self, frame: Frame) -> HandFrame: ...

    def close(self) -> None: ...


@dataclass(frozen=True, slots=True, eq=False)
class Snapshot:
    ready: bool = False
    busy: str | None = None
    error: str | None = None
    enabled: bool = False
    state: EngineState = EngineState()
    frame: Frame | None = None
    hands: HandFrame | None = None
    calibration: CalibrationStatus | None = None
    stats: PipelineStats = PipelineStats()


class Pipeline:
    def __init__(
        self,
        slot: FrameSlot,
        make_tracker: Callable[[Callable[[str], None]], Tracker],
        desktop: Desktop,
        gestures: GestureConfig,
    ) -> None:
        self._slot = slot
        self._make_tracker = make_tracker
        self._desktop = desktop
        self._engine = GestureEngine(gestures)
        self._config = gestures
        self._calibration: CalibrationSession | None = None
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
            self._enabled = enabled and self.snapshot().ready
            self._needs_reset = True
            if not enabled:
                self._desktop.release_all()
        self._publish(enabled=self._enabled)

    def set_gestures(self, config: GestureConfig) -> None:
        with self._control:
            self._config = config
            self._engine.config = config

    def start_calibration(self) -> None:
        self.set_enabled(False)
        with self._control:
            self._calibration = CalibrationSession(self._config)
        self._publish(calibration=None)

    def cancel_calibration(self) -> None:
        with self._control:
            self._calibration = None
        self._publish(calibration=None)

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
            self._apply(lambda: self._engine.tick(time.perf_counter()))
            return
        with self._control:
            tap = self._frame_tap
        if tap is not None:
            tap(frame)
            self._publish(frame=frame, hands=None)
            return
        started = time.perf_counter()
        hands = tracker.process(frame)
        self._inference.add(time.perf_counter(), (time.perf_counter() - started) * 1000)
        with self._control:
            session = self._calibration
            calibration = session.update(hands) if session else None
            if calibration is not None and calibration.step == "done":
                self._calibration = None
        if session is None:
            self._apply(lambda: self._engine.process(hands))
        now = time.perf_counter()
        self._latency.add(now, (now - frame.t_recv) * 1000)
        changes: dict[str, object] = {"frame": frame, "hands": hands}
        if calibration is not None:
            changes["calibration"] = calibration
        changes["stats"] = PipelineStats(
            fps=self._latency.fps(now),
            inference_ms=self._inference.median(now) or 0.0,
            pipeline_ms=self._latency.median(now) or 0.0,
            delegate=tracker.delegate,
        )
        self._publish(**changes)

    def _apply(self, advance: Callable[[], EngineOutput]) -> None:
        with self._control:
            if self._needs_reset:
                self._needs_reset = False
                self._engine.reset()
                self._desktop.release_all()
            if not self._enabled:
                state = EngineState()
            else:
                output = advance()
                for command in output.commands:
                    if not self._enabled:
                        break
                    self._desktop.execute(command)
                state = output.state
        self._publish(state=state)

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
