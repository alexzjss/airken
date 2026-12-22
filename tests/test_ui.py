"""Testes da interface, fora da tela."""

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtCore import QEventLoop, QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtWidgets import QApplication

from airken.config import Config
from airken.types import CaptureStatus, EngineState, Hand, HandFrame, Mode, PipelineStats, Target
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
    train = record(panel.training_requested)
    latency = record(panel.latency_test_requested)
    streaming(panel)
    panel.train_button.click()
    panel.latency_button.click()
    assert len(train) == len(latency) == 1
    panel.set_busy("Baixando o modelo…")
    assert not panel.train_button.isEnabled() and not panel.switch.isEnabled()
    assert not panel.record_button.isEnabled()
    panel.set_busy(None)
    assert panel.switch.isEnabled() and panel.busy_box.isHidden()


def test_train_highlight_follows_profile(panel):
    assert panel.train_button.property("tone") == "primary"
    panel.config.gestures.trained = True
    panel.reload_config()
    assert panel.train_button.property("tone") == ""


def test_training_flow(panel):
    cancelled, requested = record(panel.training_cancelled), record(panel.training_requested)
    streaming(panel)
    for step in ("relax", "pinch", "middle", "scroll"):
        panel.set_training(step, 0.5, f"Passo {step}")
        QApplication.processEvents()
        assert panel.training.isVisible() and panel.preview.isVisible()
        assert not panel.tabs.isVisible()
        assert panel.training.message.text() == f"Passo {step}"
        assert panel.training.bar.value() == 500
    assert [tile.state for tile in panel.training.tiles] == ["done"] * 3 + ["current"]
    panel.training.cancel_button.click()
    assert len(cancelled) == 1 and panel.tabs.isVisible() and not panel.training.isVisible()

    panel.set_training("failed", 0.0, "")
    panel.training.retry_button.click()
    assert len(requested) == 1
    panel.training.cancel_button.click()  # "Fechar" não cancela nada
    assert len(cancelled) == 1 and not panel.training.isVisible()

    panel.set_training("done", 1.0, "")
    assert not panel.training.bar.isVisible()
    panel.set_training("", 0.0, "")
    assert not panel.training.isVisible()


def test_disconnect_cancels_training(panel):
    cancelled = record(panel.training_cancelled)
    streaming(panel)
    panel.set_training("pinch", 0.2, "")
    panel.set_capture_status(CaptureStatus("waiting", URL))
    assert len(cancelled) == 1 and panel.tabs.isVisible()


def test_recording_states(panel):
    toggled = record(panel.record_toggled)
    marks, folder = record(panel.mark_requested), record(panel.open_recordings_requested)
    streaming(panel)
    box = panel.dock.record
    panel.record_button.click()
    assert toggled == [(True,)] and not box.running.isVisible()  # quem decide é o app
    panel.set_recording(True, 83.9, 2340, 1)
    QApplication.processEvents()
    assert box.running.isVisible() and not panel.record_button.isVisible()
    assert box.time_label.text() == "Gravando 01:23"
    assert box.count_label.text() == "2.340 quadros · 1 marca"
    panel.set_mark_hotkey(True, "F9")
    assert box.mark_button.text() == "&Marcar problema (F9)"
    panel.set_mark_hotkey(False, "F9")
    assert "F9" not in box.mark_button.text()
    box.mark_button.click()
    box.stop_button.click()
    assert len(marks) == 1 and toggled[-1] == (False,)
    panel.set_recording(False, 90, 2500, 1)
    panel.set_recording_saved(r"C:\Users\x\AppData\sessao-1.jsonl")
    QApplication.processEvents()
    assert box.saved_label.text() == "Sessão salva:\nsessao-1.jsonl" and box.open_button.isVisible()
    box.open_button.click()
    assert len(folder) == 1 and panel.record_button.isVisible()


@pytest.mark.parametrize("shape", [(1280, 720), (720, 1280)])
def test_record_block_never_squeezed(panel, shape):
    panel.resize(900, 620)
    streaming(panel)
    panel.set_preview(np.zeros((*shape, 3), np.uint8), None)
    states = (
        lambda: panel.set_recording(True, 1, 30, 0),
        lambda: (panel.set_recording(False, 2, 60, 0), panel.set_recording_saved("/x/s.jsonl")),
    )
    box = panel.dock.record
    for change in states:
        change()
        QApplication.processEvents()
        for widget in (box.stop_button, box.open_button, panel.record_button):
            if widget.isVisible():
                assert widget.height() >= widget.minimumSizeHint().height()


