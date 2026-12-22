from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

from airken import voice as module
from airken.assistant import Assistant
from airken.stage import Stage
from airken.voice import Voice, find_flyboard
from airken.voice.commands import Intent, fix_dictation, number, understand


@pytest.mark.parametrize(
    ("said", "kind", "value", "here"),
    [
        ("Fecha isso.", "window", "close", True),
        ("fechar a janela", "window", "close", False),
        ("Joga essa janela pra direita", "window", "right", True),
        ("Põe isso na outra tela", "window", "screen-other", True),
        ("Coloca em tela cheia", "window", "maximize", False),
        ("Clica aqui", "click", "left", True),
        ("abre isso", "click", "double", True),
        ("Abre o Spotify, por favor", "open", "spotify", False),
        ("Volume em trinta e cinco por cento", "volume", "35", False),
        ("volume 200", "volume", "100", False),
        ("Aumenta o volume", "volume", "+", False),
        ("Mostra os botões", "show", "labels", False),
        ("janelas", "show", "windows", False),
        ("pausa a música", "key", "play_pause", False),
        ("Arranjo dois", "layout", "dois", False),
        ("cancela", "cancel", "", False),
        ("Põe um timer de dez minutos", "timer", "600", False),
        ("timer de uma hora e meia", "timer", "5400", False),
        ("Me lembra de tirar o pão em 20 minutos.", "remind", "1200||tirar o pão", False),
        ("me lembre às 15:30 de ligar pra Ana", "remind", "|15h30|ligar pra Ana", False),
        ("cancela o timer", "timer-cancel", "", False),
        ("Que horas são?", "panel", "time", False),
        ("ensina a rotina estudo", "teach", "estudo", False),
        ("liga o modo estudo", "layout", "estudo", False),
        ("apaga a rotina estudo", "layout-forget", "estudo", False),
        ("desliga o não perturbe", "quiet", "off", False),
        ("bloqueia o PC", "lock", "", False),
        ("pega isso", "object", "take", True),
        ("solta aqui", "object", "here", True),
        ("manda isso pro celular", "object", "phone", True),
        ("escaneia esse papel", "object", "scan", True),
        ("lê esse código", "object", "scan", True),
        ("abre a bandeja", "show", "tray", False),
        ("mostra a bandeja", "show", "tray", False),
        ("desenhar na tela", "show", "draw", False),
    ],
)
def test_understands(said, kind, value, here):
    assert understand(said) == Intent(kind, value, here)


@pytest.mark.parametrize(
    "said",
    [
        "fecha a aba de cima",
        "clica em enviar",
        "abre o bloco de notas e digita oi",
        "volume da conversa de ontem",
        "me lembra de comprar pão",
        "timer",
        "apaga a mensagem de ontem",
        "preencha nome com Ana",
        "",
        "...",
    ],
)
def test_leaves_the_rest_to_flyboard(said):
    assert understand(said) is None


def test_numbers_only_count_with_labels_on_screen():
    assert understand("doze") is None
    assert understand("Clica no doze", labels=True) == Intent("label", "12")
    assert understand("vinte e três", labels=True) == Intent("label", "23")
    assert number("trinta vinte") is None and number("dois três") is None
    assert number("100%") == 100


def test_fixing_the_last_dictation():
    last = "Vamos na terça às dez. "
    assert fix_dictation("Troca terça por quinta.", last) == "Vamos na quinta às dez. "
    assert fix_dictation("apaga isso", last) == ""
    assert fix_dictation("troca carro por moto", last) is None  # era texto mesmo
    assert fix_dictation("ter por quinta", last) is None
    assert fix_dictation("troca ter por qui", last) is None  # só palavras inteiras


# --- quem atende ---


class Shell:
    def __init__(self):
        self.ran, self.known = [], {"spotify"}

    def apps(self):
        return []

    windows = apps

    def layouts(self):
        return ["Arranjo 1", "Arranjo 2"]

    def run(self, option_id):
        self.ran.append(option_id)

    def ask_levels(self): ...

    def level(self, name): ...

    def set_level(self, name, value): ...

    def open(self, name):
        return name if name in self.known else ""


class FakeVoice:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        return lambda *args, **kwargs: self.log.append((name, *args, *kwargs.values()))


class Rig:
    def __init__(self):
        self.shell, self.voice, self.said, self.now = Shell(), FakeVoice(), [], 0.0
        self.stage = Stage(self.shell)
        self.assistant = Assistant(
            self.stage, self.shell, self.voice, self.said.append, lambda: self.now
        )

    def hear(self, text, mode="command"):
        self.assistant.on_event({"ev": "heard", "text": text, "mode": mode})


