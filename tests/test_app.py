"""O aplicativo montado de verdade, com só o modelo de visão trocado por um falso."""

import json
import os
import sys
import time
from dataclasses import replace

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

import airken.app as module
from airken.config import Config
from airken.objects.tray import text_item
from airken.types import CaptureStatus, EngineState, Frame, HandFrame, Mode, Option, Target
from airken.update import Release


class FakeTracker:
    delegate = "CPU"

    def process(self, frame):
        return HandFrame(frame.seq, frame.t_recv, 16 / 9)

    def set_num_hands(self, count):
        pass

    def close(self):
        pass


def pump(condition, timeout=10):
    end = time.perf_counter() + timeout
    while not condition():
        assert time.perf_counter() < end, "tempo esgotado"
        QApplication.processEvents()
        time.sleep(0.002)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("AIRKEN_HOME", str(tmp_path))
    monkeypatch.setattr(module.App, "_make_tracker", lambda self, busy: FakeTracker())
    QApplication.instance() or QApplication([])
    config = Config()
    config.capture.port = 0
    config.setup.done = True
    config.setup.eyes = True
    config.startup.updates = False  # nenhum teste fala com a internet
    config.capture.host = "127.0.0.1"
    app = module.App(config)
    app.start()
    pump(lambda: app.pipeline.snapshot().ready and app.capture.status.phase == "waiting")
    yield app
    app.stop()


def stream(app, phase="streaming"):
    app.capture_status.emit(CaptureStatus(phase, app.capture.url, "", 64, 36, 30.0))
    pump(lambda: app._streaming == (phase == "streaming"))


def test_controle_exige_celular_e_cai_com_ele(app):
    app._toggle()
    assert not app.pipeline.snapshot().enabled
    stream(app)
    app._toggle()
    assert app.pipeline.snapshot().enabled
    stream(app, "waiting")
    assert not app.pipeline.snapshot().enabled


def test_liga_ao_conectar_so_se_pedido_e_nunca_depois_do_f8(app):
    app.config.startup.control_on_connect = True
    stream(app)
    pump(lambda: app.pipeline.snapshot().enabled)
    stream(app, "waiting")
    assert not app.pipeline.snapshot().enabled
    stream(app)
    pump(lambda: app.pipeline.snapshot().enabled)
    app._on_hotkey()
    pump(lambda: not app._emergency_pending)
    stream(app, "waiting")
    stream(app)
    for _ in range(20):
        app._poll()
    assert not app.pipeline.snapshot().enabled


def test_emergencia_desliga(app):
    stream(app)
    app._toggle()
    app._on_hotkey()
    assert not app.pipeline.snapshot().enabled


def test_teste_de_latencia_completo(app, monkeypatch):
    monkeypatch.setattr(module, "LATENCY_FLASHES", 12)
    monkeypatch.setattr(app._meter, "next_interval", lambda: 0.45)
    messages = []
    show = app.panel.set_latency_result
    monkeypatch.setattr(
        app.panel, "set_latency_result", lambda text: (messages.append(text), show(text))
    )
    stream(app)
    app._start_latency()
    history = [(0.0, False)]
    app._flash.painted.connect(lambda bright, t: history.append((t, bright)))
    app._flash._start()
    seq = 0

    def camera():
        """Filma o que a tela mostrava 80 ms atrás."""
        nonlocal seq
        seq += 1
        now = time.perf_counter()
        bright = [value for t, value in history if t <= now - 0.08][-1]
        image = np.full((36, 64, 3), 40, np.uint8)
        image[8:28, 16:48] = 220 if bright else 20
        app.slot.put(Frame(image, seq, now))
        time.sleep(0.008)
        return bool(messages)

    pump(camera, timeout=20)
    assert "ms" in messages[0], messages
    measured = float(messages[0].split("PC: ")[1].split(" ms")[0])
    assert 75 <= measured <= 125
    assert app._flash is None


def test_menu_do_palco_aparece_e_some_com_o_f8(app):
    stream(app)
    app.panel.control_toggled.emit(True)
    pump(lambda: app.pipeline.snapshot().enabled)
    app.stage.show("windows")
    pump(lambda: app.stage_window.isVisible())
    app._on_hotkey()
    pump(lambda: not app.stage_window.isVisible())
    assert app.stage.showing == ""


def test_voz_sem_flyboard_explica_o_que_falta(app, tmp_path):
    app.config.voice.enabled = True
    app.config.voice.flyboard = str(tmp_path)
    app.panel.voice_changed.emit()
    assert "Flyboard" in app.panel.voice_status.text() and not app.stage.can_listen


