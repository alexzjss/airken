"""Todos os gestos num lugar só: como se faz, o que fazem, como se desligam e com o que brigam.

A tela de gestos, a cola e o tutorial leem daqui. Um gesto novo entra nesta lista e aparece
em todos.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from airken.config import Config
from airken.handmodel import CORNER, FIST, LOOSE, MIDDLE_PINCH, OPEN, PINCH, TWO, Pose

HORNS = Pose((0.0, 0.92, 0.95, 0.0), (0.0, 0.0, -0.014), 14)
THREE = Pose((0.0, 0.0, 0.0, 0.92), (0.0, 0.0, -0.014), 18)
THUMB = Pose((1.0, 1.0, 1.0, 1.0), (-0.075, -0.120, -0.015))
PINKY = Pose((0.92, 0.95, 0.95, 0.0), (0.0, 0.0, -0.014), 10)
SIDE = Pose((0.05, 0.62, 0.70, 0.70), (-0.006, 0.0, -0.012), 6)  # polegar ao lado do indicador
REST = Pose((0.40, 0.42, 0.45, 0.48), (-0.030, 0.0, -0.014), 6)  # apoiada na mesa
TAPS = tuple(
    Pose(
        tuple(0.52 if i == finger else 0.40 for i in range(4)), (-0.004, 0.004, -0.012),
        8 + 4 * finger,
    )
    for finger in range(4)
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Key:
    """Um instante da animação: a pose, onde a mão está (metros) e em quanto tempo chega ali."""

    pose: Pose
    x: float = 0.0
    y: float = 0.0
    secs: float = 0.5
    turn: float = 0.0  # graus
    spark: tuple[int, ...] = ()  # pontos da mão que se tocam aqui


@dataclass(frozen=True, slots=True)
class Gesture:
    id: str
    group: str
    title: str
    effect: str
    clip: tuple[Key, ...] = ()
    figure: str = ""  # em vez da mão: head, body ou apps
    switch: str = ""  # "seção.campo" que o liga; vazio = sempre ligado
    actions: tuple[tuple[str, str], ...] = ()  # (campo de stage, nome): a pessoa escolhe a ação
    points: tuple[tuple[float, float], ...] = ()  # um gesto próprio: a mão parada, em metros
    more: tuple[tuple[str, str], ...] = ()  # variações: (como, o quê)
    other: Pose | None = None  # a segunda mão, parada


def _hold(pose: Pose, *spark: int) -> tuple[Key, ...]:
    return (
        Key(LOOSE, secs=0.4),
        Key(pose, secs=0.35, spark=spark),
        Key(pose, secs=0.9, spark=spark),
    )


def _swing(pose: Pose, dx: float, dy: float) -> tuple[Key, ...]:
    return (Key(pose, -dx, -dy, 0.35), Key(pose, dx, dy, 0.5), Key(pose, dx, dy, 0.5))


TAP_CLIP = tuple(
    Key(pose, secs=0.16, spark=spark)
    for pose, spark in ((REST, ()), (TAPS[0], (4, 8)), (REST, ()), (TAPS[0], (4, 8)), (REST, ()))
) + (Key(REST, secs=0.8),)

GESTURES = (
    Gesture("arm", "Cursor", "Palma aberta por meio segundo", "Liga o cursor. Baixar a mão desliga",
            (Key(FIST, y=0.03, secs=0.3), Key(OPEN, secs=0.4), Key(OPEN, secs=1.0))),
    Gesture("move", "Cursor", "Mão relaxada em movimento",
            "Empurra o cursor, como o dedo num touchpad",
            (Key(LOOSE, -0.05, 0.01, 0.6), Key(LOOSE, 0.05, -0.02, 0.9), Key(LOOSE, 0.0, 0.02, 0.6))),
    Gesture("click", "Cursor", "Pinça: polegar no indicador", "Clica. Segurando e movendo, arrasta",
            (Key(LOOSE, secs=0.4), Key(PINCH, secs=0.18, spark=(4, 8)), Key(LOOSE, secs=0.25),
             Key(LOOSE, secs=0.6)),
            more=(("Pinça na borda da janela", "Redimensiona"),
                  ("Pinça segurada numa pergunta", "Aprova enviar, apagar ou comprar"))),
    Gesture("right", "Cursor", "Toque de polegar no médio", "Botão direito",
            (Key(OPEN, secs=0.4), Key(MIDDLE_PINCH, secs=0.18, spark=(4, 12)),
             Key(OPEN, secs=0.25), Key(OPEN, secs=0.6))),
    Gesture("scroll", "Cursor", "Dois dedos juntos", "Rola com embalo. Separe os dedos para apontar",
            (Key(TWO, 0, 0.035, 0.4), Key(TWO, 0, -0.012, 0.6), Key(TWO, 0, 0.035, 0.6)),
            more=(("Navegador: peteleco para os lados", "Página anterior ou seguinte"),)),
    Gesture("step", "Cursor", "Mover a mão uns 2 cm para um lado",
            "Só com “O foco salta” ligado em Ajustes: vai ao próximo botão. Ficar lá segue andando",
            (Key(LOOSE, -0.01, 0, 0.6), Key(LOOSE, 0.025, 0, 0.15), Key(LOOSE, 0.025, 0, 0.7)),
            more=(("Movimento longo", "Vai direto aonde ele aponta"),
                  ("Sem botões conhecidos na tela", "Aparece o cursor: 20 cm de mão são a tela"))),
    Gesture("fine", "Cursor", "Polegar na lateral do indicador", "Cursor fino, com lupa, para mirar",
            (Key(LOOSE, secs=0.4), Key(SIDE, -0.01, 0, 0.3, spark=(4, 6)),
             Key(SIDE, 0.012, 0, 1.2, spark=(4, 6))), switch="gestures.fine"),
    Gesture("flick", "Cursor", "Peteleco: movimento curto e rápido",
            "Pula para o próximo botão daquele lado",
            (Key(LOOSE, -0.03, 0, 0.6), Key(LOOSE, 0.035, 0, 0.13), Key(LOOSE, 0.035, 0, 0.7)),
            switch="gestures.flick"),
    Gesture("ring", "Anel", "Segurar polegar e médio", "Abre o anel; vá na direção e solte",
            (Key(OPEN, secs=0.4), Key(MIDDLE_PINCH, secs=0.2, spark=(4, 12)),
             Key(MIDDLE_PINCH, secs=0.4, spark=(4, 12)),
             Key(MIDDLE_PINCH, 0.035, -0.035, 0.35, spark=(4, 12)), Key(OPEN, 0.035, -0.035, 0.3)),
            switch="stage.ring",
            more=(("Para cima e solte logo", "Volta para a janela anterior"),
                  ("Para cima e espere", "Mostra as janelas abertas"),
                  ("Para baixo", "Ações: copiar, colar, objetos, arranjos"),
                  ("Solte no meio", "O anel fica aberto para escolher com calma"),
                  ("Fechar a mão ou puxá-la para si", "Cancela"))),
    Gesture("dial", "Anel", "Segurar polegar e médio e girar", "Volume, brilho, zoom ou tempo do vídeo",
            (Key(MIDDLE_PINCH, secs=0.3, turn=-28, spark=(4, 12)),
             Key(MIDDLE_PINCH, secs=0.8, turn=28, spark=(4, 12)),
             Key(MIDDLE_PINCH, secs=0.8, turn=-28, spark=(4, 12))), switch="stage.dial"),
    Gesture("grab", "Janelas", "Fechar a mão de uma vez", "Agarra a janela sob o cursor, ou a ativa se você não mirou",
            (Key(LOOSE, -0.03, 0, 0.4), Key(FIST, -0.03, 0, 0.15), Key(FIST, 0.045, -0.01, 0.6),
             Key(OPEN, 0.045, -0.01, 0.3)),
            more=(("Lançar para cima ou para baixo", "Maximiza ou minimiza"),
                  ("Lançar para os lados", "Encaixa em metade da tela"),
                  ("Segurar no canto superior direito", "Fecha a janela"))),
    Gesture("zones", "Janelas", "Levar a janela até uma borda", "Encaixa onde a prévia mostra",
            (Key(FIST, -0.04, 0.01, 0.4), Key(FIST, 0.07, 0.01, 0.6), Key(OPEN, 0.07, 0.01, 0.4)),
            switch="stage.zones"),
    Gesture("palm", "Mão inteira", "Palma aberta varrendo", "Troca de janela, para os lados",
            _swing(OPEN, 0.08, 0), switch="big.palm",
            more=(("Para cima", "Mostra todas as janelas"), ("Para baixo", "Área de trabalho"),
                  ("Parada por 1 s", "Toca ou pausa; num campo de texto, dita"),
                  ("No navegador, para os lados", "Troca de aba"),
                  ("No navegador, empurrar", "Avança uma tela"),
                  ("No navegador, puxar", "Fecha a aba"),
                  ("Nas fotos, para os lados", "Passa as fotos"))),
    Gesture("knob", "Mão inteira", "Palma aberta parada, e gire",
            "Volume do que estiver tocando, mesmo atrás de outro programa",
            (Key(OPEN, secs=0.9), Key(OPEN, secs=0.5, turn=45), Key(OPEN, secs=0.5, turn=0)),
            switch="big.palm",
            more=(("Inclinar para a frente ou para trás", "Rola a página até a mão voltar"),
                  ("Dois dedos num impulso, logo depois", "Troca de faixa"))),
    Gesture("thumb", "Mão inteira", "Polegar para cima ou para baixo",
            "Responde sim ou não: perguntas do airken, caixas do Windows e sugestões",
            (Key(LOOSE, secs=0.4), Key(THUMB, secs=1.2)), switch="stage.answers",
            more=(("Acenar com a cabeça", "Também responde às perguntas do airken"),
                  ("Varrer com a palma", "Dispensa uma sugestão"),
                  ("Num formulário do navegador", "Próximo campo ou anterior; no fim, o botão"))),
    Gesture("undo", "Mão inteira", "Balançar a mão três vezes",
            "Desfaz a última troca de aba ou de janela, aba fechada ou janela movida",
            (Key(LOOSE, 0.05, 0, 0.18), Key(LOOSE, -0.05, 0, 0.18), Key(LOOSE, 0.05, 0, 0.18),
             Key(LOOSE, -0.05, 0, 0.18), Key(LOOSE, 0, 0, 0.8))),
    Gesture("apps", "Mão inteira", "O mesmo gesto, conforme o programa",
            "No vídeo, dois dedos mudam volume e tempo; na apresentação, trocam de slide",
            figure="apps", switch="big.context"),
    Gesture("three", "Suas poses", "Três dedos, sem o mínimo", "", _hold(THREE),
            actions=(("three", "Ação"),)),
    Gesture("horns", "Suas poses", "Indicador e mínimo", "", _hold(HORNS),
            actions=(("horns", "Ação"),)),
    Gesture("pinky", "Suas poses", "Só o mínimo", "", _hold(PINKY), actions=(("pinky", "Ação"),)),
    Gesture("desk", "Na mesa", "Dois toques do polegar num dedo",
            "Com a mão apoiada, um atalho por dedo", TAP_CLIP, switch="stage.desk",
            actions=(("tap_index", "Indicador"), ("tap_middle", "Médio"), ("tap_ring", "Anelar"),
                     ("tap_pinky", "Mínimo"))),
    Gesture("present", "Nos slides", "Peteleco para os lados", "Troca de slide, durante a apresentação",
            (Key(LOOSE, 0.035, 0, 0.5), Key(LOOSE, -0.035, 0, 0.14), Key(LOOSE, -0.035, 0, 0.7)),
            switch="stage.present",
            more=(("A mão", "Vira um ponteiro luminoso"),
                  ("Toque de pinça", "Amplia aquele ponto; de novo, volta"),
                  ("Pinça segurada", "Risca o slide. Fechar a mão apaga"),
                  ("Segurar polegar e médio", "Cronômetro, tela preta e sair"))),
    Gesture("gaze", "Na mesa", "Virar o rosto para outra janela", "O teclado passa para ela",
            figure="head", switch="stage.gaze"),
    Gesture("support", "Duas mãos", "Uma mão segura, a outra age",
            "Apoio aberto e pinça da outra: move a janela de qualquer ponto",
            (Key(LOOSE, 0.0, 0, 0.4), Key(PINCH, 0.0, 0, 0.2, spark=(4, 8)),
             Key(PINCH, 0.05, -0.02, 0.6, spark=(4, 8)), Key(LOOSE, 0.05, -0.02, 0.3)),
            switch="stage.support", other=OPEN,
            more=(("Apoio aberto que se fecha", "A outra mão seleciona texto"),
                  ("Apoio com dois dedos", "Subir e descer a outra dá zoom"))),
    Gesture("two_hands", "Duas mãos", "Fechar as duas juntas e afastar",
            "Dois punhos redimensionam a janela, duas pinças dão zoom",
            (Key(FIST, -0.02, 0, 0.4), Key(FIST, 0.04, 0, 0.8), Key(FIST, -0.02, 0, 0.8)),
            switch="big.two_hands", other=FIST),
    Gesture("spread", "Duas mãos", "Mãos fechadas juntas e abrir os braços",
            "Abre todas as janelas no ar",
            (Key(FIST, -0.05, 0.03, 0.5), Key(OPEN, 0.05, -0.03, 0.3), Key(OPEN, 0.05, -0.03, 0.7)),
            switch="big.two_hands", other=FIST,
            more=(("Abertas e recolher para baixo, fechando", "Guarda; de novo, área de trabalho"),
                  ("Só afastar ou juntar as palmas", "Também abre e guarda"))),
    Gesture("frame", "Duas mãos", "Moldura com indicadores e polegares",
            "Captura aquela parte da tela e deixa pronta para colar",
            (Key(CORNER, 0.03, 0, 0.5), Key(CORNER, 0.0, 0, 1.2)),
            switch="big.two_hands", other=CORNER,
            more=(("Desfazer a pose antes de 1 s", "Cancela"),)),
    Gesture("divide", "Duas mãos", "Com a janela no punho, fechar a outra mão",
            "Divide a tela com a janela de trás; mover as duas muda a divisão",
            (Key(FIST, 0.0, 0, 0.8), Key(FIST, 0.04, 0, 0.6), Key(FIST, -0.02, 0, 0.6)),
            switch="big.two_hands", other=FIST),
    Gesture("fingers", "Duas mãos", "Apontar para os dedos da outra palma",
            "Mostra cinco ações do programa, uma por dedo. Pinça escolhe",
            (Key(LOOSE, 0.05, 0, 0.4), Key(LOOSE, 0.0, 0, 0.5), Key(PINCH, 0, 0, 0.3, spark=(4, 8)),
             Key(LOOSE, 0, 0, 0.4)),
            switch="stage.support", other=OPEN),
    Gesture("space", "No ar", "Central, janelas no espaço e objetos 3D",
            "Anel → Ações → Objetos. Pinça pega, gira e joga",
            (Key(LOOSE, -0.03, 0, 0.4), Key(PINCH, -0.03, 0, 0.2, spark=(4, 8)),
             Key(PINCH, 0.04, -0.015, 0.5, spark=(4, 8)), Key(LOOSE, 0.05, -0.02, 0.2),
             Key(LOOSE, 0.05, -0.02, 0.5)),
            more=(("Jogar uma janela para o lado", "Encaixa ou manda ao outro monitor"),
                  ("Jogar para cima ou para baixo", "Tela cheia ou minimiza"),
                  ("Soltar uma janela sobre outra", "Empilha; duas pinças abrindo desempilham"),
                  ("Duas pinças", "Aproximam e giram o cartão ou o objeto"),
                  ("Dois punhos se afastando", "Desmontam o objeto 3D"),
                  ("Fechar a mão", "Sai"))),
    Gesture("album", "No ar", "Folhear uma pasta",
            "Anel → Ações → Objetos. Um arquivo por vez; nada muda até você sair",
            (Key(OPEN, -0.06, 0, 0.4), Key(OPEN, 0.06, 0, 0.35), Key(LOOSE, 0, 0, 0.4),
             Key(PINCH, 0, 0, 0.3, spark=(4, 8)), Key(PINCH, 0.07, 0, 0.3, spark=(4, 8)),
             Key(LOOSE, 0.07, 0, 0.4)),
            more=(("Varrer com a palma", "Passa para o próximo ou volta"),
                  ("Puxar a mão, ou um toque de pinça", "Abre o arquivo"),
                  ("Pinça e jogar para o lado", "Separa naquela pasta"),
                  ("Pinça e jogar para baixo", "Separa para a Lixeira"),
                  ("Balançar a mão", "Desfaz o último"),
                  ("Fechar a mão", "Confirma e sai"))),
    Gesture("around", "Corpo", "Virar o rosto e empurrar ou puxar",
            "Deixa a janela em uso naquele lado, ou traz a que está lá",
            figure="head", switch="stage.places",
            more=(("À esquerda, à direita ou para o alto", "São três lugares"),
                  ("Com algo na mão", "Guarda o texto, a imagem ou o arquivo"))),
    Gesture("head", "Corpo", "Olhar para fora da tela", "Pausa o controle até você voltar",
            figure="head", switch="big.head"),
    Gesture("sweep", "Braço inteiro", "Varrer com o braço para um lado",
            "Troca de janela, aba, foto ou slide. Repita para seguir; a volta não conta",
            figure="body", switch="big.arms",
            more=(("Os dois braços para o mesmo lado", "A janela vai para aquela metade da tela"),
                  ("Precisa do rosto", "Funciona com “O rosto leva o cursor” e você virado para a tela"))),
    Gesture("throw", "Braço inteiro", "Mão fechada que sobe e se abre",
            "Amplia a janela onde está o cursor",
            (Key(FIST, 0, 0.05, 0.4), Key(OPEN, 0, -0.05, 0.25), Key(OPEN, 0, -0.05, 0.7)),
            switch="big.arms",
            more=(("Mão aberta que desce e se fecha", "Minimiza essa janela"),
                  ("Braços cruzados", "Pausa; cruze de novo para retomar"))),
    Gesture("body", "Corpo", "Braços e tronco", "Braços cruzados pausam; braço erguido mostra janelas",
            figure="body", switch="big.body",
            more=(("Inclinar-se para a frente ou para trás", "Zoom"),)),
)  # fmt: skip
GROUPS = tuple(dict.fromkeys(gesture.group for gesture in GESTURES))
BY_ID = {gesture.id: gesture for gesture in GESTURES}


def _get(config: Config, path: str) -> object:
    section, name = path.split(".")
    return getattr(getattr(config, section), name)


def enabled(gesture: Gesture, config: Config) -> bool:
    if gesture.switch:
        return bool(_get(config, gesture.switch))
    if gesture.actions:
        return any(getattr(config.stage, name) for name, _ in gesture.actions)
    return True


def set_enabled(gesture: Gesture, config: Config, on: bool) -> None:
    """Desligar uma pose tira a ação dela; religar devolve a de fábrica."""
    if gesture.switch:
        section, name = gesture.switch.split(".")
        setattr(getattr(config, section), name, on)
        return
    fresh = Config().stage
    for name, _ in gesture.actions:
        setattr(config.stage, name, getattr(fresh, name) if on else "")


def conflicts(
    config: Config,
    names: Iterable[tuple[str, str]] = (),
    own: Iterable[tuple[Gesture, str]] = (),
) -> dict[str, str]:
    """Avisos por gesto. ``names`` traduz ids de ação para o texto que a pessoa conhece e
    ``own`` são os gestos ensinados, com a ação de cada um."""
    found: dict[str, str] = {}
    labels = dict(names)
    owners: dict[str, list[Gesture]] = {}
    for gesture in GESTURES:
        if enabled(gesture, config):
            for name, _ in gesture.actions:
                if action := getattr(config.stage, name):
                    owners.setdefault(action, []).append(gesture)
    for gesture, action in own:
        if action:
            owners.setdefault(action, []).append(gesture)
    for action, users in owners.items():
        if len(users) > 1:
            for gesture in users:
                others = [u.title for u in users if u is not gesture]
                if others and gesture.id not in found:
                    label = labels.get(action, "a mesma ação")
                    found[gesture.id] = f"“{label}” também está em “{others[0]}”"
    return found