def test_recording_can_be_stopped_without_video(panel):
    toggled = record(panel.record_toggled)
    streaming(panel)
    panel.set_recording(True, 1, 10, 0)
    panel.set_capture_status(CaptureStatus("waiting", URL))
    assert panel.recording_box.isVisible()
    panel.banner_stop_button.click()
    assert toggled == [(False,)]
    panel.set_recording(False, 1, 10, 0)
    assert not panel.recording_box.isVisible()


def test_low_fps_hint_has_hysteresis(panel):
    def at(fps):
        panel.set_capture_status(CaptureStatus("streaming", URL, "", 720, 1280, fps))
        QApplication.processEvents()
        return panel.dock.hint.isVisible()

    assert not at(30) and at(24) and "24 quadros" in panel.dock.hint.text()
    assert at(27.4) and not at(28) and not at(27.4)


def test_settings_edit_config_debounced(panel):
    changes = record(panel.config_changed)
    panel.reload_config()
    wait(350)
    assert changes == []
    config = panel.config
    panel.sliders["pointer_speed"].setValue(250)
    panel.sliders["smoothing"].setValue(100)
    panel.sliders["magnet"].setValue(0)
    panel.sliders["predict_ms"].setValue(45)
    panel.sliders["scroll_inertia"].setValue(200)
    panel.sliders["scroll_speed"].setValue(300)
    panel.hand_combo.setCurrentIndex(panel.hand_combo.findData("left"))
    panel.gestures_page.cards["body"].switch.click()
    assert changes == []
    wait(450)
    assert len(changes) == 1
    assert config.gestures.pointer_speed == 2.5 and config.gestures.smoothing == 1.0
    assert config.assist.magnet == 0 and panel.slider_values["magnet"].text() == "Desligado"
    assert config.assist.predict_ms == 45 and config.assist.scroll_inertia == 2.0
    assert config.gestures.scroll_speed == 3.0 and config.gestures.control_side == "left"
    assert config.big.body is True and config.big.palm is True


def test_restore_defaults_keeps_training(panel):
    gestures = panel.config.gestures
    gestures.trained, gestures.pinch_closed, gestures.pointer_speed = True, 0.4, 2.0
    panel.config.assist.magnet, panel.config.big.head = 0.0, False
    panel.reload_config()
    panel.defaults_button.click()
    assert gestures.pointer_speed == 1.0 and panel.sliders["pointer_speed"].value() == 100
    assert panel.config.assist.magnet == 0.6 and panel.config.big.head
    assert gestures.trained and gestures.pinch_closed == 0.4


def test_close_flushes_pending_change(panel):
    changes, closing = record(panel.config_changed), record(panel.closing)
    panel.sliders["scroll_speed"].setValue(90)
    panel.close()
    assert len(changes) == 1 and len(closing) == 1


@pytest.mark.parametrize("size", [(900, 620), (1400, 900)])
def test_layout_follows_phone_rotation(panel, size):
    panel.resize(*size)
    streaming(panel)
    page, preview, dock = panel.live_page, panel.preview, panel.dock
    portrait = np.zeros((1280, 720, 3), np.uint8)
    landscape = np.zeros((720, 1280, 3), np.uint8)
    for image in (portrait, landscape, portrait, landscape):
        panel.set_preview(image, None)
        # Sem processar eventos: a troca já vale para a próxima pintura.
        tall = image.shape[0] > image.shape[1]
        if tall:
            assert dock.x() >= preview.geometry().right()
            assert preview.height() == page.height()
        else:
            assert dock.y() >= preview.geometry().bottom()
        QApplication.processEvents()
        assert panel.size().toTuple() == size
        for child in (preview, dock):
            assert page.rect().contains(child.geometry())
        assert dock.height() >= dock.minimumSizeHint().height()
        shown = preview.image_rect()
        assert shown.width() * shown.height() > 0.25 * page.width() * page.height()
    for image in (portrait, landscape):
        panel.set_preview(image, None)
        panel.set_training("pinch", 0.5, "Junte o polegar e o indicador")
        QApplication.processEvents()
        assert panel.size().toTuple() == size
        assert panel.training.x() >= preview.geometry().right()
        assert panel.training.width() >= panel.training.minimumSizeHint().width()
        assert page.rect().contains(panel.training.geometry())
        assert page.rect().contains(preview.geometry())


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


