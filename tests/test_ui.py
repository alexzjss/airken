"""Testes da interface, fora da tela."""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtWidgets import QApplication

from airken.config import Config
from airken.types import CaptureStatus, EngineState, Hand, HandFrame, Mode, PipelineStats
from airken.ui import overlay as overlay_module
from airken.ui.flash import MIN_SWITCH_INTERVAL, FlashWindow
from airken.ui.overlay import Overlay
from airken.ui.panel import ControlPanel
from airken.ui.tray import Tray, make_icon

URL = "https://192.168.100.23:8443/?t=Zk3q9xPqLm2vT8aRbN4cYw"


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication(sys.argv[:1])


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def record(signal):
    received = []
    signal.connect(lambda *args: received.append(args))
    return received


@pytest.fixture
def panel(app):
    widget = ControlPanel(Config())
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


@pytest.fixture
def overlay(app):
    widget = Overlay()
    widget.show()
    app.processEvents()
    yield widget
    widget.close()


def streaming(panel):
    panel.set_capture_status(CaptureStatus("streaming", URL, "", 1280, 720, 59.0))
    QApplication.processEvents()


def test_initial_state(panel):
    assert not panel.switch.isChecked()
    assert not panel.switch.isEnabled()  # sem câmera não há como ligar
    assert panel.stack.currentWidget() is panel.connect_page
    assert panel.minimumWidth() == 900 and panel.minimumHeight() == 620
    assert panel.switch.accessibleName()


def test_switch_signal_only_from_user(panel):
    toggles = record(panel.control_toggled)
    streaming(panel)
    panel.set_control_enabled(True)
    panel.set_control_enabled(False)
    assert toggles == []
    panel.switch.click()
    assert toggles == [(True,)]
    panel.set_capture_status(CaptureStatus("waiting", URL))
    assert panel.switch.isEnabled()  # desligar continua possível
    panel.switch.click()
    assert toggles[-1] == (False,)
    assert not panel.switch.isEnabled()


def test_buttons_and_busy(panel):
    calibrate = record(panel.calibrate_requested)
    latency = record(panel.latency_test_requested)
    streaming(panel)
    panel.calibrate_button.click()
    panel.latency_button.click()
    assert len(calibrate) == len(latency) == 1
    panel.set_busy("Baixando o modelo…")
    assert not panel.calibrate_button.isEnabled() and not panel.switch.isEnabled()
    panel.set_busy(None)
    assert panel.switch.isEnabled() and panel.busy_box.isHidden()


def test_calibration_and_cancel(panel):
    cancelled = record(panel.calibration_cancelled)
    streaming(panel)
    panel.set_calibration("top_left", 0.5, "Canto superior esquerdo")
    assert panel.calibration_box.isVisible()
    assert panel.calibration_bar.value() == 500
    assert not panel.calibrate_button.isEnabled()
    panel.cancel_button.click()
    assert len(cancelled) == 1 and panel.calibration_box.isHidden()
    panel.config.gestures.zone_x0, panel.config.gestures.zone_x1 = 0.2, 0.4
    panel.set_calibration("done", 1.0, "Pronto")
    assert panel.sensitivity_slider.value() == 100  # relê a zona calibrada
    assert panel.calibrate_button.isEnabled()


def test_settings_edit_config_debounced(panel):
    changes = record(panel.config_changed)
    panel.reload_config()
    wait(350)
    assert changes == []
    gestures = panel.config.gestures
    center = (gestures.zone_x0 + gestures.zone_x1) / 2
    for value in (10, 40, 100):
        panel.sensitivity_slider.setValue(value)
    panel.smoothing_slider.setValue(100)
    panel.speed_slider.setValue(100)
    panel.hand_combo.setCurrentIndex(panel.hand_combo.findData("left"))
    assert changes == []
    wait(450)
    assert len(changes) == 1
    assert gestures.zone_x1 - gestures.zone_x0 == pytest.approx(0.2)
    assert (gestures.zone_x0 + gestures.zone_x1) / 2 == pytest.approx(center)
    assert gestures.filter_min_cutoff == pytest.approx(0.3)
    assert gestures.scroll_speed == 3.0
    assert gestures.control_side == "left"


def test_close_flushes_pending_change(panel):
    changes, closing = record(panel.config_changed), record(panel.closing)
    panel.speed_slider.setValue(90)
    panel.close()
    assert len(changes) == 1 and len(closing) == 1


def test_qr_decodes(panel, app):
    cv2 = pytest.importorskip("cv2")
    panel.set_capture_status(CaptureStatus("waiting", URL))
    app.processEvents()
    image = panel.qr.grab().toImage().convertToFormat(QImage.Format.Format_Grayscale8)
    pixels = np.frombuffer(image.constBits(), np.uint8)
    pixels = pixels.reshape(image.height(), image.bytesPerLine())[:, : image.width()].copy()
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(pixels)
    assert decoded == URL


def test_preview_mirrors_image_and_accepts_hands(panel):
    streaming(panel)
    image = np.zeros((72, 128, 3), np.uint8)
    image[:, :10] = (255, 0, 0)  # faixa à esquerda deve aparecer à direita
    panel.set_preview(image, None)
    assert panel.preview.image.pixelColor(127, 30).red() == 255
    assert panel.preview.image.pixelColor(0, 30).red() == 0
    assert not panel.preview.grab().isNull()
    points = np.random.default_rng(0).random((21, 2), dtype=np.float32)
    hand = Hand("right", 0.9, points, np.zeros((21, 3), np.float32))
    for frame in (HandFrame(1, 0.0, 16 / 9, (hand,)), HandFrame(2, 0.0, 16 / 9)):
        panel.set_preview(image[:, ::-1], frame)  # array não contíguo também vale
        assert not panel.preview.grab().isNull()
    panel.set_capture_status(CaptureStatus("waiting", URL))
    assert panel.preview.image is None


