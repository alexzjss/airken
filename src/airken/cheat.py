"""A cola: o que cada gesto faz agora, neste programa. Só o que está ligado e o que mais serve.

Cada item é uma ``Option`` cujo ``id`` é o gesto (``catalog`` ou um ensinado) e cujo ``label`` é o
que ele faz; quem desenha acha a animação pelo ``id``. ``path``, se houver, é como se faz ali, no
lugar do nome do gesto.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from airken import catalog
from airken.config import Config
from airken.mine import OwnGesture
from airken.types import Context, Option, Scene

MOST = 8
STILL = "Palma parada por 1 s"

TITLES = {
    Scene.GENERAL: "O que dá para fazer aqui",
    Scene.BROWSER: "No navegador",
    Scene.VIDEO: "No vídeo",
    Scene.SLIDES: "Nos slides",
    Scene.PHOTOS: "Nas fotos",
}
# O que muda de sentido em cada lugar, do mais útil ao menos
HERE = {
    Scene.VIDEO: (
        ("scroll", "Para cima e para baixo: volume. Para os lados: tempo"),
        (
            "palm",
            "Para os lados: avança ou volta, tanto quanto a mão andar",
            "Palma aberta varrendo",
        ),
        ("arm", "Toca ou pausa", STILL),
        ("dial", "Gire: volume ou tempo do vídeo"),
        ("ring", "Para baixo: tela cheia e sair"),
    ),
    Scene.BROWSER: (
        ("scroll", "Rola. Impulso para os lados: volta ou avança a página"),
        ("palm", "Para os lados: troca de aba", "Palma aberta varrendo"),
        ("palm", "Empurrar avança uma tela; puxar fecha a aba", "Palma aberta para a frente"),
        ("flick", "Pula para o próximo link daquele lado"),
        ("ring", "Para baixo: nova aba, fechar aba, botões"),
    ),
    Scene.SLIDES: (
        ("scroll", "Impulso para os lados: troca de slide"),
        ("ring", "Para baixo: ações. Solte para escolher"),
    ),
    Scene.PHOTOS: (
        ("palm", "Para os lados: passa as fotos", "Palma aberta varrendo"),
        ("scroll", "Rola a foto ou a página"),
        ("ring", "Programas, janelas e ações"),
    ),
    Scene.GENERAL: (
        ("scroll", "Rola a página"),
        ("ring", "Programas, janelas e ações"),
        ("flick", "Pula para o próximo botão daquele lado"),
    ),
}
WRITING = (
    ("ring", "Para baixo: teclado no ar, copiar e colar"),
    ("arm", "Dita o texto", STILL),
)
PRESENTING = (
    ("present", "Troca de slide"),
    ("click", "Toque: amplia. Segurando: risca"),
    ("grab", "Apaga os riscos"),
    ("ring", "Cronômetro, tela preta e sair"),
)
# (gesto que empresta o desenho, o que faz, como se faz)
SIGHT = (
    ("click", "Clica no que está aceso", "Olhe e junte os dedos"),
    ("right", "Botão direito", "Olhe e junte polegar e médio"),
    ("grab", "Leva a janela para aquele lado", "Feche a mão, olhe para o lado, abra"),
    ("knob", "Rola a página", "Palma parada, inclinada"),
)
LIMBS = (
    ("sweep", "Próxima ou anterior", "Varrer com o braço"),
    ("throw", "Para cima amplia; para baixo minimiza", "Lançar ou puxar"),
    ("spread", "Todas as janelas", "Abrir os braços"),
)
POSES = ("three", "horns", "pinky")
ALWAYS = (
    ("click", "Clica. Segurando, arrasta"),
    ("right", "Botão direito"),
    ("grab", "Pega a janela e a move"),
    ("palm", "Troca de janela, para os lados"),
    ("fine", "Mira fina, com lupa"),
    ("support", "Move a janela de qualquer ponto"),
)


def title(context: Context, presenting: bool = False) -> str:
    if presenting:
        return "Apresentando"
    return "Escrevendo" if _writing(context) else TITLES[context.scene]


def _writing(context: Context) -> bool:
    return context.editing and context.scene is not Scene.VIDEO


def cheat(
    context: Context,
    config: Config,
    action: Callable[[str], str],
    name: Callable[[str], str],
    own: Sequence[OwnGesture] = (),
    presenting: bool = False,
) -> tuple[Option, ...]:
    """``action`` diz o que uma pose faz neste programa e ``name`` traduz isso para a pessoa."""
    if presenting:
        return tuple(Option(*item) for item in PRESENTING)
    if config.gestures.move == "eyes":
        shown = (*SIGHT, *(LIMBS if config.big.arms else ()))
        known = [item for item in shown if item[0] in catalog.BY_ID]
        return tuple(Option(gesture, what, path=how) for gesture, what, how in known)
    here = HERE[context.scene]
    if _writing(context):
        here = (*WRITING, *here)
    chosen = [(gesture, action(gesture)) for gesture in (*POSES, *(g.id for g in own))]
    # Se o que muda por programa está desligado, dois dedos só rolam em todo lugar
    if not config.big.context:
        here = HERE[Scene.GENERAL]
    found: dict[str, Option] = {}
    poses = ((gesture, name(what)) for gesture, what in chosen if what)
    for gesture, what, *how in (*here, *ALWAYS[:3], *poses, *ALWAYS[3:]):
        known = catalog.BY_ID["palm"] if how else catalog.BY_ID.get(gesture)
        if gesture not in found and (known is None or catalog.enabled(known, config)):
            found[gesture] = Option(gesture, what, path="".join(how))
    return tuple(found.values())[:MOST]