def test_overlay_target_highlight(overlay):
    target = Target(0.2, 0.2, 0.6, 0.6, "button")
    overlay.update_target(target)
    wait(200)
    assert not overlay._timer.isActive()
    area = overlay.screen().geometry()

    def point(x, y):
        return QPoint(int(x * area.width()), int(y * area.height()))

    assert overlay.last_dirty.contains(point(0.2, 0.4))  # a borda
    assert not overlay.last_dirty.contains(point(0.4, 0.4))  # o miolo nunca
    image = overlay.grab().toImage()
    edge = point(0.2, 0.4)
    assert any(image.pixelColor(edge.x() - d, edge.y()).alpha() > 100 for d in range(3, 7))
    overlay.update_target(None)
    wait(200)
    assert overlay._highlight is None and not overlay._timer.isActive()
    overlay.update_target(target)
    overlay.update_state(EngineState(Mode.POINTING, (0.5, 0.5)))
    overlay.update_state(EngineState())  # sem controle, o realce some
    wait(200)
    assert overlay._highlight is None


def test_overlay_recording_and_paused(overlay):
    overlay.set_recording(True)
    spot = QPoint(overlay.width() // 2 + overlay_module.RECORD_X, overlay_module.BEACON_Y)
    assert overlay.last_dirty.contains(spot)
    overlay.set_paused(True)
    overlay.flash("Janela maximizada")
    assert not overlay._paused_rect().intersects(overlay._flash_rect())
    assert overlay.grab().toImage().pixelColor(spot).red() > 200
    overlay.set_recording(False)
    overlay.set_paused(False)
    assert overlay._paused_rect() is None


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


def test_trail_follows_fast_moves_and_fades(overlay):
    overlay.update_state(EngineState(Mode.POINTING, (0.2, 0.2)))
    overlay.update_state(EngineState(Mode.POINTING, (0.7, 0.7)))
    now = time.perf_counter()
    assert len(overlay._trail_lines(now)) == 1
    dirty = overlay.last_dirty
    area = sum(r.width() * r.height() for r in dirty)
    assert area < overlay.width() * overlay.height() / 4  # não a caixa inteira da diagonal
    wait(300)
    assert not overlay._trail_lines(time.perf_counter())
    overlay.update_state(EngineState(Mode.POINTING, (0.7002, 0.7)))
    assert not overlay._trail_lines(time.perf_counter())  # devagar não deixa rastro
    overlay.update_state(EngineState())


def test_beacon_and_hint(overlay):
    spot = QPoint(overlay.width() // 2, overlay_module.BEACON_Y)
    for state in overlay_module.BEACONS:
        overlay.set_beacon(state)
        assert overlay.last_dirty.contains(spot)
        overlay.grab()
    overlay.set_hint("Feche a mão para cancelar")
    assert overlay._hint_rect() is not None
    overlay.grab()
    overlay.set_hint("")
    overlay.set_beacon("")
    assert overlay._hint_rect() is None and overlay._region().isEmpty()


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
    overlay.show_trail = False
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


# --- menus ---


def every_view():
    from airken.stage import cards, menus
    from airken.types import Option, StageView

    apps = [Option(f"app:{name}", name, path=f"C:/{name}.exe") for name in ("Zen", "Word")]
    box = Target(0.1, 0.1, 0.12, 0.12)
    return {
        "ring": StageView("ring", options=menus.main_menu(apps, True), selected=2, hand=(0.5, 0)),
        "grid": StageView("grid", options=tuple(apps), selected=1, boxes=cards(2)),
        "empty": StageView("grid", "Nenhuma janela"),
        "labels": StageView("labels", boxes=(box, box), selected=0),
        "zone": StageView("zone", "Metade esquerda", boxes=(box,)),
        "ask": StageView("ask", "Enviar? " * 30, progress=0.5),
        "listen": StageView("listen", "Ouvindo…"),
    }


def test_every_menu_paints_and_the_window_hides_when_done(app):
    from airken.types import StageView
    from airken.ui.stage import StageWindow

    window = StageWindow(app.primaryScreen())
    for name, view in every_view().items():
        window.set_view(view)
        assert window.isVisible()
        image = window.grab().toImage()
        x, y = (0.11, 0.11) if name in ("labels", "zone") else (0.5, 0.5)
        x, y = {"ask": (0.5, 0.32), "listen": (0.5, 0.84)}.get(name, (x, y))
        spot = image.pixelColor(int(x * image.width()), int(y * image.height()))
        assert spot.alpha() > 0, name
    window.set_view(StageView())
    assert not window.isVisible()


def test_menus_never_take_clicks_or_focus(app):
    from airken.ui.stage import Lens, StageWindow

    for window in (StageWindow(app.primaryScreen()), Lens()):
        flags = window.windowFlags()
        assert flags & Qt.WindowType.WindowTransparentForInput
        assert flags & Qt.WindowType.WindowDoesNotAcceptFocus


@pytest.mark.parametrize("cursor", [(0.5, 0.5), (0.0, 0.0), (1.0, 1.0)])
def test_lens_stays_on_screen_and_off_what_it_shows(app, cursor):
    from airken.ui.stage import Lens

    lens, screen = Lens(), app.primaryScreen()
    x, y = cursor
    lens.aim(screen, cursor, Target(x, y, x + 0.01, y + 0.01))
    area = screen.geometry()
    assert area.contains(lens.geometry())
    spot = QPoint(int(x * area.width()), int(y * area.height()))
    assert not lens.geometry().adjusted(-36, -36, 36, 36).contains(spot)
    lens.close()


def test_shortcut_pose_and_voice_settings(panel):
    changed, voice = record(panel.config_changed), record(panel.voice_changed)
    cards = panel.gestures_page.cards
    assert cards["ring"].switch.isChecked()
    cards["ring"].switch.click()
    combo = cards["horns"].combos["horns"]
    combo._on_activated(combo.findData("key:mute"))
    panel.voice_switch.click()
    wait(400)
    config = panel.config
    assert not config.stage.ring and config.stage.horns == "key:mute" and config.voice.enabled
    assert changed and voice
    panel.set_voice_status("Pronta.")
    assert not panel.voice_status.isHidden()
    panel.defaults_button.click()
    assert config.stage.ring and config.stage.horns == "key:mute"


def test_sounds_are_short_and_quiet(tmp_path):
    import wave

    from airken.ui.sounds import TONES, write_sounds

    write_sounds(tmp_path)
    for name in TONES:
        with wave.open(str(tmp_path / f"{name}.wav")) as file:
            samples = np.frombuffer(file.readframes(file.getnframes()), "<i2")
            longest = 0.7 if name == "alarm" else 0.15  # o do timer chama quem está longe
            assert 0 < file.getnframes() / file.getframerate() < longest
            assert 0 < np.abs(samples).max() < 0.2 * 32767


def test_window_cards_show_their_picture_and_forget_it(app):
    from airken.stage import cards
    from airken.types import Option, StageView
    from airken.ui.stage import StageWindow

    window = StageWindow(app.primaryScreen())
    image = QImage(48, 30, QImage.Format.Format_RGB32)
    image.fill(0xFFFF0000)
    options = (Option("win:7", "Editor", window=7), Option("win:8", "Notas", window=8))
    window.set_view(StageView("grid", "Janelas", options=options, selected=0, boxes=cards(2)))
    window.set_thumb(7, image)
    box = window._box(cards(2)[0])
    assert window.grab().toImage().pixelColor(box.center().toPoint()).red() > 200
    window.set_view(StageView())
    assert not window._thumbs
    window.close()


def test_every_menu_icon_exists():
    from airken.stage import menus
    from airken.types import Option
    from airken.ui import icons

    options = [value for value in vars(menus).values() if isinstance(value, Option)]
    options += [
        *menus.QUICK_MENU,
        *menus.ELSEWHERE,
        *(o for row in menus.BY_SCENE.values() for o in row),
    ]
    missing = {option.glyph for option in options if option.glyph} - set(icons.SHAPES)
    assert not missing
    for name in icons.SHAPES:
        assert icons._drawing(name, "#ffffff").isValid(), name


def test_walking_focus_shows_the_outline_instead_of_the_hand(app):
    overlay = Overlay()
    points = np.random.default_rng(1).random((21, 2)) * 0.2 + 0.4
    state = EngineState(Mode.POINTING, (0.5, 0.5), step=True)
    overlay.update_state(state)
    overlay.set_hand(points)
    assert overlay._shows_hand()  # ainda não há elemento: a mão mostra onde se está
    overlay.update_target(Target(0.45, 0.45, 0.55, 0.55))
    assert overlay._focused and not overlay._shows_hand()
    overlay.grab()
