"""Ponto de entrada: monta os módulos e liga a interface ao pipeline."""

from __future__ import annotations

import json
import logging
import math
import signal
import sys
import threading
import time
from dataclasses import asdict, replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

import numpy as np

from airken import __version__
from airken.companion import Companion
from airken.config import Config, data_dir
from airken.desktop import create_desktop, cursor_position, set_dpi_awareness
from airken.desktop.activity import seconds_since_input
from airken.desktop.machine import Machine
from airken.desktop.room import create_room
from airken.desktop.shell import create_shell
from airken.desktop.targets import create_target_source

# Precisa vir antes do Qt criar qualquer janela.
set_dpi_awareness()

from PySide6.QtCore import (  # noqa: E402
    QBuffer,
    QByteArray,
    QIODevice,
    QObject,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDesktopServices, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from airken import cheat, sorting  # noqa: E402
from airken.around import Around, Pin  # noqa: E402
from airken.assistant import Assistant  # noqa: E402
from airken.capture import CaptureServer  # noqa: E402
from airken.catalog import BY_ID, Gesture  # noqa: E402
from airken.context.watcher import create_context_watcher  # noqa: E402
from airken.desktop.hotkey import EmergencyHotkey  # noqa: E402
from airken.desktop.keys import KeyWatcher  # noqa: E402
from airken.eyes import Sight  # noqa: E402
from airken.games import GAMES  # noqa: E402
from airken.gestures.habit import Habit  # noqa: E402
from airken.gestures.training import TrainingStatus  # noqa: E402
from airken.hints import Hints  # noqa: E402
from airken.macro import Press, Recording, Runner  # noqa: E402
from airken.mine import Mine  # noqa: E402
from airken.objects import scan, solid  # noqa: E402
from airken.objects.tray import Item, files_item, image_item, text_item  # noqa: E402
from airken.objects.tray import Tray as Bin  # noqa: E402
from airken.offers import Downloads, Offer, Offers, target_of  # noqa: E402
from airken.output import OutputDriver  # noqa: E402
from airken.output.places import Places  # noqa: E402
from airken.pipeline import Pipeline, Snapshot  # noqa: E402
from airken.reminders import Reminders  # noqa: E402
from airken.remote import create_remote  # noqa: E402
from airken.routines import Routines  # noqa: E402
from airken.session import SessionRecorder  # noqa: E402
from airken.sighted import SightTutorial  # noqa: E402
from airken.stage import Stage  # noqa: E402
from airken.stage.menus import option_of  # noqa: E402
from airken.stage.viewer import Model  # noqa: E402
from airken.startup import set_start_with_windows, wants_tray  # noqa: E402
from airken.tutorial import Tutorial  # noqa: E402
from airken.types import (  # noqa: E402
    CaptureStatus,
    Context,
    EngineState,
    FrameSlot,
    Mode,
    Option,
    Scene,
    StageView,
    Target,
)
from airken.ui import theme  # noqa: E402
from airken.ui.actions import name_of  # noqa: E402
from airken.ui.card import CardWindow  # noqa: E402
from airken.ui.carrier import Carrier  # noqa: E402
from airken.ui.eyes import EyesWindow  # noqa: E402
from airken.ui.flash import FlashWindow  # noqa: E402
from airken.ui.game import GameWindow  # noqa: E402
from airken.ui.gestures import as_card  # noqa: E402
from airken.ui.lessons import SightLessons  # noqa: E402
from airken.ui.objects import ScanWindow, TrayWindow  # noqa: E402
from airken.ui.overlay import Overlay  # noqa: E402
from airken.ui.panel import ControlPanel  # noqa: E402
from airken.ui.scenes import HubInfo  # noqa: E402
from airken.ui.screens import controlled_screen, ordered_screens  # noqa: E402
from airken.ui.sounds import Sounds  # noqa: E402
from airken.ui.stage import Lens, StageWindow  # noqa: E402
from airken.ui.tray import Tray, make_icon  # noqa: E402
from airken.update import PAGE, Release, Updater  # noqa: E402
from airken.usage import Usage  # noqa: E402
from airken.vision.body import BodyTracker  # noqa: E402
from airken.vision.latency import FlashLatencyMeter  # noqa: E402
from airken.vision.model import ensure_model  # noqa: E402
from airken.vision.tracker import HandTracker  # noqa: E402
from airken.voice import BRIDGE, Voice  # noqa: E402
from airken.voice.speaker import Speaker  # noqa: E402

VK_F9 = 0x78

log = logging.getLogger("airken")

POLL_MS, POLL_IDLE_MS = 8, 33  # com a mão na tela; sem ela
PREVIEW_SECONDS = 1 / 24
STATS_SECONDS = 0.5
CLICK_MS = 160  # do clique no campo até colar nele
SCAN_SECONDS = 0.12
MEDIA_PAUSED = 60.0  # s
PLAY = "act:play_pause"
SHOT_AFTER = 120  # ms até a moldura sair da tela
PRESENCE_SECONDS = 0.3
SEEN_FRESH = 3.0  # s; sem notícia mais nova da câmera, não se sabe se há alguém
LENS_WAIT, LENS_SECONDS = 0.25, 0.1  # s parado para abrir a lupa; s entre imagens dela
LENS_STILL = 0.004  # alturas de tela
LENS_TINY = 22  # px lógicos
PICTURES = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif")
PICTURE_SIDE = 1600  # px; maior que isto só gastaria memória no visualizador
CHECK_SECONDS = 180.0
MOST_PEOPLE = 3
USAGE_SECONDS = 60.0
TUNED_FOR = 120.0  # s em que ligar de novo não repete o ajuste do olhar
LATENCY_FLASHES = 24
LATENCY_MAX_SECONDS = 45


class App(QObject):
    # Sinais trazem para a thread do Qt o que chega de outras threads.
    capture_status = Signal(object)
    emergency = Signal()
    marked = Signal()
    said = Signal(str)
    voice_status = Signal(str)
    thumbed = Signal(int, object)
    noticed = Signal(object)
    object_asked = Signal(str)
    repeated = Signal(object)
    macro_wanted = Signal(object)
    folder_found = Signal(str)
    place_asked = Signal(str, str)
    said = Signal(str)
    received = Signal(str, str, object)
    scanned = Signal(object)
    speak_chosen = Signal(bool)
    model_ready = Signal(object)
    update_found = Signal(object)
    update_status = Signal(str)
    update_done = Signal(str)

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        theme.apply(config.look)
        self.slot = FrameSlot()
        self.recorder = SessionRecorder()
        self._sighting: EyesWindow | None = None
        self._was_on = False  # o controle, antes de medir o olhar
        self._quick, self._tuned_t = False, -math.inf
        self.sight = Sight(data_dir() / "eyes.json")
        if config.gestures.move == "eyes" and not self.sight.ready:
            config.gestures.move = "hand"
        self.body = BodyTracker(face=self._needs_face(), pose=self._needs_pose())
        self._set_reading()
        # Nesta ordem: na primeira vez os dois geram os mesmos módulos do UI Automation.
        self.targets = create_target_source(config.desktop)
        self.context = create_context_watcher()
        self.shell = create_shell(config.desktop, data_dir() / "menus.json")
        self.places = Places(data_dir() / "places.json", self.shell.front)
        self.places.enabled = config.assist.usual
        self.habit = Habit(data_dir() / "habit.json")
        self.desktop = OutputDriver(
            create_desktop(config.desktop),
            config.assist,
            self.targets,
            on_click=self._on_click,
            places=self.places,
        )
        self.shell.on_message = self.said.emit
        self.stage = Stage(self.shell, self.targets, config.stage)
        self.stage.usual = self.places.scorer
        self.sounds = Sounds(data_dir() / "sounds")
        self.sounds.enabled = config.stage.sounds
        self.stage.on_sound = self.sounds.play
        self.voice = Voice(lambda event: self.assistant.on_event(event))
        self.room = create_room()
        self.speaker = Speaker()
        self.speaker.enabled = config.voice.speak
        self.companion = Companion(
            config,
            self.room,
            Reminders(data_dir() / "reminders.json"),
            self.speaker,
            self.noticed.emit,
            self.said.emit,
            self.sounds.play,
        )
        self.assistant = Assistant(
            self.stage, self.shell, self.voice, self.said.emit, companion=self.companion
        )
        self.assistant.on_speak = self.speak_chosen.emit
        self.assistant.on_status = self.voice_status.emit
        self.mine = Mine(data_dir() / "mine.json", self.shell.front_exe)
        self.stage.size = theme.SCALE
        self.stage.rings = self._ring_of
        self.runner = Runner(self._act, self.shell.front_exe, self.said.emit)
        self.shell.on_macro = self._on_macro
        self.assistant.macros = lambda: [(macro.id, macro.name) for macro in self.mine.macros]
        self._recorded: Recording | None = None  # existe enquanto se grava uma macro
        self._recorded_app = ""
        self._inside = True  # o airken é a janela em uso
        self.keys = KeyWatcher(self._on_key)
        self.hints = Hints(data_dir() / "hints.json")
        self.hints.enabled = config.stage.hints
        self.usage = Usage(data_dir() / "usage.json")
        self.usage.enabled = config.stage.usage
        self.stage.cheat = self._cheat
        self.pipeline = Pipeline(
            self.slot,
            self._make_tracker,
            self.desktop,
            config.gestures,
            self.recorder,
            lambda: cursor_position(config.desktop),
            config.big,
            self.body,
            self.context,
            seconds_since_input,
            self.stage,
            self._on_pose,
            self.hints,
            self.habit,
            lambda side: self.shell.run(f"look:{side}"),
            self.mine,
            lambda resting: self.capture.rest(resting),
            lambda: self.config.vision.economy,
            config.comfort,
            self.usage,
            config.eyes,
        )
        self.offers = self.pipeline.offers = Offers()
        self.offers.enabled = config.stage.offers
        self.routines = Routines(data_dir() / "routines.json", self.repeated.emit)
        self.routines.enabled = config.stage.routines
        self.shell.on_ran = self._on_ran
        self.repeated.connect(self._on_repeated, Qt.ConnectionType.QueuedConnection)
        self.macro_wanted.connect(self._make_macro, Qt.ConnectionType.QueuedConnection)
        self.folder_found.connect(self._open_album, Qt.ConnectionType.QueuedConnection)
        self.place_asked.connect(self._on_place, Qt.ConnectionType.QueuedConnection)
        self.around = Around(data_dir() / "around.json")
        self._paused_since: float | None = None
        self.remote = create_remote()
        self.updater = Updater(
            data_dir() / "update",
            self.update_found.emit,
            self.update_status.emit,
            self.update_done.emit,
        )
        places = QStandardPaths.StandardLocation
        folder = QStandardPaths.writableLocation(places.DownloadLocation) or str(data_dir())
        self.capture = CaptureServer(
            config.capture,
            self.slot,
            self.capture_status.emit,
            self.received.emit,
            Path(folder) / "airken",
            self.remote.handle,
            self.remote.release,
        )
        self.capture.sharp = config.gestures.move == "eyes" and config.eyes.sharp
        self.downloads = Downloads(Path(folder), self._on_download)
        self._allow_pad()
        self.bin = Bin()
        self.stage.tray = self.bin.options
        self.stage.on_object = self.assistant.on_object = self.object_asked.emit
        self.hotkey = EmergencyHotkey(self._on_hotkey)
        # Só existe durante a gravação, para não tomar o F9 dos outros programas.
        self.mark_hotkey: EmergencyHotkey | None = None
        self._marks = 0
        self._emergency_pending = False
        # Depois de um F8 ou de desligar à mão, só a própria pessoa liga de novo.
        self._may_autostart = True
        self._autostart = False

        self.panel = ControlPanel(config, self.mine, self.shell)
        self.panel.setWindowIcon(make_icon(False))
        self.overlay = Overlay(controlled_screen(config.desktop.monitor))
        self.stage_window = StageWindow(controlled_screen(config.desktop.monitor))
        self.overlay.show_trail = config.stage.trail
        self.thumbed.connect(self.stage_window.set_thumb, Qt.ConnectionType.QueuedConnection)
        self._thumbs_for: tuple = ()
        self.machine = Machine()
        self.stage_window.scenes.hub = lambda: HubInfo(self.companion.card(), self.machine.load())
        self._model = Model()
        self.stage.model = lambda: self._model
        self.model_ready.connect(self._on_model, Qt.ConnectionType.QueuedConnection)
        self._hand_from: object = None
        self.card = CardWindow(controlled_screen(config.desktop.monitor), self.companion.card)
        self.noticed.connect(self.card.show_notice, Qt.ConnectionType.QueuedConnection)
        self.speak_chosen.connect(self._on_speak, Qt.ConnectionType.QueuedConnection)
        self.stage_window.ink = self.stage.ink
        self.tray_window = TrayWindow(controlled_screen(config.desktop.monitor))
        self.scan_window = ScanWindow(controlled_screen(config.desktop.monitor))
        self.carrier = Carrier(
            QApplication.clipboard(),
            self._to_desktop,
            self.bin,
            show=lambda: self.tray_window.show_items(self.bin.items, self.carrier.held),
            carrying=lambda on: setattr(self.stage, "carrying", on),
            flash=self.overlay.flash,
            sound=self.sounds.play,
            send=self.capture.send,
            view=self._view,
            parent=self,
        )
        self.object_asked.connect(self._on_object, Qt.ConnectionType.QueuedConnection)
        self.received.connect(self._on_received, Qt.ConnectionType.QueuedConnection)
        self.scanned.connect(self._on_scanned, Qt.ConnectionType.QueuedConnection)
        self._scan: threading.Event | None = None  # existe enquanto a câmera procura um papel
        self._presence_at = 0.0
        self._stood_down = False  # F8: ninguém é observado até o controle ligar de novo
        self.lens = Lens()
        self._lens_spot = (0.0, 0.0)
        self._lens_since = self._lens_at = 0.0
        self.tray = Tray(self.panel)
        self._tutorial: Tutorial | None = None
        self._game: GameWindow | None = None
        self._lessons: SightLessons | None = None
        self.panel.eyes_requested.connect(self._calibrate)
        self.panel.custom_page.progress.usage = self.usage
        self.pipeline.sight = self.sight
        self.pipeline.around, self.pipeline.on_place = self.around, self.place_asked.emit
        self.said.connect(self.overlay.flash, Qt.ConnectionType.QueuedConnection)
        self.pipeline.playing = lambda: (track := self.room.track) is not None and track.playing
        self.panel.custom_page.progress.play_requested.connect(self._play)
        self.panel.custom_page.progress.fix_requested.connect(self._fix_slip)
        self.stage_window.gesture = self._gesture
        self._practising = False
        self._record_at = 0.0
        self._used_at = time.perf_counter()
        self._overlay_state = EngineState()
        self._overlay_target: Target | None = None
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
        self.panel.control_toggled.connect(self._choose_control)
        self.marked.connect(self._on_mark, Qt.ConnectionType.QueuedConnection)
        self.panel.training_requested.connect(lambda: self._train())
        self.panel.comfort_requested.connect(lambda: self._train(comfort=True))
        self.panel.training_cancelled.connect(self.pipeline.cancel_training)
        self.panel.setup.practice_requested.connect(self._practise)
        self.panel.setup.sight_requested.connect(self._calibrate)
        self.panel.setup.skip_requested.connect(lambda: self._tutorial and self._tutorial.skip())
        self.panel.setup.back_requested.connect(lambda: self._tutorial and self._tutorial.back())
        self.panel.record_toggled.connect(self._set_recording)
        self.panel.mark_requested.connect(self._on_mark)
        self.panel.open_recordings_requested.connect(self._open_recordings)
        self.panel.latency_test_requested.connect(self._start_latency)
        self.panel.config_changed.connect(self._on_config)
        self.panel.startup_changed.connect(self._on_startup)
        self.panel.voice_changed.connect(self._on_voice)
        self.said.connect(self.overlay.flash, Qt.ConnectionType.QueuedConnection)
        self.voice_status.connect(self.panel.set_voice_status, Qt.ConnectionType.QueuedConnection)
        self.panel.routine_requested.connect(self._on_routine)
        self.panel.macro_requested.connect(self._on_macro)
        self.panel.macro_record_toggled.connect(self._record_macro)
        self.panel.look_changed.connect(self._on_look)
        self.panel.forget_requested.connect(self._forget_phones)
        self.panel.closing.connect(QApplication.quit)
        self.panel.learnt_undone.connect(self._on_undo_learnt)
        self.panel.learn_again_requested.connect(self._on_learn_again)
        self.panel.update_requested.connect(self.updater.install)
        self.panel.update_check_requested.connect(self._check_update)
        queued = Qt.ConnectionType.QueuedConnection
        self.update_found.connect(self._on_update, queued)
        self.update_status.connect(self._on_update_status, queued)
        self.update_done.connect(self._on_updated, queued)
        self.tray.show_requested.connect(self._show_panel)
        self.tray.toggle_requested.connect(self._toggle)
        self.tray.quit_requested.connect(QApplication.quit)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._poll)

    def start(self, hidden: bool = False) -> None:
        self._apply_screen()
        self.desktop.start()
        self.shell.start()
        self.room.start()
        self.downloads.start()
        self.body.presence = self._watches()
        if self.config.voice.enabled:
            self._on_voice()
        self.hotkey.start()
        self.panel.set_emergency_available(self.hotkey.registered, "F8")
        if not hidden:
            self.panel.show()
            if not self.config.setup.done:
                self.panel.start_setup()
        self.overlay.show()
        self.tray.show()
        self.body.start()
        self.pipeline.start()
        self.capture.start()
        self.updater.set_enabled(self.config.startup.updates)
        self._timer.start(POLL_IDLE_MS)

    def stop(self) -> None:
        self.pipeline.set_enabled(False)  # fechar a gravação pode demorar
        self._timer.stop()
        self.updater.close()
        self._set_recording(False)
        self.pipeline.stop()
        self.body.close()
        self.capture.stop()
        self.hotkey.stop()
        self.runner.stop()
        self.keys.stop()
        self.voice.close()
        self.speaker.close()
        self.room.close()
        self.downloads.close()
        self.shell.close()
        self.desktop.close()
        if self.targets:
            self.targets.close()
        if self.context:
            self.context.close()
        self.tray.hide()
        self.overlay.close()
        self.stage_window.close()
        self.lens.close()
        self.card.close()
        self._stop_scan()
        self.carrier.close()
        self.tray_window.close()
        self.scan_window.close()
        self.hints.save()
        self.usage.save()
        self.habit.save()
        self.places.save()
        self.sight.save()
        self.config.save()

    def _make_tracker(self, busy) -> HandTracker:
        def progress(done: float) -> None:
            busy(f"Baixando o modelo de mãos… {done:.0%}")

        path = ensure_model(progress)
        busy("Preparando o rastreamento…")
        return HandTracker(self.config.vision, path)

    # --- controle ---

    def _set_control(self, enabled: bool) -> None:
        self.pipeline.set_enabled(enabled and self._streaming and not self._emergency_pending)
        self._show_control(self.pipeline.snapshot().enabled)

    def _choose_control(self, enabled: bool) -> None:
        self._may_autostart = enabled
        self._stood_down = self._stood_down and not enabled
        self._set_control(enabled)
        self._offer_eyes()
        if enabled and self.config.gestures.move == "eyes" and self.config.eyes.tune:
            self._tune_eyes()

    def _tune_eyes(self) -> None:
        """Três pontos ao ligar: o celular e a cadeira nunca ficam no mesmo lugar."""
        if time.perf_counter() - self._tuned_t < TUNED_FOR or not self.sight.ready:
            return
        if self.pipeline.snapshot().enabled:
            self._calibrate(quick=True)

    def _offer_eyes(self) -> None:
        """Uma vez só, com o vídeo já chegando: os gestos grandes partem do olhar."""
        setup, gestures = self.config.setup, self.config.gestures
        if setup.eyes or gestures.move != "hand" or self.config.comfort.head != "off":
            return
        if self.pipeline.snapshot().enabled:
            setup.eyes = True
            self._calibrate()

    def _show_control(self, enabled: bool) -> None:
        self.panel.set_control_enabled(enabled)
        self.tray.set_control_enabled(enabled)

    def _toggle(self) -> None:
        self._choose_control(not self.pipeline.snapshot().enabled)

    def _on_hotkey(self) -> None:
        # Direto da thread do atalho: a parada não depende da interface responder.
        self._emergency_pending = True
        self.pipeline.set_enabled(False)
        self.runner.stop()
        self.remote.release()
        self.capture.drop_pads()
        self.assistant.cancel()
        self.offers.clear()
        self.emergency.emit()

    def _on_emergency(self) -> None:
        # De novo: um clique em "ligar" anterior ao F8 pode ter passado na frente.
        self.pipeline.set_enabled(False)
        self._emergency_pending = False
        self._may_autostart = False
        self._stood_down = True
        self._stop_scan()
        self.carrier.put_down()
        self.companion.stand_down()
        self._show_control(False)
        self.overlay.flash("Controle parado")

    def _show_panel(self) -> None:
        self.panel.showNormal()
        self.panel.raise_()
        self.panel.activateWindow()

    def _on_capture(self, status: CaptureStatus) -> None:
        was_streaming, self._streaming = self._streaming, status.phase == "streaming"
        self.panel.set_paired(self.capture.paired)
        self.panel.set_capture_status(status)
        if self._streaming and not was_streaming:
            self._autostart = self.config.startup.control_on_connect and self._may_autostart
        if was_streaming and not self._streaming:
            # Só volta sozinho se a pessoa pediu isso nos ajustes.
            self._set_control(False)
            if self._flash:
                self._end_latency("O celular desconectou durante o teste.")

    def _on_config(self) -> None:
        self.config.save()
        self.pipeline.set_gestures(self.config.gestures)
        stage = self.config.stage
        self.sounds.enabled = stage.sounds
        self.hints.enabled = stage.hints
        self.usage.enabled = stage.usage
        self.offers.enabled = stage.offers
        self.routines.enabled = stage.routines
        if not stage.offers:
            self.offers.clear()
        self.places.enabled = self.config.assist.usual
        self.overlay.show_trail = stage.trail
        self.body.set_enabled(self._needs_face(), self._needs_pose())
        self._set_reading()
        self._allow_pad()
        self.body.presence = self._watches()
        self.speaker.enabled = self.config.voice.speak
        self.capture.sharp = self.config.gestures.move == "eyes" and self.config.eyes.sharp
        self._apply_screen()

    def _needs_face(self) -> bool:
        big = self.config.big
        head = self.config.comfort.head != "off"
        eyes = self.config.gestures.move == "eyes" or self._sighting is not None
        return big.head or big.body or head or eyes or self.config.stage.gaze or self._watches()

    def _needs_pose(self) -> bool:
        big, eyes = self.config.big, self.config.gestures.move == "eyes"
        return big.body or self.config.comfort.owner or (eyes and big.arms)

    def _set_reading(self) -> None:
        comfort = self.config.comfort
        eyes = self.config.gestures.move == "eyes" or self._sighting is not None
        people = MOST_PEOPLE if comfort.owner else 1
        self.body.set_reading(comfort.head != "off", people, eyes)

    def _allow_pad(self) -> None:
        allowed = self.config.comfort.phone
        if not allowed:
            self.remote.release()
        self.remote.enabled = allowed
        self.capture.allow_pad(allowed)

    def _watches(self) -> bool:
        presence = self.config.presence
        return presence.pause or presence.lock or presence.rest

    def _on_speak(self, enabled: bool) -> None:
        self.config.voice.speak = enabled
        self.panel.reload_config()
        self._on_config()

    def _poll_presence(self, now: float) -> None:
        body, person = self.body.latest(), self.body.person
        watching = self._watches() and self._streaming and not self._stood_down
        if not watching:
            self.companion.stand_down()
        seen = None
        frame = self._last.frame
        if watching and self._last.seen and frame and now - frame.t_recv < SEEN_FRESH:
            seen = True
        elif watching and person and now - person[0] < SEEN_FRESH:
            seen = person[1]
        face = body.face if watching and body and now - body.t < SEEN_FRESH else None
        idle = seconds_since_input() if watching else math.inf
        self.companion.tick(now, seen, idle, face)

    def _on_voice(self) -> None:
        self.config.save()
        voice = self.config.voice
        self.stage.can_listen = False
        self.voice.close()
        if not voice.enabled:
            self.panel.set_voice_status("")
        elif self.voice.start(voice.flyboard):
            self.panel.set_voice_status("Abrindo o Flyboard… pode levar um minuto.")
        else:
            self.panel.set_voice_status(self.voice.error)

    def _on_click(self, data: dict) -> None:
        self.recorder.event("click", data)
        self.assistant.on_used()

    def _on_look(self) -> None:
        self.stage.size = theme.SCALE
        self.tray.restyle()
        for window in (self.overlay, self.stage_window, self.card, self.tray_window):
            window.update()

    def _ring_of(self, menu: str) -> dict[int, Option]:
        names = self.mine.names()
        chosen = self.mine.rings.get(menu, {})
        return {slot: option_of(action, names) for slot, action in chosen.items()}

    def _fix_slip(self, name: str) -> None:
        """O botão do diário de falhas."""
        gestures = self.config.gestures
        if name == "slip-click":
            gestures.steady = min(gestures.steady + 0.2, 1.0)
        elif name in ("slip-flick", "slip-ring"):
            self.habit.harden(name.removeprefix("slip-"))
        self.panel.reload_config()
        self._on_config()
        self.overlay.flash("Ajustado")

    # --- sugestões ---

    def _on_download(self, path: Path) -> None:
        """Da thread que olha a pasta."""
        target = target_of(path)
        detail = "Abrir" if target == str(path) else "Mostrar na pasta"
        run = self.shell.run
        self.offers.add(Offer(f"file:{path}", path.name, detail, lambda: run(f"app:{target}")))

    def _on_ran(self, action: str) -> None:
        if not self.runner.running and self._recorded is None:
            self.routines.note(action, time.monotonic())

    def _on_repeated(self, steps: tuple[str, ...]) -> None:
        names = " → ".join(name_of(step, self.mine) for step in steps)
        make = self.macro_wanted.emit
        self.offers.add(Offer(f"steps:{steps}", "Juntar numa macro?", names, lambda: make(steps)))

    def _make_macro(self, steps: tuple[str, ...]) -> None:
        name = " e ".join(name_of(step, self.mine).removeprefix("Abrir ") for step in steps)
        made = self.mine.add_macro(name, steps)
        if made is None:
            self.overlay.flash("Não cabem mais macros")
            return
        stage = self.config.stage
        free = next((pose for pose in ("horns", "three", "pinky") if not getattr(stage, pose)), "")
        if free:
            setattr(stage, free, made.id)
            self.config.save()
            self.overlay.flash(f"Pronto: {BY_ID[free].title}")
        else:
            self.overlay.flash("Macro criada. Escolha o gesto em Meus gestos")
        self.panel.reload_config()

    def _poll_media(self, now: float) -> None:
        """A mídia parada há um tempo, quando a pessoa volta a usar a mão."""
        if not self.offers.enabled or not self._streaming:
            return
        track = self.room.track
        if track is None or track.playing or not track.title:
            self._paused_since = None
            return
        self._paused_since = self._paused_since or now
        acting = self.pipeline.snapshot().state.mode is not Mode.IDLE
        if acting and now - self._paused_since > MEDIA_PAUSED:
            play = self.shell.run
            self.offers.add(
                Offer(f"media:{track.title}", track.title, "Continuar", lambda: play(PLAY))
            )

    # --- macros ---

    def _on_macro(self, which: str) -> None:
        if macro := self.mine.macro(which):
            self.runner.run(macro)

    def _record_macro(self, on: bool) -> None:
        page = self.panel.custom_page.macros
        if on:
            self._recorded = Recording()
            self._recorded_app, self._inside = "", True  # o primeiro programa também entra
            if not self.keys.start():
                self.panel.show_error("O Windows não deixou ouvir o teclado para gravar.")
                self._recorded = None
                return
        else:
            self.keys.stop()
            done, self._recorded = self._recorded, None
            if done is not None:
                page.add_steps(done.finish())
        page.set_recording(on)

    def _on_key(self, press: Press) -> None:
        """Da thread do gancho. Em campo de senha, nada é guardado."""
        recorded = self._recorded
        if recorded is None or self._inside:
            return  # o que se digita no próprio airken não faz parte
        if self.context is not None and self.context.latest().secret:
            return
        self._follow_front(recorded)
        recorded.press(press)

    def _follow_front(self, recorded: Recording) -> None:
        path = self.shell.front_path()
        if path and path != self._recorded_app:
            self._recorded_app = path
            recorded.opened(path)

    # --- ações ---

    def _on_pose(self, option_id: str) -> None:
        if option_id:
            self.sounds.play("choose")
            self._act(option_id)

    def _act(self, option_id: str) -> None:
        kind, _, value = option_id.partition(":")
        if value == "panel":
            self.companion.panel()
        elif kind == "obj":
            self.object_asked.emit(value)
        elif kind == "do" and value != "last-window":
            if value != "listen" or self.stage.can_listen:
                self.stage.show(value)
            else:
                self.said.emit("Ligue os comandos falados em Recursos")
        else:
            self.shell.run(option_id)

    def _on_routine(self, what: str, name: str) -> None:
        if what == "save":
            self.shell.save_layout(name)
        elif what == "forget":
            self.shell.forget_layout(name)
        else:
            self.shell.run(f"layout:{name}")

    # --- objetos ---

    def _on_object(self, what: str) -> None:
        if what == "scan":
            self._start_scan()
        elif what == "panel":
            self.companion.panel()
        elif what == "album":
            self.shell.folder(self.folder_found.emit)
        elif what.startswith("open:"):
            self.shell.run(f"app:{target_of(Path(what[5:]))}")
        elif what.startswith("sort:"):
            plan = json.loads(what[5:])
            threading.Thread(target=self._sort, args=(plan,), name="airken-sort").start()
        elif what.startswith("shot:"):
            box = [float(side) for side in what[5:].split(",")]
            # A moldura some antes da foto: ela não é parte da tela
            QTimer.singleShot(SHOT_AFTER, lambda: self._shoot(box))
        else:
            self.carrier.ask(what)

    def _open_album(self, folder: str) -> None:
        """A pasta do Explorador em uso ou, sem ele, Downloads."""
        try:
            self.stage.album = sorting.read(Path(folder or self.downloads.folder))
        except OSError:
            self.overlay.flash("Não consegui ler a pasta")
            return
        self.stage.show("album")

    def _sort(self, plan: list[list[str]]) -> None:
        """Em thread própria: outro disco pode demorar."""
        moved, binned, failed = sorting.apply([tuple(step) for step in plan], sorting.recycle)
        parts = [
            f"{len(moved)} na pasta" if moved else "",
            f"{binned} na Lixeira" if binned else "",
        ]
        parts.append(f"{failed} não deu para mover" if failed else "")
        said = ", ".join(part for part in parts if part)
        if not moved:
            self.said.emit(said)
            return

        def back() -> None:
            self.said.emit(f"{sorting.put_back(moved)} de volta")

        key = f"sort:{time.monotonic()}"
        if not self.offers.add(Offer(key, said, "Desfazer o que mudou de pasta", back)):
            self.said.emit(said)

    def _on_place(self, side: str, way: str) -> None:
        """Da mesa em volta: ``push`` deixa ali o que está em uso, ``pull`` traz."""
        if way == "push":
            if (item := self.carrier.held) is not None:
                self.carrier.put_down()
                self.around.leave(side, Pin(item.label, item=item.id))
                self.overlay.flash(f"Guardado: {item.label}")
                return
            front = next(iter(self.shell.windows()), None)
            if front is None or not front.window:
                self.overlay.flash("Nenhuma janela para deixar ali")
                return
            name = name_of(f"app:{front.path}").removeprefix("Abrir ") if front.path else ""
            self.around.leave(side, Pin(name or front.label, front.window, front.path))
            self.shell.run(f"place:{front.window}:minimize")
            return
        pin = self.around.get(side)
        if pin is None:
            self.overlay.flash("Nada guardado desse lado")
        elif pin.item:
            if (item := self.bin.get(pin.item)) is not None:
                self.carrier.receive(item, "Pronto para colar")
            else:
                self.overlay.flash("Isso já saiu da bandeja")
        elif any(option.window == pin.window for option in self.shell.windows() if pin.window):
            self.shell.run(f"win:{pin.window}")
        elif pin.path:
            self.shell.run(f"app:{pin.path}")

    def _shoot(self, box: list[float]) -> None:
        shown = self.overlay.isVisible()
        self.overlay.hide()
        QApplication.processEvents()
        screen = controlled_screen(self.config.desktop.monitor)
        wide, high = screen.size().width(), screen.size().height()
        left, top = round(box[0] * wide), round(box[1] * high)
        size = round(box[2] * wide) - left, round(box[3] * high) - top
        picture = screen.grabWindow(0, left, top, *size)
        self.overlay.setVisible(shown)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if picture.isNull() or not picture.save(buffer, "PNG"):
            self.overlay.flash("Não consegui capturar a tela")
        else:
            self.carrier.receive(image_item(bytes(data.data()), "Captura"), "Pronto para colar")

    # --- visualizador ---

    def _view(self, item: Item | None) -> None:
        """O que estava selecionado; senão, o mais novo da bandeja que dê para ver."""
        found = next(
            (source for each in (item, *self.bin.items) if each and (source := _viewable(each))),
            None,
        )
        self._model = Model()
        self.stage_window.scenes.model = None
        self.stage.show("model")
        if found is None:
            self.overlay.flash("Nada selecionado que dê para ver: aqui vai um exemplo")

        def read() -> None:
            try:
                self.model_ready.emit(solid.reactor() if found is None else _open_model(found))
            except solid.Unreadable as error:
                self.model_ready.emit(str(error))
            except Exception:
                log.warning("Falha ao abrir no visualizador", exc_info=True)
                self.model_ready.emit("Não consegui abrir isso")

        threading.Thread(target=read, name="airken-model", daemon=True).start()

    def _on_model(self, result: object) -> None:
        if isinstance(result, str):
            self.overlay.flash(result)
            if self.stage.showing == "model":
                self.stage.close()
            return
        if isinstance(result, tuple):
            name, picture = result
            self._model, self.stage_window.scenes.model = Model(name, flat=True), picture
        else:
            self._model, self.stage_window.scenes.model = Model(result.name, result.parts), result

    def _to_desktop(self, request: str) -> None:
        """Soltar sobre um campo de texto clica nele antes: é ali que a pessoa quer."""
        if request == "paste:here" and (cursor := self.desktop.cursor) and self.targets:
            under = [
                target
                for target in self.targets.latest().targets
                if target.x0 <= cursor[0] <= target.x1 and target.y0 <= cursor[1] <= target.y1
            ]
            if any(target.kind == "edit" for target in under):
                self.stage.press()
                QTimer.singleShot(CLICK_MS, self, lambda: self.shell.run(request))
                return
        self.shell.run(request)

    def _on_received(self, kind: str, name: str, data: object) -> None:
        if kind == "file":
            self.carrier.receive(files_item([str(data)]), f"Do celular: {name}")
        elif kind == "text":
            if item := text_item(data.decode("utf-8", "replace")):
                self.carrier.receive(item, "Texto do celular: é só colar")
        else:
            threading.Thread(
                target=self._read_photo, args=(data,), name="airken-photo", daemon=True
            ).start()

    def _read_photo(self, data: bytes) -> None:
        try:
            image = scan.decode(data)
            self.scanned.emit(None if image is None else scan.scan_photo(image))
        except Exception:
            log.warning("Foto ilegível", exc_info=True)
            self.scanned.emit(None)

    def _start_scan(self) -> None:
        if self._scan is not None:
            self._stop_scan()
            return
        if not self._streaming:
            self.overlay.flash("Conecte o celular para mostrar algo à câmera")
            return
        self._scan = threading.Event()
        threading.Thread(
            target=self._scan_frames, args=(self._scan,), name="airken-scan", daemon=True
        ).start()

    def _stop_scan(self) -> None:
        if self._scan is not None:
            self._scan.set()
            self._scan = None
        self.scan_window.hide()

    def _scan_frames(self, stop: threading.Event) -> None:
        scanner, last, began = scan.Scanner(), None, time.perf_counter()
        while not stop.wait(SCAN_SECONDS):
            frame = self.pipeline.snapshot().frame
            if time.perf_counter() - began > scan.GIVE_UP:
                self.scanned.emit(stop)
                return
            if frame is None or frame is last:
                continue
            last = frame
            try:
                found = scanner.update(frame.t_recv, frame.image)
            except Exception:
                log.warning("Falha ao procurar o papel", exc_info=True)
                self.scanned.emit(stop)
                return
            if stop.is_set():
                return
            self.scanned.emit(found or (stop, frame.image, scanner.quad, scanner.steady))
            if found:
                return

    def _on_scanned(self, result: object) -> None:
        """Um achado, um quadro para mostrar (tupla), a busca que desistiu, ou foto ilegível."""
        if isinstance(result, tuple):
            stop, image, quad, steady = result
            if stop is self._scan:
                self.scan_window.show_frame(image, quad, steady)
            return
        if isinstance(result, threading.Event):
            if result is self._scan:
                self._stop_scan()
                self.overlay.flash("Não achei papel nem código")
            return
        self._stop_scan()
        if result is None:
            self.overlay.flash("Não consegui ler a foto")
        elif result.kind == "code":
            if item := text_item(result.text):
                self.carrier.receive(item, "Código lido: é só colar")
        else:
            self.carrier.receive(image_item(scan.png(result.image), "Papel"), "Pronto para colar")

    def _on_undo_learnt(self, part: str) -> None:
        self.habit.undo(part)
        self._show_learnt()
        self.pipeline.set_gestures(self.config.gestures)

    def _on_learn_again(self) -> None:
        self.habit.learn_again()
        self._show_learnt()

    def _show_learnt(self) -> None:
        self.panel.set_learnt(self.habit.changes(), bool(self.habit.learnt.fixed))

    # --- versão nova ---

    def _on_update(self, release: Release) -> None:
        self.panel.update_bar.show_release(release.version, release.notes)

    def _check_update(self) -> None:
        self.panel.check_button.setEnabled(False)

        def ask() -> None:
            try:
                text = "" if self.updater.check() else "Você já tem a versão mais nova"
            except (OSError, ValueError):
                text = "Não consegui falar com o GitHub"
            self.update_status.emit(text and f"?{text}")

        threading.Thread(target=ask, name="airken-check", daemon=True).start()

    def _on_update_status(self, text: str) -> None:
        """Com "?" na frente, é a resposta de quem apertou o botão de procurar."""
        if text and not text.startswith("?"):
            self.panel.update_bar.set_status(text)
            return
        self.panel.check_button.setEnabled(True)
        self.panel.check_button.setText(text[1:] or "Procurar versão nova")

    def _on_updated(self, error: str) -> None:
        if not error:
            QApplication.quit()
        elif error == "page":
            QDesktopServices.openUrl(QUrl(PAGE))
            self.panel.update_bar.hide()
        else:
            self.panel.update_bar.fail(error)

    def _on_startup(self) -> None:
        self.config.save()
        self.updater.set_enabled(self.config.startup.updates)
        try:
            set_start_with_windows(self.config.startup.with_windows)
        except OSError as error:
            self.panel.show_error(f"Não foi possível mudar o início com o Windows: {error}")

    def _forget_phones(self) -> None:
        self.capture.forget_devices()
        self.panel.set_paired(False)
        self.overlay.flash("Celulares esquecidos")

    def _apply_screen(self) -> None:
        screen = controlled_screen(self.config.desktop.monitor)
        size = screen.geometry()
        aspect = size.width() / max(size.height(), 1)
        self.overlay.set_screen(screen)
        self.stage_window.set_screen(screen)
        for window in (self.card, self.tray_window, self.scan_window):
            window.set_screen(screen)
        x = size.center().x()
        centers = [other.geometry().center().x() for other in ordered_screens()]
        self.stage.neighbours = frozenset(
            "left" if center < x else "right" for center in centers if center != x
        )
        self.pipeline.set_screen_aspect(aspect)
        self.desktop.screen_aspect = aspect

    def _look_aside(self, side: str) -> None:
        """Leva o controle ao monitor vizinho do lado para onde o rosto virou."""
        screens = ordered_screens()
        current = controlled_screen(self.config.desktop.monitor)
        x = current.geometry().center().x()
        sign = 1 if side == "right" else -1
        found = [
            (distance, index)
            for index, screen in enumerate(screens)
            if (distance := (screen.geometry().center().x() - x) * sign) > 0
        ]
        if not found:
            return  # não há monitor lá: segue pausado até a pessoa voltar a olhar
        self.config.desktop.monitor = min(found)[1]
        self.pipeline.relearn_head()
        self.panel.reload_config()
        self._apply_screen()
        if self.config.stage.gaze:
            self.shell.run("look:screen")
        self.overlay.flash("Monitor trocado")

    def _train(self, comfort: bool = False) -> None:
        self.pipeline.start_training(comfort)
        self._show_control(False)

    def _practise(self, on: bool) -> None:
        self._close_lessons()
        if not on:
            self._tutorial, self._practising = None, False
            self.pipeline.set_practice(None)
            return
        size = controlled_screen(self.config.desktop.monitor).geometry()
        aspect = size.width() / max(size.height(), 1)
        self._practising = False
        if self.config.gestures.move == "eyes" and self.sight.ready:
            self._tutorial = SightTutorial(self.config, aspect)
            self._open_lessons(controlled_screen(self.config.desktop.monitor))
        else:
            self._tutorial = Tutorial(self.config, aspect)
        self._show_control(False)

    def _poll_practice(self, snap: Snapshot) -> None:
        if self._tutorial is None:
            return
        if not self._practising:
            if snap.ready:  # o modelo pode ainda estar baixando
                self.pipeline.set_practice(self._tutorial)
                self._practising = self.pipeline.snapshot().practice
        elif not snap.practice:
            self.panel.setup.finish()  # F8 ou a pessoa ligou o controle
            return
        if self._lessons is None:
            self.panel.setup.set_lesson(self._tutorial.view)
        elif self._tutorial.view.finished:
            self.panel.setup.leave_practice()

    def _open_lessons(self, screen) -> None:
        """A prática do olhar usa a tela inteira: é nela que a calibração vale."""
        window = self._lessons = SightLessons(self._tutorial)
        window.left.connect(self.panel.setup.leave_practice)
        window.setScreen(screen)
        window.setGeometry(screen.geometry())
        window.showFullScreen()
        window.activateWindow()

    def _close_lessons(self) -> None:
        window, self._lessons = self._lessons, None
        if window is not None:
            window.close()
            window.deleteLater()

    # --- cola e jogos ---

    def _cheat(self, context: Context, presenting: bool) -> tuple[str, tuple[Option, ...]]:
        """Da thread dos gestos: o que dá para fazer agora, neste programa."""
        mine, stage = self.mine, self.config.stage

        def action(gesture: str) -> str:
            if gesture.startswith("own:"):
                return mine.own_action(gesture)
            return mine.action(gesture, getattr(stage, gesture))

        found = cheat.cheat(
            context,
            self.config,
            action,
            lambda which: name_of(which, mine),
            mine.gestures,
            presenting,
        )
        return cheat.title(context, presenting), found

    def _gesture(self, which: str) -> Gesture | None:
        if which in BY_ID:
            return BY_ID[which]
        return next((as_card(own) for own in self.mine.gestures if own.id == which), None)

    def _play(self, name: str) -> None:
        screen = controlled_screen(self.config.desktop.monitor)
        size = screen.geometry()
        game = GAMES[name](size.width() / max(size.height(), 1))
        self.pipeline.set_practice(game)
        if not self.pipeline.snapshot().practice:
            self.overlay.flash("Espere o vídeo do celular começar")
            self._end_game()
            return
        self._show_control(False)
        self._scored = False
        if self._game is None:
            window = self._game = GameWindow()
            window.again.connect(lambda: self._play(self._game.game.name))
            window.left.connect(self._end_game)
            window.setScreen(screen)
            window.setGeometry(size)
            window.showFullScreen()
            window.activateWindow()
        self._game.play(game, self.usage.best(name))

    def _poll_game(self, snap: Snapshot) -> None:
        if self._game is None:
            return
        if not snap.practice:  # F8, ou a pessoa ligou o controle
            self._end_game()
            return
        game = self._game.game
        if game.view.phase != "done" or self._scored:
            return
        self._scored = True
        self.usage.set_best(game.name, game.view.score)
        gestures = self.config.gestures
        changes, why = game.tuned(gestures)
        if not changes:
            return
        before = {name: getattr(gestures, name) for name in changes}
        for name, value in changes.items():
            setattr(gestures, name, value)
        self._game.tuned = why
        self.panel.custom_page.progress.set_tuned(before, why)
        self._on_config()

    def _calibrate(self, quick: bool = False) -> None:
        """Mede o olhar na tela controlada. Só vale no fim, se a pessoa aceitar."""
        if self._sighting is not None:
            return
        self._was_on = self.pipeline.snapshot().enabled
        self._show_control(False)
        self.pipeline.set_enabled(False)
        screen = controlled_screen(self.config.desktop.monitor)
        window = self._sighting = EyesWindow(self.sight, self.body.latest, quick)
        self._quick = quick
        window.closed.connect(self._end_calibration)
        self.pipeline.calibrating = True
        self.body.set_enabled(self._needs_face(), self._needs_pose())
        self._set_reading()
        window.setScreen(screen)
        window.setGeometry(screen.geometry())
        window.showFullScreen()
        window.activateWindow()

    def _end_calibration(self, accepted: bool) -> None:
        window, self._sighting = self._sighting, None
        if window is None:
            return
        self.pipeline.calibrating = False
        window.close()
        window.deleteLater()
        self._tuned_t = time.perf_counter()
        if self._quick:
            self.sight.save() if accepted else None
            self.overlay.flash("Olhar ajustado" if accepted else "Sem ajuste: calibre se errar")
            self._set_control(self._was_on)
            return
        if accepted:
            self.sight.save()
            self.config.gestures.move = "eyes"
        else:
            self.sight.restore()
            if self.config.gestures.move == "eyes" and not self.sight.ready:
                self.config.gestures.move = "hand"
        self.panel.reload_config()
        self._on_config()
        if self.panel.setup.step:
            self.panel.setup.sighted(accepted)
        elif self._was_on:
            self._choose_control(True)

    def _end_game(self) -> None:
        window, self._game = self._game, None
        if window is None:
            return
        if self.pipeline.snapshot().practice:
            self.pipeline.set_practice(None)
        window.close()
        window.deleteLater()
        self.panel.reload_config()
        self.panel.custom_page.progress.reload()

    # --- gravação ---

    def _set_recording(self, active: bool) -> None:
        if active == self.recorder.active:
            return
        if active:
            size = controlled_screen(self.config.desktop.monitor).geometry()
            status = self.capture.status
            meta = {
                "screen": [size.width(), size.height()],
                "camera": [status.width, status.height, round(status.fps, 1)],
                "delegate": self.pipeline.snapshot().stats.delegate,
                "learnt": asdict(self.habit.learnt),
                "eyes": self.sight.export(),
            }
            try:
                self.recorder.start(self.config, meta)
            except OSError as error:
                self.panel.show_error(f"Não foi possível gravar: {error}")
                self._show_recording()
                return
            self._marks = 0
            self.mark_hotkey = EmergencyHotkey(self.marked.emit, VK_F9)
            self.mark_hotkey.start()
            self.panel.set_mark_hotkey(self.mark_hotkey.registered, "F9")
        else:
            self._finish_recording()
        self._show_recording()

    def _finish_recording(self) -> None:
        path = self.recorder.stop()
        if self.mark_hotkey:
            self.mark_hotkey.stop()
            self.mark_hotkey = None
        if path:
            self.panel.set_recording_saved(str(path))

    def _show_recording(self) -> None:
        recorder = self.recorder
        self.panel.set_recording(recorder.active, recorder.seconds, recorder.frames, self._marks)
        self.overlay.set_recording(recorder.active)

    def _on_mark(self) -> None:
        if self.recorder.active:
            self.recorder.mark()
            self._marks += 1
            self.overlay.flash("Problema marcado")

    def _open_recordings(self) -> None:
        folder = data_dir() / "sessions"
        folder.mkdir(exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    # --- atualização da interface ---

    def _poll(self) -> None:
        now = time.perf_counter()
        self._poll_overlay()
        self._pace()
        if self.mark_hotkey and now - self._record_at >= STATS_SECONDS:
            self._record_at = now
            if not self.recorder.active:  # atingiu o limite de tempo
                self._finish_recording()
            self._show_recording()
        if now - self._presence_at >= PRESENCE_SECONDS:
            self._presence_at = now
            self._poll_presence(now)
            self._poll_media(now)
        self._poll_practice(self.pipeline.snapshot())
        self._poll_game(self.pipeline.snapshot())
        if now - self._used_at >= USAGE_SECONDS:
            self._used_at = now
            self.usage.save()
        if self._recorded is not None:
            self._inside = QApplication.activeWindow() is not None
            if not self._inside:
                self._follow_front(self._recorded)
        snap, last = self.pipeline.snapshot(), self._last
        if self._autostart and snap.ready:
            self._autostart = False
            self._set_control(True)
        if snap is last:
            return
        self._last = snap
        if snap.state != last.state:
            self.panel.set_engine_state(snap.state)
        if snap.busy != last.busy:
            self.panel.set_busy(snap.busy)
        if snap.error and snap.error != last.error:
            self.panel.show_error(snap.error)
        if snap.enabled != last.enabled:
            self._show_control(snap.enabled)
        if snap.label and snap.label != last.label:
            self.overlay.flash(snap.label)
        if snap.paused != last.paused:
            self.overlay.set_paused(snap.paused)
        if snap.side and snap.side != last.side:
            self._look_aside(snap.side)
        if snap.training is not last.training and snap.training:
            self._on_training(snap.training)
        if snap.frame is not last.frame and now - self._preview_at >= PREVIEW_SECONDS:
            self._preview_at = now
            if self.panel.setup.wants_frames:
                self.panel.setup.set_frame(snap.frame, snap.hands, snap.stats.fps)
            else:
                self.panel.set_preview(snap.frame.image, snap.hands)
        if now - self._stats_at >= STATS_SECONDS:
            self._stats_at = now
            self.panel.set_stats(snap.stats)
            self.panel.set_routines(list(self.shell.layouts()))
            self._show_learnt()

    def _pace(self) -> None:
        """125 vezes por segundo só servem para um cursor em movimento."""
        snap = self._last
        active = snap.state.mode is not Mode.IDLE or snap.stage.kind or snap.practice
        wanted = POLL_MS if active or snap.training else POLL_IDLE_MS
        if self._timer.interval() != wanted:
            self._timer.setInterval(wanted)

    def _poll_overlay(self) -> None:
        """O cursor exibido vem da saída a 120 Hz, não do quadro da câmera."""
        snap = self.pipeline.snapshot()
        state = EngineState() if snap.practice else snap.state
        if state.mode not in (Mode.IDLE, Mode.ARMING) and (cursor := self.desktop.cursor):
            state = replace(state, cursor=cursor)
        if state != self._overlay_state:
            self._overlay_state = state
            self.overlay.update_state(state)
        target = self.desktop.target if state.mode is Mode.POINTING else None
        if target != self._overlay_target:
            self._overlay_target = target
            self.overlay.update_target(target)
        if snap.acting is not self._hand_from:
            self._hand_from = snap.acting
            shown = snap.acting if self.config.stage.hand and not snap.practice else None
            aspect = snap.hands.aspect if snap.hands else 1.0
            self.overlay.set_hand(None if shown is None else shown.points, aspect)
        self.stage_window.set_view(snap.stage)
        self.overlay.set_laser(snap.stage.kind == "present")
        self._ask_thumbs(snap.stage)
        self.overlay.set_beacon(self._beacon(snap))
        self.overlay.set_hint(snap.hint)
        self._poll_lens(state, target)

    def _ask_thumbs(self, view: StageView) -> None:
        shown = view.kind in ("grid", "space", "hub")
        wanted = tuple(o.window for o in view.options if o.window) if shown else ()
        if (view.kind, wanted) != self._thumbs_for:
            self._thumbs_for = (view.kind, wanted)
            if windows := tuple(n for n in wanted if n > 0):
                self.shell.picture(windows, self._on_thumb)
            for number in wanted:
                if number < 0 and (item := self.bin.get(-number)):  # imagem da bandeja
                    self.thumbed.emit(number, QImage.fromData(item.image))

    def _on_thumb(self, window: int, pixels: np.ndarray) -> None:
        # Da thread que copia as janelas; ``copy`` porque a imagem não pode depender do array
        height, width = pixels.shape[:2]
        image = QImage(pixels.data, width, height, 4 * width, QImage.Format.Format_RGB32)
        self.thumbed.emit(window, image.copy())

    def _beacon(self, snap: Snapshot) -> str:
        if not self.config.stage.beacon or not snap.enabled:
            return ""
        if snap.stage.kind == "present":
            return ""  # a plateia não precisa ver
        if snap.stage.kind == "listen":
            return "listening"
        if snap.scene is Scene.VIDEO:
            return ""  # vídeo em tela cheia: nada por cima
        return "paused" if snap.paused else "hand" if snap.seen else "ready"

    def _poll_lens(self, state: EngineState, target: Target | None) -> None:
        now, cursor = time.perf_counter(), state.cursor
        size = self.stage_window.size()
        tiny = (
            self.config.stage.lens
            and cursor is not None
            and target is not None
            and not self.pipeline.snapshot().stage.kind
            and not state.fine
            and min(target.width * size.width(), target.height * size.height()) < LENS_TINY
            and max(target.width * size.width(), target.height * size.height()) < 3 * LENS_TINY
        )
        # Na mira fina a lupa abre sobre qualquer coisa: quem pediu precisão quer ver de perto
        fine = self.config.stage.lens and state.fine and cursor is not None
        by_eyes = self.config.gestures.move == "eyes"  # a segunda olhada já amplia
        if by_eyes or not (tiny or fine):
            self._lens_since = now
            self.lens.hide()
            return
        if math.dist(cursor, self._lens_spot) > LENS_STILL:
            self._lens_spot = cursor
            if not self.lens.isVisible():
                self._lens_since = now
        if now - self._lens_since >= LENS_WAIT and now - self._lens_at >= LENS_SECONDS:
            self._lens_at = now
            self.lens.aim(controlled_screen(self.config.desktop.monitor), cursor, target)

    def _on_training(self, status: TrainingStatus) -> None:
        self.panel.set_training(status.step, status.progress, status.message)
        if status.step == "done" and status.profile:
            comfort = "control_side" in status.profile
            if not comfort:
                self.habit.forget()  # o treino novo parte do zero
            for name, value in status.profile.items():
                setattr(self.config.gestures, name, value)
            self.panel.reload_config()
            if comfort:
                self.panel.custom_page.comfort.set_result(status.profile)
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


def _viewable(item: Item) -> bytes | Path | None:
    """O que o visualizador sabe abrir neste item: uma imagem ou um arquivo."""
    if item.image:
        return item.image
    paths = (Path(path) for path in item.paths)
    return next((p for p in paths if p.suffix.lower() in (*solid.SUFFIXES, *PICTURES)), None)


def _open_model(source: bytes | Path) -> solid.Solid | tuple[str, QImage]:
    if isinstance(source, Path) and source.suffix.lower() in solid.SUFFIXES:
        return solid.load(source)
    if isinstance(source, Path):
        name, picture = source.stem[:60], QImage(str(source))
    else:
        name, picture = "Imagem", QImage.fromData(source)
    if picture.isNull():
        raise solid.Unreadable("Não consegui ler esta imagem")
    if max(picture.width(), picture.height()) > PICTURE_SIDE:
        picture = picture.scaled(
            PICTURE_SIDE,
            PICTURE_SIDE,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return name, picture


def _setup_logging() -> None:
    handler = RotatingFileHandler(
        data_dir() / "airken.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO,
        # Sem console (pythonw ou instalado) não existe stderr
        handlers=[handler, *([logging.StreamHandler()] if sys.stderr else [])],
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def check(app: App, path: Path) -> None:
    """``--check arquivo``: abre de verdade, espera ficar pronto, anota o que achou e fecha.

    É como o GitHub confere que o instalador saiu inteiro antes de publicar a versão.
    """
    began, timer = time.perf_counter(), QTimer(app)

    def look() -> None:
        snap = app.pipeline.snapshot()
        ready = snap.ready and app.capture.status.phase == "waiting"
        if not (ready or snap.error or time.perf_counter() - began > CHECK_SECONDS):
            return
        timer.stop()
        found = {
            "version": __version__,
            "ready": ready,
            "error": snap.error or "",
            "capture": app.capture.status.phase,
            "targets": app.targets is not None,
            "context": app.context is not None,
            "bridge": BRIDGE.is_file(),
        }
        path.write_text(json.dumps(found), "utf-8")
        QApplication.exit(0 if ready else 1)

    timer.timeout.connect(look)
    timer.start(200)


def main() -> int:
    _setup_logging()
    qt = QApplication(sys.argv)
    qt.setApplicationName("airken")
    qt.setQuitOnLastWindowClosed(False)
    signal.signal(signal.SIGINT, lambda *_: QApplication.quit())
    app = App(Config.load())
    arguments = sys.argv[1:]
    checking = len(arguments) == 2 and arguments[0] == "--check"
    if checking:
        app.config.startup.updates = False
        check(app, Path(arguments[1]))
    app.start(hidden=checking or wants_tray(arguments))
    try:
        return qt.exec()
    finally:
        app.stop()
