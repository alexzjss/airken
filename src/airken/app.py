"""Ponto de entrada: monta os módulos e liga a interface ao pipeline."""

from __future__ import annotations

import logging
import signal
import sys
import time
from logging.handlers import RotatingFileHandler

from airken.config import Config, data_dir
from airken.desktop import create_desktop, set_dpi_awareness

# Precisa vir antes do Qt criar qualquer janela.
set_dpi_awareness()

from PySide6.QtCore import QObject, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from airken.capture import CaptureServer  # noqa: E402
from airken.desktop.hotkey import EmergencyHotkey  # noqa: E402
from airken.pipeline import Pipeline, Snapshot  # noqa: E402
from airken.types import CaptureStatus, FrameSlot  # noqa: E402
from airken.ui.flash import FlashWindow  # noqa: E402
from airken.ui.overlay import Overlay  # noqa: E402
from airken.ui.panel import ControlPanel  # noqa: E402
from airken.ui.screens import controlled_screen  # noqa: E402
from airken.ui.tray import Tray, make_icon  # noqa: E402
from airken.vision.latency import FlashLatencyMeter  # noqa: E402
from airken.vision.model import ensure_model  # noqa: E402
from airken.vision.tracker import HandTracker  # noqa: E402

log = logging.getLogger("airken")

POLL_MS = 8
PREVIEW_SECONDS = 1 / 24
STATS_SECONDS = 0.5
LATENCY_FLASHES = 24
LATENCY_MAX_SECONDS = 45