def test_pose_escolhida_abre_janelas_ou_avisa_da_voz(app):
    said = []
    app.said.connect(said.append)
    app._on_pose("do:windows")
    assert app.stage.showing == "grid"
    app.stage.close()
    app._on_pose("do:listen")
    assert app.stage.showing == "" and said


def test_painel_rapido_aparece_e_presenca_descansa_no_f8(app):
    app._on_pose("do:panel")
    pump(lambda: app.card.isVisible())
    stream(app)
    app._last = replace(app._last, seen=True, frame=Frame(None, 1, time.perf_counter()))
    app._poll_presence(time.perf_counter())
    assert app.companion.presence._here_t is not None
    app._on_hotkey()
    pump(lambda: app._stood_down)
    app._poll_presence(time.perf_counter())
    assert app.companion.presence._sat is None


def test_rotina_guardada_pelo_painel(app):
    asked = []
    app.shell.save_layout = asked.append
    app.panel.routine_name.setText("  Estudo ")
    app.panel._save_routine()
    assert asked == ["Estudo"] and app.panel.routine_name.text() == ""
    app.panel.set_routines(["Estudo"])
    assert app.panel.routine_list.count() == 1
    app.panel.set_routines([])
    assert app.panel.routine_list.count() == 0


def test_papel_mostrado_a_camera_vira_imagem_pronta_para_colar(app):
    from test_objects import scene

    app._on_pose("obj:scan")
    pump(lambda: app.scan_window.isVisible() is False and app._scan is None)
    stream(app)
    sheet, seq = scene(), 0
    app._on_object("scan")

    def show():
        nonlocal seq
        seq += 1
        app.slot.put(Frame(sheet, seq, time.perf_counter()))
        return bool(app.bin.items)

    pump(show, timeout=20)
    assert app.bin.items[0].kind == "image" and app._scan is None
    assert not QApplication.clipboard().image().isNull()
    assert not app.scan_window.isVisible() and app.tray_window.isVisible()


def test_f8_larga_o_que_estava_na_mao_e_para_a_camera(app):
    from airken.objects.tray import text_item

    stream(app)
    app._on_object("scan")
    app.carrier.held = app.bin.add(text_item("oi"))
    app.stage.carrying = True
    app._on_hotkey()
    pump(lambda: app._scan is None and app._stood_down)
    assert app.carrier.held is None and not app.stage.carrying


def test_a_pratica_nao_controla_e_o_f8_a_encerra(app):
    stream(app)
    app.panel.start_setup()
    app.panel.setup._choose("full")
    pump(lambda: app.panel.setup.step == "place")
    app.config.gestures.trained = True
    app.panel.setup.place_button.click()
    pump(lambda: app.pipeline.snapshot().practice and app.panel.setup.lesson_text.text())
    assert not app.pipeline.snapshot().enabled and not app.panel.switch.isChecked()
    app._on_hotkey()
    pump(lambda: app.panel.setup.step == "")
    assert app._tutorial is None and not app.pipeline.snapshot().practice
    assert app.config.setup.done


def test_ligar_o_controle_sai_da_pratica(app):
    stream(app)
    app.panel._practise()
    pump(lambda: app.pipeline.snapshot().practice)
    app._choose_control(True)
    pump(lambda: app.panel.setup.step == "")
    assert app.pipeline.snapshot().enabled is False or app.panel.switch.isChecked()


@pytest.mark.parametrize("fine", [False, True])
def test_a_lupa_abre_sobre_um_botao_minusculo_sem_parar_o_resto(app, fine):
    """A leitura do tamanho do alvo já derrubou a atualização inteira da interface."""
    size = app.stage_window.size()
    tiny = Target(0.5, 0.5, 0.5 + 12 / size.width(), 0.5 + 12 / size.height(), "button")
    state = EngineState(Mode.POINTING, (0.5, 0.5), fine=fine)
    app._poll_lens(state, tiny)
    app._lens_since -= 1
    app._poll_lens(state, tiny)
    assert app.lens.isVisible()
    app._poll_lens(EngineState(), None)
    assert not app.lens.isVisible()


def test_o_que_foi_aprendido_aparece_e_pode_ser_desfeito(app):
    app.habit.learnt.speed = 0.8
    app._show_learnt()
    panel = app.panel
    assert not panel.learnt.isHidden()
    panel.learnt.buttons["speed"].click()
    assert app.habit.learnt.speed == 1.0 and panel.learnt.buttons == {}
    panel.learnt.again_button.click()
    assert app.habit.learnt.fixed == () and panel.learnt.isHidden()