def test_simple_requests_are_done_here_and_the_rest_goes_to_flyboard():
    rig = Rig()
    rig.hear("fecha isso")
    rig.hear("arranjo dois")
    rig.hear("volume trinta")
    assert rig.shell.ran == ["here:close", "layout:Arranjo 2", "volume:30"]
    assert rig.voice.log == []
    rig.hear("clica em Enviar")
    rig.hear("abre o site da USP")
    rig.hear("abre o spotify")
    assert rig.voice.log == [("run", "clica em Enviar"), ("run", "abre o site da USP")]


def test_failures_are_explained_once():
    rig = Rig()
    status = []
    rig.assistant.on_status = status.append
    rig.hear("clica em Enviar")
    rig.assistant.on_event({"ev": "say", "text": "Não achei Enviar."})
    rig.assistant.on_event({"ev": "done", "ok": False, "reason": "no_route"})
    assert rig.said[-1] == "Não achei Enviar."
    rig.hear("clica em Enviar")
    rig.assistant.on_event({"ev": "done", "ok": False, "reason": "no_route"})
    assert rig.said[-1] == "Não consegui fazer isso"
    rig.assistant.on_event({"ev": "failed", "text": "Error: x\nlixo"})
    rig.assistant.on_event({"ev": "closed"})
    assert status == ["O Flyboard não abriu: Error: x"]
    rig.assistant.on_event({"ev": "closed"})
    assert len(status) == 2


def test_question_comes_back_with_the_answer():
    rig = Rig()
    rig.assistant.on_event({"ev": "ask", "id": 7, "text": "Enviar?"})
    assert rig.stage.view.kind == "ask"
    rig.stage.gesture("pull")
    assert rig.voice.log == [("answer", 7, False)]


def test_nothing_acts_after_the_emergency_stop():
    rig = Rig()
    rig.assistant.cancel()
    rig.hear("fecha isso")
    rig.assistant.on_event({"ev": "ask", "id": 1, "text": "Enviar?"})
    rig.assistant.on_event({"ev": "done", "ok": False, "reason": "parado"})
    assert rig.shell.ran == [] and rig.said == []
    assert rig.voice.log == [("cancel",), ("answer", 1, False)]
    rig.assistant.on_listen("start")
    rig.hear("fecha isso")
    assert rig.shell.ran == ["here:close"]


def test_dictation_goes_on_until_told_to_stop():
    rig = Rig()
    rig.hear("ditar")
    assert rig.voice.log[-1] == ("listen", "dictation")
    rig.hear("Vamos na terça.", "dictation")
    assert rig.shell.ran == ["text:Vamos na terça. "]
    assert rig.stage.view.kind == "listen"
    rig.hear("troca terça por quinta", "dictation")
    assert rig.shell.ran[-1] == "retype:16:Vamos na quinta. "
    rig.hear("Terminei.", "dictation")
    assert rig.said[-1] == "Fim do ditado" and rig.stage.view.kind == ""


def test_correction_expires_and_ends_with_a_click():
    for spoil in ("time", "click"):
        rig = Rig()
        rig.hear("escreve bom dia Ana")
        assert rig.shell.ran == ["text:bom dia Ana "]
        if spoil == "time":
            rig.now += 60
        else:
            rig.assistant.on_used()
        rig.hear("troca Ana por Bia")
        assert len(rig.shell.ran) == 1  # nada de apagar no lugar errado


def test_labels_wait_for_a_number():
    rig = Rig()
    rig.hear("mostra os botões")
    assert rig.stage.view.kind == "labels" and rig.voice.log == [("listen", "command")]
    rig.hear("cinco")
    assert rig.said[-1] == "Não há botão 5"


# --- a ponte, em um processo de verdade ---