class App(QObject):
    # Sinais trazem para a thread do Qt o que chega de outras threads.
    capture_status = Signal(object)
    emergency = Signal()

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.slot = FrameSlot()
        self.desktop = create_desktop(config.desktop)
        self.pipeline = Pipeline(self.slot, self._make_tracker, self.desktop, config.gestures)
        self.capture = CaptureServer(config.capture, self.slot, self.capture_status.emit)
        self.hotkey = EmergencyHotkey(self._on_hotkey)

        self.panel = ControlPanel(config)
        self.panel.setWindowIcon(make_icon(False))
        self.overlay = Overlay(controlled_screen(config.desktop.monitor))
        self.tray = Tray(self.panel)
        self._streaming = False
        self._last = Snapshot()
        self._preview_at = 0.0
        self._stats_at = 0.0
        self._flash: FlashWindow | None = None
        self._meter = FlashLatencyMeter()
        self._flashes = 0
        self._flash_deadline = 0.0

        self.capture_status.connect(self._on_capture, Qt.ConnectionType.QueuedConnection)
        self.emergency.connect(self._on_emergency, Qt.ConnectionType.QueuedConnection)
        self.panel.control_toggled.connect(self._set_control)
        self.panel.calibrate_requested.connect(self._calibrate)
        self.panel.calibration_cancelled.connect(self.pipeline.cancel_calibration)
        self.panel.latency_test_requested.connect(self._start_latency)
        self.panel.config_changed.connect(self._on_config)
        self.panel.closing.connect(QApplication.quit)
        self.tray.show_requested.connect(self._show_panel)
        self.tray.toggle_requested.connect(self._toggle)
        self.tray.quit_requested.connect(QApplication.quit)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._poll)

    def start(self) -> None:
        self.hotkey.start()
        self.panel.set_emergency_available(self.hotkey.registered, "F8")
        self.panel.show()
        self.overlay.show()
        self.tray.show()
        self.pipeline.start()
        self.capture.start()
        self._timer.start(POLL_MS)

    def stop(self) -> None:
        self._timer.stop()
        self.pipeline.stop()
        self.capture.stop()
        self.hotkey.stop()
        self.desktop.close()
        self.tray.hide()
        self.overlay.close()
        self.config.save()

    def _make_tracker(self, busy) -> HandTracker:
        def progress(done: float) -> None:
            busy(f"Baixando o modelo de mãos… {done:.0%}")

        path = ensure_model(progress)
        busy("Preparando o rastreamento…")
        return HandTracker(self.config.vision, path)

    # --- controle ---

    def _set_control(self, enabled: bool) -> None:
        self.pipeline.set_enabled(enabled and self._streaming)
        self._show_control(self.pipeline.snapshot().enabled)

    def _show_control(self, enabled: bool) -> None:
        self.panel.set_control_enabled(enabled)
        self.tray.set_control_enabled(enabled)

    def _toggle(self) -> None:
        self._set_control(not self.pipeline.snapshot().enabled)

    def _on_hotkey(self) -> None:
        # Direto da thread do atalho: a parada não depende da interface responder.
        self.pipeline.set_enabled(False)
        self.emergency.emit()

    def _on_emergency(self) -> None:
        self._show_control(False)
        self.overlay.flash("Controle parado")

    def _show_panel(self) -> None:
        self.panel.showNormal()
        self.panel.raise_()
        self.panel.activateWindow()

    def _on_capture(self, status: CaptureStatus) -> None:
        was_streaming, self._streaming = self._streaming, status.phase == "streaming"
        self.panel.set_capture_status(status)
        if was_streaming and not self._streaming:
            # Um celular que reconecta sozinho não deve voltar já controlando o PC.
            self._set_control(False)
            if self._flash:
                self._end_latency("O celular desconectou durante o teste.")

    def _on_config(self) -> None:
        self.config.save()
        self.pipeline.set_gestures(self.config.gestures)
        self.overlay.set_screen(controlled_screen(self.config.desktop.monitor))

    def _calibrate(self) -> None:
        self.pipeline.start_calibration()
        self._show_control(False)

    # --- atualização da interface ---

    def _poll(self) -> None:
        snap, last = self.pipeline.snapshot(), self._last
        if snap is last:
            return
        self._last = snap
        now = time.perf_counter()
        if snap.state != last.state:
            self.overlay.update_state(snap.state)
            self.panel.set_engine_state(snap.state)
        if snap.busy != last.busy:
            self.panel.set_busy(snap.busy)
        if snap.error and snap.error != last.error:
            self.panel.show_error(snap.error)
        if snap.enabled != last.enabled:
            self._show_control(snap.enabled)
        if snap.calibration is not last.calibration and snap.calibration:
            self._on_calibration(snap.calibration)
        if snap.frame is not last.frame and now - self._preview_at >= PREVIEW_SECONDS:
            self._preview_at = now
            self.panel.set_preview(snap.frame.image, snap.hands)
        if now - self._stats_at >= STATS_SECONDS:
            self._stats_at = now
            self.panel.set_stats(snap.stats)

    def _on_calibration(self, status) -> None:
        self.panel.set_calibration(status.step, status.progress, status.message)
        if status.step == "done" and status.zone:
            gestures = self.config.gestures
            (gestures.zone_x0, gestures.zone_y0, gestures.zone_x1, gestures.zone_y1) = status.zone
            self.panel.reload_config()
            self._on_config()

    # --- teste de latência ---

    def _start_latency(self) -> None:
        if self._flash or not self._streaming:
            return
        self._meter.reset()
        self._flashes = 0
        self._flash = FlashWindow()
        self._flash.started.connect(self._begin_flashes)
        self._flash.painted.connect(self._on_painted)
        self._flash.cancelled.connect(lambda: self._end_latency("Teste cancelado."))
        self._flash.showFullScreen()

    def _begin_flashes(self) -> None:
        self._flash_deadline = time.perf_counter() + LATENCY_MAX_SECONDS
        meter = self._meter
        self.pipeline.set_frame_tap(lambda frame: meter.frame(frame.image, frame.t_recv))
        self._flash.set_bright(True)

    def _on_painted(self, bright: bool, painted_at: float) -> None:
        self._meter.flashed(painted_at, bright)
        self._flashes += 1
        delay = int(self._meter.next_interval() * 1000)
        QTimer.singleShot(delay, self, lambda: self._next_flash(not bright))

    def _next_flash(self, bright: bool) -> None:
        if not self._flash:
            return
        if self._flashes < LATENCY_FLASHES and time.perf_counter() < self._flash_deadline:
            self._flash.set_bright(bright)
            return
        result = self._meter.result()
        if result is None:
            self._end_latency("Não deu para medir. Aponte a câmera para a tela e tente de novo.")
        else:
            self._end_latency(
                f"Tela → câmera → PC: {result.median_ms:.0f} ms "
                f"(90% até {result.p90_ms:.0f} ms). {result.message}"
            )

    def _end_latency(self, text: str) -> None:
        self.pipeline.set_frame_tap(None)
        flash, self._flash = self._flash, None
        if flash:
            flash.close()
            flash.deleteLater()
        self.panel.set_latency_result(text)


def _setup_logging() -> None:
    handler = RotatingFileHandler(
        data_dir() / "airken.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler, logging.StreamHandler()],
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def main() -> int:
    _setup_logging()
    qt = QApplication(sys.argv)
    qt.setApplicationName("airken")
    qt.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: QApplication.quit())
    app = App(Config.load())
    app.start()
    try:
        return qt.exec()
    finally:
        app.stop()