def test_versao_nova_avisa_e_fecha_para_instalar(app, monkeypatch):
    bar, quits = app.panel.update_bar, []
    monkeypatch.setattr(module.QApplication, "quit", lambda: quits.append(1))
    monkeypatch.setattr(app.updater, "install", lambda: None)
    app.update_found.emit(Release("9.0.0", "- Melhor"))
    pump(lambda: not bar.isHidden())
    assert "9.0.0" in bar.title.text()
    bar.notes_button.click()
    assert not bar.notes.isHidden()
    bar.accept_button.click()
    assert not bar.accept_button.isEnabled()
    app._on_updated("Sem espaço")
    assert bar.title.text() == "Sem espaço" and bar.accept_button.isEnabled() and not quits
    app._on_updated("")
    assert quits


def test_procurar_versao_responde_no_proprio_botao(app, monkeypatch):
    button = app.panel.check_button
    monkeypatch.setattr(app.updater, "check", lambda: None)
    button.click()
    pump(button.isEnabled)
    assert button.text() == "Você já tem a versão mais nova"

    def fail():
        raise OSError

    monkeypatch.setattr(app.updater, "check", fail)
    button.click()
    pump(button.isEnabled)
    assert "GitHub" in button.text()


def test_ver_em_3d_abre_o_arquivo_a_imagem_ou_o_exemplo(app, tmp_path):
    from airken.objects import solid
    from airken.objects.tray import files_item, image_item

    scenes = app.stage_window.scenes
    app._view(None)
    assert app.stage.showing == "model" and app.stage.view.title == "Abrindo…"
    pump(lambda: isinstance(scenes.model, solid.Solid))
    assert app._model.name == "Reator" and app._model.parts > 5

    picture = tmp_path / "foto.png"
    big = module.QImage(3000, 1500, module.QImage.Format.Format_RGB32)
    big.fill(0x336699)
    big.save(str(picture))
    app._view(files_item([str(tmp_path / "nota.txt"), str(picture)]))
    pump(lambda: isinstance(scenes.model, module.QImage))
    assert app._model.flat and app._model.name == "foto" and scenes.model.width() == 1600

    app.bin.add(image_item(picture.read_bytes()))
    app._view(None)  # nada selecionado: vale o que há na bandeja
    pump(lambda: isinstance(scenes.model, module.QImage))

    broken = tmp_path / "peça.stl"
    broken.write_bytes(b"nada")
    app._view(files_item([str(broken)]))
    pump(lambda: app.stage.showing == "")  # explica e fecha


def test_o_contorno_segue_a_mao_que_controla_e_se_desliga(app):
    from airken import handmodel
    from airken.types import Hand, HandFrame

    world = handmodel.joints(handmodel.LOOSE)
    hand = Hand("right", 1.0, (world[:, :2] + 0.5).astype(np.float32), world)
    app.pipeline._publish(acting=hand, hands=HandFrame(1, 0.0, 1.5, (hand,)))
    app._poll_overlay()
    assert app.overlay._hand is not None
    app.config.stage.hand = False
    app.pipeline._publish(acting=Hand("right", 1.0, hand.points, world))
    app._poll_overlay()
    assert app.overlay._hand is None


def test_macro_e_anel_chegam_do_painel_ao_palco(app, monkeypatch):
    from airken.macro import Press

    ran = []
    monkeypatch.setattr(app.shell, "run", ran.append)
    page = app.panel.custom_page
    page.macros.new_button.click()
    page.macros._add("key:ctrl+t")
    page.ring.put(6, "macro:1")
    assert app.stage.rings("main")[6].label == "Macro 1"
    app._on_macro("macro:1")
    pump(lambda: ran == ["key:ctrl+t"])

    monkeypatch.setattr(app.keys, "start", lambda: True)
    page.macros.record_button.click()
    assert page.macros.recording and not page.macros.test_button.isEnabled()
    app._on_key(Press("a", text="a"))  # digitado no próprio painel
    app._inside = False
    monkeypatch.setattr(app.shell, "front_path", lambda: "C:\\zen.exe")
    app._on_key(Press("b", text="b"))
    page.macros.record_button.click()
    assert app.mine.macros[0].steps == ("key:ctrl+t", "app:C:\\zen.exe", "text:b")