FAKE = {
    "flyboard/__init__.py": "",
    "flyboard/app/__init__.py": "",
    "flyboard/core/__init__.py": "",
    "flyboard/core/safety.py": """
class CancelToken:
    cancelled = False
    def cancel(self): self.cancelled = True
""",
    "flyboard/speech/__init__.py": """
from dataclasses import dataclass
DICTATION, COMMAND = "dictation", "command"
@dataclass
class Utterance:
    text: str
    mode: str
""",
    "flyboard/app/build.py": """
from types import SimpleNamespace as N
def build(io, *, platform, skills, journal, stt_model, stt_device, cancel, {extra}=None):
    print("isto não pode sujar o canal")
    def handle(u):
        if u.text == "explode": raise ValueError("opa")
        if u.text == "envia": return N(ok=io.confirm("Enviar é definitivo?"), reason="recusado")
        io.notify(f"{{u.mode}}:{{u.text}}:{{platform}}:{{{extra} is not None}}")
        return N(ok=True, reason="")
    stt = N(transcribe=lambda pcm: "olá")
    return N(kernel=N(handle=handle), stt=stt, origin={{"policy": "real"}}, close=lambda: None)
""",
}


def fake_flyboard(root: Path, extra="vision_port", python=True) -> Path:
    for name, text in FAKE.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.format(extra=extra) if "build" in name else text, "utf-8")
    (root / "configs").mkdir(exist_ok=True)
    (root / "configs" / "holo-fly-l9-q4_k_m-calibration.json").write_text("{}")
    if python:
        place = module._python(root)
        place.parent.mkdir(parents=True)
        place.touch()
    return root


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    events = []
    monkeypatch.setattr(module, "_python", lambda root: Path(sys.executable))
    voice = Voice(events.append)

    def start(**kwargs):
        root = fake_flyboard(tmp_path / "flyboard", python=False, **kwargs)
        assert voice.start(str(root)), voice.error
        wait(events, "ready")
        return voice

    yield start, events
    process = voice._process
    voice.close()
    if process is not None:
        process.wait(timeout=10)


def wait(events, kind, count=1):
    end = time.monotonic() + 20
    while len(found := [e for e in events if e["ev"] == kind]) < count:
        assert time.monotonic() < end, events
        time.sleep(0.01)
    return found[-1]


@pytest.mark.parametrize(("extra", "given"), [("vision_port", False), ("calibration", True)])
def test_bridge_serves_both_generations_of_flyboard(bridge, extra, given):
    start, events = bridge
    voice = start(extra=extra)
    assert voice.ready and wait(events, "ready")["model"]
    voice.run("clica em Próximo — já")
    text = wait(events, "say")["text"]
    assert text.startswith("command:clica em Próximo — já:") and text.endswith(str(given))
    assert wait(events, "done")["ok"]


def test_bridge_carries_questions_and_survives_failures(bridge):
    start, events = bridge
    voice = start()
    voice.run("explode")
    assert "opa" in wait(events, "done")["reason"]
    voice.run("envia")
    question = wait(events, "ask")
    voice.answer(question["id"] + 1, True)  # resposta de outra pergunta não vale
    voice.answer(question["id"], True)
    assert wait(events, "done", 2)["ok"]


def test_bridge_without_microphone_says_so(bridge):
    start, events = bridge
    voice = start()
    voice.listen()
    assert "Microfone" in wait(events, "heard")["error"]


def test_bridge_that_dies_is_reported(bridge):
    start, events = bridge
    voice = start()
    voice._process.kill()
    wait(events, "closed")
    assert not voice.running and not voice.ready


def test_missing_or_uninstalled_flyboard_is_explained(tmp_path):
    voice = Voice(lambda event: None)
    assert not voice.start(str(tmp_path)) and "Não encontrei" in voice.error
    root = fake_flyboard(tmp_path / "flyboard", python=False)
    assert not voice.start(str(root)) and "instalado" in voice.error


def test_installed_flyboard_is_preferred(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE" if os.name == "nt" else "HOME", str(tmp_path))
    fake_flyboard(tmp_path / "flyboard", python=False)
    installed = fake_flyboard(tmp_path / "Desktop" / "flyboard")
    assert find_flyboard() == installed


def test_a_routine_is_taught_by_showing_it():
    rig = Rig()
    saved = []
    rig.shell.save_layout = saved.append
    rig.hear("pronto")  # nada sendo ensinado: não é daqui
    assert rig.voice.log == [("run", "pronto")]
    rig.hear("ensina a rotina estudo")
    rig.hear("abre o spotify")  # no meio, os outros pedidos seguem valendo
    rig.hear("pronto")
    assert saved == ["Estudo"]
    rig.shell.layouts = lambda: ["Arranjo 1", "Estudo"]
    rig.hear("modo estudo")
    assert rig.shell.ran[-1] == "layout:Estudo"


def test_without_the_companion_timers_go_to_flyboard():
    rig = Rig()
    rig.hear("timer de dez minutos")
    assert rig.voice.log == [("run", "timer de dez minutos")]