def test_messages_and_stats(panel):
    panel.set_capture_status(CaptureStatus("error", "", "Porta ocupada"))
    assert panel.connect_message.text() == "Porta ocupada"
    assert not panel.copy_button.isEnabled()
    panel.show_error("Falhou")
    assert panel.error_box.isVisible()
    panel.set_stats(PipelineStats(58.0, 11.0, 20.0, "GPU"))
    assert panel.stat_values["delegate"].text() == "GPU"
    panel.set_emergency_available(True, "F12")
    assert panel.emergency_key.text() == "F12" and panel.emergency_key.isVisible()
    panel.set_emergency_available(False, "F12")
    assert not panel.emergency_key.isVisible()
    panel.set_latency_result("90 ms")
    assert panel.latency_label.text() == "90 ms"


def test_overlay_flags(overlay):
    flags = overlay.windowFlags()
    for flag in (
        Qt.WindowType.FramelessWindowHint,
        Qt.WindowType.WindowStaysOnTopHint,
        Qt.WindowType.WindowTransparentForInput,
        Qt.WindowType.WindowDoesNotAcceptFocus,
    ):
        assert flags & flag
    assert overlay.focusPolicy() == Qt.FocusPolicy.NoFocus
    area = overlay.screen().geometry()
    assert overlay.height() == area.height() - 1 and overlay.width() == area.width()


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("cursor", [None, (0.0, 0.0), (0.5, 0.5), (1.0, 1.0)])
def test_overlay_modes_paint_inside_dirty_region(overlay, mode, cursor):
    overlay.update_state(EngineState(mode, cursor, progress=0.6, pinch=0.5))
    image = overlay.grab().toImage()
    visible = mode is not Mode.IDLE and (cursor is not None or mode is Mode.ARMING)
    assert overlay.last_dirty.isEmpty() != visible
    assert not image.isNull()
    if visible:
        area = overlay.last_dirty.boundingRect()
        assert area.width() * area.height() < overlay.width() * overlay.height() / 4


def test_overlay_dirty_covers_old_and_new_position(overlay):
    overlay.update_state(EngineState(Mode.POINTING, (0.2, 0.2)))
    overlay.update_state(EngineState(Mode.POINTING, (0.8, 0.8)))
    width, height = overlay.width(), overlay.screen().geometry().height()
    for x, y in ((0.2, 0.2), (0.8, 0.8)):
        # O centro do cursor está na região mesmo sendo vazio no desenho.
        assert overlay.last_dirty.contains(QPoint(int(x * width), int(y * height)))
    assert not overlay.last_dirty.contains(overlay.rect().center())
    overlay.update_state(EngineState())
    assert not overlay.last_dirty.isEmpty()  # apaga o que estava lá
    overlay.update_state(EngineState(Mode.IDLE, (0.5, 0.5)))
    assert overlay.last_dirty.isEmpty()


def test_overlay_animation_stops(overlay):
    overlay.update_state(EngineState(Mode.PINCHING, (0.5, 0.5), pinch=1))
    overlay.update_state(EngineState(Mode.POINTING, (0.5, 0.5)))  # ondulação do clique
    overlay.flash("Janela maximizada")
    wait(500)
    assert not overlay._timer.isActive()
    wait(int((overlay_module.FLASH_HOLD + overlay_module.FLASH_FADE) * 1000))
    assert not overlay._timer.isActive() and overlay._flash is None


def test_win32_styles_signatures():
    import ctypes

    class Function:
        def __init__(self, result):
            self.result, self.calls = result, []

        def __call__(self, *args):
            self.calls.append(args)
            return self.result

    class User32:
        GetWindowLongPtrW = Function(0x8)
        SetWindowLongPtrW = Function(0)

    overlay_module.apply_win32_styles(1 << 40, User32)
    ((hwnd, index, style),) = User32.SetWindowLongPtrW.calls
    assert hwnd == 1 << 40 and index == -20
    assert style == 0x8 | overlay_module.EXTRA_STYLES
    assert User32.SetWindowLongPtrW.restype is ctypes.c_ssize_t
    assert ctypes.sizeof(User32.SetWindowLongPtrW.argtypes[0]) == ctypes.sizeof(ctypes.c_void_p)


def test_flash_waits_for_consent_and_limits_rate(app):
    window = FlashWindow()
    painted, started = record(window.painted), record(window.started)
    window.show()
    app.processEvents()
    window.set_bright(True)
    assert painted == []
    window.start_button.click()
    assert len(started) == 1
    for index in range(6):
        window.set_bright(index % 2 == 0)
        wait(250 if index < 2 else 20)
    wait(400)
    times = [t for _, t in painted]
    assert [bright for bright, _ in painted][:2] == [True, False]
    assert all(b - a >= MIN_SWITCH_INTERVAL - 0.005 for a, b in zip(times, times[1:], strict=False))
    window.close()


def test_flash_cancel(app):
    window = FlashWindow()
    cancelled = record(window.cancelled)
    window.show()
    window.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    )
    assert len(cancelled) == 1 and not window.isVisible()
    window.show()
    window.close()
    assert len(cancelled) == 1  # close() do programa não é desistência


def test_tray(app):
    tray = Tray()
    shown, toggled, quits = (
        record(tray.show_requested),
        record(tray.toggle_requested),
        record(tray.quit_requested),
    )
    for action in (tray.show_action, tray.toggle_action, tray.quit_action):
        action.trigger()
    assert len(shown) == len(toggled) == len(quits) == 1
    tray.set_control_enabled(True)
    assert tray.toggle_action.text() == "Desligar controle"
    assert not make_icon(True).isNull()