def test_aparencia_vale_na_hora(app):
    app.panel.custom_page.look.size.setValue(130)
    assert app.stage.size == 1.3
    app.panel.custom_page.look.reset.click()
    assert app.stage.size == 1.0


def test_conforto_liga_e_o_f8_solta_o_celular(app, monkeypatch):
    read, dropped = [], []
    monkeypatch.setattr(app.body, "set_reading", lambda *a: read.append(a))
    monkeypatch.setattr(app.capture, "drop_pads", lambda: dropped.append(1))
    page = app.panel.custom_page.comfort
    assert not app.remote.enabled  # controlar pelo celular só depois de pedir
    page.phone.click()
    page.owner.click()
    page.head.setCurrentIndex(1)
    page.head.activated.emit(1)
    pump(lambda: app.remote.enabled and read[-1:] == [(True, 3, False)])
    assert app._needs_face() and app._needs_pose()
    app._on_hotkey()
    assert dropped
    page.phone.click()
    pump(lambda: not app.remote.enabled)


def test_o_teste_de_conforto_ajusta_a_mao_sem_esquecer_o_habito(app, monkeypatch):
    from airken.gestures import TrainingStatus

    forgot = []
    monkeypatch.setattr(app.habit, "forget", lambda: forgot.append(1))
    profile = {"steady": 0.5, "reach": 0.6, "ease": 0.0, "control_side": "left"}
    app._on_training(TrainingStatus("done", 1.0, "", profile))
    gestures = app.config.gestures
    assert (gestures.steady, gestures.reach, gestures.control_side) == (0.5, 0.6, "left")
    assert not forgot and app.panel.custom_page.comfort.steady.value() == 50


def test_a_cola_usa_os_gestos_da_pessoa(app):
    from airken.types import Context, Scene

    app.config.stage.three = "key:ctrl+c"
    title, found = app.stage.cheat(Context(Scene.BROWSER), False)
    assert title == "No navegador"
    assert {o.id: o.label for o in found}["three"] == "Copiar"
    assert app.stage_window.gesture("click").id == "click" and app.stage_window.gesture("?") is None


def test_o_jogo_abre_ajusta_guarda_o_recorde_e_sai(app, monkeypatch):
    from airken.pipeline import Snapshot

    state = {"practice": None}
    monkeypatch.setattr(app.pipeline, "set_practice", lambda p: state.update(practice=p))
    monkeypatch.setattr(
        app.pipeline, "snapshot", lambda: Snapshot(practice=state["practice"] is not None)
    )
    app._play("aim")
    game = app._game.game
    assert state["practice"] is game and app._game.isVisible()
    monkeypatch.setattr(game, "tuned", lambda config: ({"pointer_speed": 0.88}, ("Mais lento",)))
    game._show(phase="done", score=700)
    app._poll_game(app.pipeline.snapshot())
    app._poll_game(app.pipeline.snapshot())
    assert app.usage.best("aim") == 700 and app.config.gestures.pointer_speed == 0.88
    app._game.again.emit()
    assert app._game.game is not game
    app._game.left.emit()
    assert app._game is None and state["practice"] is None
    app.panel.custom_page.progress.undo_button.click()
    assert app.config.gestures.pointer_speed == 1.0


def test_the_framed_part_of_the_screen_goes_to_the_tray(app):
    app._on_object("shot:0.2500,0.2500,0.7500,0.5000")
    pump(lambda: bool(app.bin.items))
    item = app.bin.items[0]
    assert item.kind == "image" and item.image.startswith(b"\x89PNG")


def test_repeating_steps_becomes_a_macro_only_after_a_yes(app):
    app.shell.on_ran = app._on_ran
    app._on_repeated(("app:C:/zen.exe", "layout:Leitura"))
    assert app.mine.macros == () and app.offers.current()[0].title == "Juntar numa macro?"
    app.offers.answer(True)
    pump(lambda: bool(app.mine.macros))
    assert app.mine.macros[0].steps == ("app:C:/zen.exe", "layout:Leitura")


def test_the_diary_button_changes_the_setting(app):
    before = app.config.gestures.steady
    app._fix_slip("slip-click")
    app._fix_slip("slip-ring")
    assert app.config.gestures.steady > before and app.habit.learnt.ring > 1


def test_a_folder_opens_as_an_album_and_sorting_can_be_undone(app, tmp_path):
    folder = tmp_path / "fotos"
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    app._open_album(str(folder))
    assert app.stage.view.kind == "album" and app.stage.view.options[0].label == "a.txt"
    app.stage.reset()
    app._on_object("sort:" + json.dumps([[str(folder / "a.txt"), str(folder / "Depois")]]))
    pump(lambda: app.offers.current()[0] is not None)
    assert (folder / "Depois" / "a.txt").exists()
    app.offers.answer(True)
    assert (folder / "a.txt").exists()


