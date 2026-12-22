"""Configuração persistida em JSON. Valores desconhecidos ou inválidos viram o padrão."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


def data_dir() -> Path:
    if override := os.environ.get("AIRKEN_HOME"):
        base = Path(override)
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "airken"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "airken"
    base.mkdir(parents=True, exist_ok=True)
    return base


@dataclass(slots=True)
class CaptureConfig:
    port: int = 8443
    host: str = ""  # IP anunciado no QR; vazio = detectar
    width: int = 1280
    height: int = 720
    fps: int = 60  # pedido ao celular; ele pode entregar menos


@dataclass(slots=True)
class VisionConfig:
    delegate: str = "auto"  # auto | gpu | cpu
    num_hands: int = 1  # 2 obriga a rodar o detector de palma sempre que só há uma mão
    min_detection: float = 0.6
    min_presence: float = 0.6
    min_tracking: float = 0.6
    economy: bool = True  # sem mão à vista, olha poucas vezes por segundo


@dataclass(slots=True)
class GestureConfig:
    # Como se anda pela tela. hand: um quadro de 20 cm no ar vale a tela; eyes: só o olhar leva,
    # depois de calibrar; focus: o foco salta de elemento em elemento e o cursor só
    # aparece com o polegar na lateral do indicador; push: empurra o cursor, como num touchpad.
    move: str = "hand"
    # 1.0 = velocidade padrão
    pointer_speed: float = 1.0
    control_side: str = "any"  # any | left | right
    arm_seconds: float = 0.5
    close_seconds: float = 1.0
    lost_seconds: float = 0.25  # tolerância sem mão antes de soltar tudo
    smoothing: float = 0.5  # 0 = resposta direta, 1 = máximo de estabilidade
    # Perfil da mão, aprendido no treino: distâncias polegar-dedo em palmas
    trained: bool = False
    pinch_open: float = 0.90
    pinch_closed: float = 0.25
    middle_open: float = 0.95
    middle_closed: float = 0.25
    scroll_speed: float = 1.0
    fine: bool = True  # polegar na lateral do indicador deixa o cursor lento
    learn: bool = True  # ajusta pinça e velocidade conforme o uso
    flick: bool = True  # movimentos rápidos pulam de um elemento a outro
    # Ajustados só pelo uso (``Habit``): quanto mais, mais difícil sair sem querer
    flick_need: float = 1.0
    ring_need: float = 1.0
    # Conforto: escolhidos pela pessoa ou pelo teste rápido (``gestures.comfort``)
    reach: float = 1.0  # quanto a mão precisa andar; 0.5 = metade do movimento
    steady: float = 0.0  # 0..1, contra o tremor
    ease: float = 0.0  # 0..1, para a mão cansada: meia pinça basta, o pulso pode pender


@dataclass(slots=True)
class EyesConfig:
    """Com ``gestures.move`` em "eyes": como o olhar acerta e como confirma."""

    closer: bool = True  # na dúvida, a região cresce para uma segunda olhada
    cards: bool = True  # os mais prováveis viram cartões separados
    numbers: bool = True  # e ganham números, para dizer ou mostrar com os dedos
    head: bool = True  # girar pouco a cabeça ajusta o ponto
    dwell: bool = True  # olhar parado clica, só em botões
    dwell_seconds: float = 0.8
    blink: bool = True  # olhos fechados por meio segundo clicam
    tune: bool = True  # três pontos ao ligar o controle
    sharp: bool = True  # pede 1080p ao celular


@dataclass(slots=True)
class DesktopConfig:
    monitor: int = 0  # 0 = principal
    edge_magnet_px: int = 14  # pinça perto da borda gruda nela para redimensionar


@dataclass(slots=True)
class AssistConfig:
    magnet: float = 0.6  # 0 = desligado, 1 = máximo
    predict_ms: float = 30.0  # atraso compensado por extrapolação; 0 = desligado
    usual: bool = True  # prefere os lugares onde a pessoa costuma clicar
    scroll_inertia: float = 1.0  # 0 = sem embalo


@dataclass(slots=True)
class BigConfig:
    """Comandos grandes; cada grupo pode ser desligado."""

    palm: bool = True  # varrer e segurar a palma
    head: bool = True  # pausar ao olhar para fora, trocar de monitor
    two_hands: bool = True  # redimensionar e zoom
    body: bool = False  # extra: braços e tronco
    arms: bool = True  # com os olhos como cursor: varrer, lançar e puxar com o braço inteiro
    context: bool = True  # os mesmos gestos mudam conforme o app


@dataclass(slots=True)
class StageConfig:
    """O que aparece por cima da tela para encurtar o caminho da mão."""

    ring: bool = True  # segurar polegar e médio abre o anel
    zones: bool = True  # encaixes ao arrastar uma janela
    lens: bool = True  # lupa sobre botões minúsculos
    sounds: bool = True
    beacon: bool = True  # sinal no alto da tela: vendo a mão, pausado, ouvindo
    trail: bool = True  # rastro nos movimentos rápidos
    hand: bool = True  # contorno da mão em volta do cursor
    hints: bool = True  # dicas até a pessoa aprender
    help: bool = True  # o anel segurado sem escolher mostra o que dá para fazer ali
    usage: bool = True  # conta gestos e minutos por dia, só neste PC
    dial: bool = True  # girar a mão com o anel aberto: volume, brilho, zoom, tempo
    support: bool = True  # a outra mão parada muda o que esta faz
    gaze: bool = True  # virar o rosto leva o teclado para a janela de lá
    desk: bool = True  # dois toques do polegar num dedo, com a mão apoiada
    # O que cada dedo faz, como as poses abaixo
    tap_index: str = "act:play_pause"
    tap_middle: str = "do:last-window"
    tap_ring: str = "key:mute"
    tap_pinky: str = "do:panel"
    present: bool = True  # apresentando slides, o cursor vira ponteiro luminoso
    answers: bool = True  # polegar e cabeça respondem sim e não
    offers: bool = True  # oferece o próximo passo
    routines: bool = True  # percebe sequências repetidas e propõe juntá-las
    talk: bool = True  # pausa quando a pessoa está gesticulando numa conversa
    forms: bool = True  # o polegar anda pelos campos de um formulário
    places: bool = True  # janelas e textos guardados em volta da tela, para onde o rosto vira
    glance: bool = False  # experimento: o cursor começa do lado para onde o rosto aponta
    # Poses livres e o que cada uma faz (``Option.id`` de ``airken.stage.menus``); vazio = nada
    horns: str = "do:draw"  # indicador e mínimo
    three: str = "obj:take"  # indicador, médio e anelar
    pinky: str = "do:panel"  # só o mínimo


@dataclass(slots=True)
class LookConfig:
    """A aparência. ``airken.ui.theme.apply`` a transforma em cores e medidas."""

    accent: str = "blue"  # nome de ``theme.ACCENTS`` ou "#rrggbb"
    size: float = 1.0  # menus no ar e avisos
    glass: float = 1.0  # 1 = fundo cheio; menos deixa ver o que está atrás
    motion: str = "full"  # "calm" sem efeitos, "none" sem animação


@dataclass(slots=True)
class ComfortConfig:
    """Outros jeitos de controlar, além da mão de quem está na frente."""

    head: str = "off"  # a cabeça move o cursor: off | blink (clica piscando) | hand (com a mão)
    head_speed: float = 1.0
    owner: bool = False  # com mais gente na imagem, segue só quem ligou o controle
    phone: bool = False  # a página do celular pode mexer o mouse e digitar


@dataclass(slots=True)
class PresenceConfig:
    """O que o airken faz quando você sai, volta ou fica tempo demais."""

    pause: bool = True  # pausa a mídia ~10 s depois de você sair
    lock: bool = True  # bloqueia o PC, com aviso antes
    lock_minutes: float = 2.0
    resume: bool = True  # na volta, continua a mídia que ele pausou e mostra o painel rápido
    rest: bool = True  # lembra de descansar e de endireitar as costas
    rest_minutes: float = 50.0


@dataclass(slots=True)
class VoiceConfig:
    enabled: bool = False
    speak: bool = True  # responde com a voz do Windows
    flyboard: str = ""  # pasta do Flyboard; vazio = procurar


@dataclass(slots=True)
class StartupConfig:
    with_windows: bool = False
    updates: bool = True  # pergunta ao GitHub se saiu versão nova
    control_on_connect: bool = False  # liga o controle sozinho quando o celular pareado volta


@dataclass(slots=True)
class SetupConfig:
    done: bool = False  # o passo a passo inicial já foi visto ou pulado
    pair: bool = True  # quem salvou antes disto tinha as duas mãos desligadas de fábrica
    move: bool = True  # quem salvou antes disto tinha o foco que salta de fábrica
    eyes: bool = False  # a calibração do olhar já foi oferecida


@dataclass(slots=True)
class Config:
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    gestures: GestureConfig = field(default_factory=GestureConfig)
    desktop: DesktopConfig = field(default_factory=DesktopConfig)
    eyes: EyesConfig = field(default_factory=EyesConfig)
    assist: AssistConfig = field(default_factory=AssistConfig)
    big: BigConfig = field(default_factory=BigConfig)
    stage: StageConfig = field(default_factory=StageConfig)
    look: LookConfig = field(default_factory=LookConfig)
    comfort: ComfortConfig = field(default_factory=ComfortConfig)
    presence: PresenceConfig = field(default_factory=PresenceConfig)
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    startup: StartupConfig = field(default_factory=StartupConfig)
    setup: SetupConfig = field(default_factory=SetupConfig)

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or data_dir() / "config.json"
        config = cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return config
        if not isinstance(raw, dict):
            return config
        if "presence" not in raw and isinstance(stage := raw.get("stage"), dict):
            # Antes desta seção existir as poses nasciam vazias; agora já vêm com algo útil
            for pose in ("horns", "three", "pinky"):
                if stage.get(pose) == "":
                    del stage[pose]
        _pair_on(raw)
        _move_by_hand(raw)
        for section in fields(config):
            values = raw.get(section.name)
            if not isinstance(values, dict):
                continue
            target = getattr(config, section.name)
            for item in fields(target):
                default = getattr(target, item.name)
                value = values.get(item.name, default)
                if isinstance(default, float) and type(value) is int:
                    value = float(value)
                if type(value) is type(default):
                    setattr(target, item.name, value)
        return config

    def save(self, path: Path | None = None) -> None:
        path = path or data_dir() / "config.json"
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        temp.replace(path)


def _move_by_hand(raw: dict) -> None:
    """O foco que salta deixou de ser o padrão: numa fileira de abas ele não saía de lá."""
    setup, gestures = raw.get("setup"), raw.get("gestures")
    if isinstance(setup, dict) and "move" in setup:
        return
    if isinstance(gestures, dict) and gestures.get("move") == "focus":
        del gestures["move"]


def _pair_on(raw: dict) -> None:
    """Os gestos de duas mãos passaram a vir ligados, menos para quem não usa a mão de apoio."""
    setup, big, stage = (raw.get(name) for name in ("setup", "big", "stage"))
    if not (isinstance(big, dict) and isinstance(stage, dict)):
        return
    if isinstance(setup, dict) and "pair" in setup:
        return
    if stage.get("support", True) is True:
        big.pop("two_hands", None)
