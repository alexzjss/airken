"""Conjuntos prontos de recursos: um ponto de partida, não uma trava.

Cada perfil só diz no que difere do Completo, que são os padrões. ``match`` reconhece o perfil
pelo que está ligado, então mexer num cartão já basta para virar "Personalizado".
"""

from __future__ import annotations

from dataclasses import dataclass

from airken.config import Config

# Só o que um perfil decide. Velocidade, treino, sons e monitor são da pessoa e ficam como estão.
FIELDS = {
    "gestures": ("fine", "flick"),
    "big": ("palm", "head", "two_hands", "body", "context"),
    "stage": (
        "ring", "zones", "dial", "support", "gaze", "desk",
        "horns", "three", "pinky", "tap_index", "tap_middle", "tap_ring", "tap_pinky",
    ),
    "presence": ("pause", "lock", "resume", "rest"),
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    name: str
    line: str
    points: tuple[str, ...]
    glyph: str
    changes: dict[str, object]


PROFILES = (
    Profile(
        "essential",
        "Essencial",
        "Poucos gestos, nada acontece sem querer",
        ("Apontar, clicar e rolar", "Anel de programas e ações", "Mover janelas"),
        "cursor",
        {
            "big.palm": False, "big.head": False, "big.context": False, "big.two_hands": False,
            "big.arms": False, "gestures.flick": False,
            "stage.dial": False, "stage.support": False, "stage.gaze": False, "stage.desk": False,
            "stage.horns": "", "stage.three": "", "stage.pinky": "",
            "presence.pause": False, "presence.lock": False, "presence.resume": False,
            "presence.rest": False,
        },
    ),
    Profile(
        "couch",
        "Sofá",
        "Vídeo, música e navegação de longe",
        ("Palma pausa e troca de janela", "Volume girando a mão", "Pausa o vídeo se você sair"),
        "play",
        {
            "big.two_hands": False,
            "stage.support": False, "stage.gaze": False, "stage.desk": False,
            "stage.horns": "", "stage.three": "",
            "presence.lock": False, "presence.rest": False,
        },
    ),
    Profile(
        "desk",
        "Mesa",
        "Gestos curtos ao lado do teclado",
        ("Toques do polegar sem erguer a mão", "O rosto escolhe a janela", "Pegar e jogar"),
        "keyboard",
        {"big.palm": False, "big.head": False, "stage.dial": False, "stage.horns": ""},
    ),
    Profile(
        "full",
        "Completo",
        "Tudo o que o airken sabe fazer",
        ("Todos os gestos e poses", "Duas mãos, rosto e mesa", "Desenho, bandeja e assistente"),
        "sparkle",
        {},
    ),
)  # fmt: skip


def _wanted(profile: Profile) -> dict[str, object]:
    base = Config()
    wanted = {
        f"{section}.{name}": getattr(getattr(base, section), name)
        for section, names in FIELDS.items()
        for name in names
    }
    return wanted | profile.changes


def apply(config: Config, profile_id: str) -> None:
    profile = next(p for p in PROFILES if p.id == profile_id)
    for key, value in _wanted(profile).items():
        section, name = key.split(".")
        setattr(getattr(config, section), name, value)


def match(config: Config) -> str:
    """O perfil em uso, ou vazio se a pessoa já mudou algo."""

    def same(key: str, value: object) -> bool:
        section, name = key.split(".")
        return getattr(getattr(config, section), name) == value

    for profile in PROFILES:
        if all(same(key, value) for key, value in _wanted(profile).items()):
            return profile.id
    return ""