def test_a_side_keeps_a_window_and_gives_it_back(app, monkeypatch):
    ran, open_now = [], [Option("win:7", "Extrato", path="C:/zen.exe", window=7)]
    monkeypatch.setattr(app.shell, "windows", lambda: open_now)
    monkeypatch.setattr(app.shell, "run", ran.append)
    app._on_place("left", "pull")
    app._on_place("left", "push")
    app._on_place("left", "pull")
    open_now.clear()
    app._on_place("left", "pull")
    assert ran == ["place:7:minimize", "win:7", "app:C:/zen.exe"]


def test_a_side_keeps_what_is_in_the_hand(app):
    item = app.bin.add(text_item("um recado"))
    app.carrier.held = item
    app._on_place("up", "push")
    assert app.carrier.held is None and app.around.get("up").item == item.id
    app._on_place("up", "pull")
    assert app.bin.items[0].text == "um recado"


def test_os_olhos_so_viram_cursor_depois_de_calibrar(app):
    app.config.gestures.move = "hand"
    app.panel.reload_config()
    app.panel.move_combo.setCurrentIndex(app.panel.move_combo.findData("eyes"))
    window = app._sighting
    assert window is not None and app.pipeline.calibrating and app.body.sharp
    window.close()  # desistiu
    assert app._sighting is None and not app.pipeline.calibrating
    assert app.config.gestures.move == "hand" and app.panel.move_combo.currentData() == "hand"
    app._calibrate()
    rows = [np.eye(10)[i % 10] * i for i in range(12)]
    app.sight.fit(rows, [(i / 12, i % 3 / 3) for i in range(12)], 16 / 9)
    app._sighting.closed.emit(True)
    assert app.config.gestures.move == "eyes" and app.body.sharp
    assert app.panel.move_combo.currentData() == "eyes"


def test_o_passo_a_passo_dos_olhos_calibra_e_pratica(app):
    stream(app)
    app.panel.start_setup()
    app.panel.setup.way_buttons["eyes"].click()
    pump(lambda: app.panel.setup.step == "sight")
    app.panel.setup.sight_button.click()
    assert app._sighting is not None
    rows = [np.eye(10)[i % 10] * i for i in range(12)]
    app.sight.fit(rows, [(i / 12, i % 3 / 3) for i in range(12)], 16 / 9)
    app._sighting.closed.emit(True)
    assert app.config.gestures.move == "eyes" and app.panel.setup.step == "practice"
    pump(lambda: app.pipeline.snapshot().practice)
    assert app._lessons is not None and not app.pipeline.snapshot().enabled
    for _ in app._tutorial.lessons:
        app._tutorial.skip()
    pump(lambda: app.panel.setup.step == "done")
    assert app._lessons is None and app._tutorial is None
    app.panel.start_setup()
    app.panel.setup.go("practice")
    pump(lambda: app.pipeline.snapshot().practice)
    app._on_hotkey()  # o F8 fecha a tela cheia
    pump(lambda: app.panel.setup.step == "")
    assert app._lessons is None


def test_ligar_com_os_olhos_ajusta_em_tres_pontos(app):
    rows = [np.eye(10)[i % 10] * i for i in range(12)]
    app.sight.fit(rows, [(i / 12, i % 3 / 3) for i in range(12)], 16 / 9)
    app.config.gestures.move = "eyes"
    app._on_config()
    assert app.capture.sharp
    stream(app)
    pump(lambda: app._streaming)
    app._choose_control(True)
    assert app._sighting is not None and not app.pipeline.snapshot().enabled
    app._sighting.close()  # Esc pula
    assert app._sighting is None and app.pipeline.snapshot().enabled
    app._choose_control(False)
    app._choose_control(True)
    assert app._sighting is None  # acabou de ajustar


def test_ligar_oferece_o_olhar_uma_vez(app):
    stream(app)
    pump(lambda: app._streaming)
    app.config.setup.eyes = False
    app._choose_control(True)
    assert app._sighting is not None and not app.pipeline.snapshot().enabled
    app._sighting.close()
    assert app.pipeline.snapshot().enabled and app._sighting is None
    app._choose_control(False)
    app._choose_control(True)
    assert app._sighting is None and app.config.gestures.move == "hand"
