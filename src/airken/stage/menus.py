"""O conteúdo dos menus.

``Option.id`` é ``tipo:valor``: ``app:`` abre um programa, ``win:`` ativa uma janela, ``key:``
aperta um atalho, ``act:`` é uma ``Action``, ``layout:`` aplica um arranjo e ``do:`` é interno.
O anel tem oito lugares, em sentido horário a partir de cima. Cada coisa fica sempre no mesmo
lugar: depois de uns dias, a mão vai sem olhar.
"""

from __future__ import annotations

from collections.abc import Sequence

from airken.types import Action, Context, Option, Scene

UP, UP_RIGHT, RIGHT, DOWN_RIGHT, DOWN, DOWN_LEFT, LEFT, UP_LEFT = range(8)
APP_SLOTS = (RIGHT, UP_RIGHT, DOWN_RIGHT, UP_LEFT, DOWN_LEFT)
EMPTY = Option("", "")

WINDOWS = Option("do:windows", "Janelas", "\ue7c4", menu="windows")
ACTIONS = Option("do:actions", "Ações", "\ue945", menu="actions")
SPEAK = Option("do:listen", "Falar", "\ue720", menu="listen")
DICTATE = Option("act:dictate", "Ditar", "\ue720")
BUTTONS = Option("do:labels", "Botões", "\ue8b0", menu="labels")
QUICK = Option("do:quick", "Central", "\ue9e9", menu="quick")
LAYOUTS = Option("do:layouts", "Arranjos", "\ue8a9", menu="layouts")
COPY = Option("key:ctrl+c", "Copiar", "\ue8c8")
PASTE = Option("key:ctrl+v", "Colar", "\ue77f")
UNDO = Option("key:ctrl+z", "Desfazer", "\ue7a7")

QUICK_MENU = (
    Option("act:volume_up", "Mais volume", "\ue995", repeat=0.12),
    Option("key:media_next", "Próxima", "\ue893"),
    Option("act:play_pause", "Tocar ou pausar", "\ue768"),
    Option("key:win+a", "Wi-Fi e brilho", "\ue701"),
    Option("act:volume_down", "Menos volume", "\ue993", repeat=0.12),
    Option("key:win+n", "Notificações", "\ue91c"),
    Option("key:media_prev", "Anterior", "\ue892"),
    Option("key:mute", "Sem som", "\ue74f"),
)
BY_SCENE = {
    Scene.BROWSER: (
        Option("key:ctrl+t", "Nova aba", "\ue710"),
        Option("key:ctrl+w", "Fechar aba", "\ue711"),
    ),
    Scene.VIDEO: (
        Option("key:f", "Tela cheia", "\ue740"),
        Option("key:esc", "Sair", "\ue711"),
    ),
}
ELSEWHERE = (
    Option("key:ctrl+s", "Salvar", "\ue74e"),
    Option("key:win+v", "Bandeja", "\uf0e3"),  # tudo o que foi copiado
)


def main_menu(apps: Sequence[Option], voice: bool) -> tuple[Option, ...]:
    ring = [EMPTY] * 8
    ring[UP], ring[DOWN], ring[LEFT] = WINDOWS, ACTIONS, SPEAK if voice else DICTATE
    for slot, app in zip(APP_SLOTS, apps, strict=False):
        ring[slot] = app
    return tuple(ring)


def action_menu(context: Context) -> tuple[Option, ...]:
    first, second = BY_SCENE.get(context.scene, ELSEWHERE)
    return (BUTTONS, first, COPY, second, UNDO, LAYOUTS, PASTE, QUICK)


def layout_menu(names: Sequence[str]) -> tuple[Option, ...]:
    ring = [EMPTY] * 8
    for slot, name in zip((UP, RIGHT, DOWN, UP_RIGHT, DOWN_RIGHT, UP_LEFT), names, strict=False):
        ring[slot] = Option(f"layout:{name}", name, "\ue8a9")
    ring[LEFT] = Option("do:save-layout", "Guardar este", "\ue74e")
    return tuple(ring)


def action_of(option_id: str) -> Action | None:
    kind, _, value = option_id.partition(":")
    return Action(value) if kind == "act" and value in Action._value2member_map_ else None
