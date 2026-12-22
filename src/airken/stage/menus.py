"""O conteúdo dos menus.

``Option.id`` é ``tipo:valor``: ``app:`` abre um programa, ``win:`` ativa uma janela, ``key:``
aperta um atalho, ``act:`` é uma ``Action``, ``layout:`` aplica um arranjo, ``obj:`` pega, solta,
escaneia ou envia, ``tray:`` cola um item da bandeja, ``macro:`` roda uma sequência e ``do:`` é
interno.
O anel tem oito lugares, em sentido horário a partir de cima. Cada coisa fica sempre no mesmo
lugar: depois de uns dias, a mão vai sem olhar.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from airken.types import Action, Context, Option, Scene

UP, UP_RIGHT, RIGHT, DOWN_RIGHT, DOWN, DOWN_LEFT, LEFT, UP_LEFT = range(8)
APP_SLOTS = (RIGHT, UP_RIGHT, DOWN_RIGHT, UP_LEFT, DOWN_LEFT)
EMPTY = Option("", "")

WINDOWS = Option("do:windows", "Janelas", "windows", menu="windows")
ACTIONS = Option("do:actions", "Ações", "actions", menu="actions")
SPEAK = Option("do:listen", "Falar", "mic", menu="listen")
DICTATE = Option("act:dictate", "Ditar", "mic")
BUTTONS = Option("do:labels", "Botões", "labels", menu="labels")
QUICK = Option("do:quick", "Central", "sliders", menu="quick")
LAYOUTS = Option("do:layouts", "Arranjos", "layout", menu="layouts")
COPY = Option("key:ctrl+c", "Copiar", "copy")
PASTE = Option("key:ctrl+v", "Colar", "paste")
UNDO = Option("key:ctrl+z", "Desfazer", "undo")

KEYBOARD = Option("do:keys", "Teclado", "keyboard", menu="keys")
OBJECTS = Option("do:objects", "Objetos", "tray", menu="objects")
OBJECT_MENU = (
    Option("obj:take", "Pegar a seleção", "take"),
    Option("obj:view", "Ver em 3D", "cube"),
    Option("do:tray", "Bandeja", "tray", menu="tray"),
    Option("do:space", "Janelas no espaço", "space", menu="space"),
    Option("obj:album", "Folhear a pasta", "file"),
    Option("do:hub", "Central completa", "hub", menu="hub"),
    Option("obj:phone", "Para o celular", "phone"),
    Option("obj:scan", "Mostrar à câmera", "camera"),
)
QUICK_MENU = (
    Option("act:volume_up", "Mais volume", "volume_up", repeat=0.12),
    Option("key:media_next", "Próxima", "next"),
    Option("act:play_pause", "Tocar ou pausar", "play"),
    Option("key:win+a", "Wi-Fi e brilho", "wifi"),
    Option("act:volume_down", "Menos volume", "volume_down", repeat=0.12),
    Option("key:win+n", "Notificações", "bell"),
    Option("key:media_prev", "Anterior", "prev"),
    Option("key:mute", "Sem som", "mute"),
)
# Enquanto se apresenta, o anel é outro: só o que serve no palco
PRESENT_MENU = (
    Option("key:b", "Tela preta", "moon"),
    Option("do:present-clock", "Cronômetro", "timer"),
    Option("key:pagedown", "Próximo", "next"),
    Option("do:present-clear", "Limpar riscos", "erase"),
    Option("do:present-exit", "Sair do modo", "close"),
    Option("key:home", "Primeiro slide", "first"),
    Option("key:pageup", "Anterior", "prev"),
    Option("do:main", "Menu comum", "actions", menu="main"),
)
BY_SCENE = {
    Scene.BROWSER: (
        Option("key:ctrl+t", "Nova aba", "plus"),
        Option("key:ctrl+w", "Fechar aba", "close"),
    ),
    Scene.VIDEO: (
        Option("key:f", "Tela cheia", "expand"),
        Option("key:esc", "Sair", "close"),
    ),
}
ELSEWHERE = (Option("key:ctrl+s", "Salvar", "save"), UNDO)


KNOWN = {
    option.id: option
    for option in (
        *(WINDOWS, ACTIONS, SPEAK, DICTATE, BUTTONS, QUICK, LAYOUTS, COPY, PASTE, UNDO, KEYBOARD),
        *(OBJECTS, *OBJECT_MENU, *QUICK_MENU, *ELSEWHERE),
        *(option for pair in BY_SCENE.values() for option in pair),
        Option("do:panel", "Painel rápido", "panel"),
        Option("do:help", "O que dá para fazer", "help"),
        Option("do:present", "Apresentar", "laser"),
        Option("do:draw", "Desenhar", "pen", menu="draw"),
        Option("do:last-window", "Janela anterior", "windows"),
        Option("key:win+shift+s", "Capturar a tela", "camera"),
        Option("key:enter", "Enter", "enter"),
    )
}
GLYPHS = {"key": "keyboard", "layout": "routine", "macro": "macro"}


def option_of(action: str, names: Mapping[str, str]) -> Option:
    """Uma ação qualquer como opção de menu; ``names`` traz os nomes dados pela pessoa."""
    if not action:
        return EMPTY
    if action in KNOWN:
        return KNOWN[action]
    kind, _, value = action.partition(":")
    short = value.replace("/", "\\").rsplit("\\", 1)[-1].removesuffix(".exe")
    path = value if kind == "app" and "\\" in value else ""
    return Option(action, names.get(action) or short, GLYPHS.get(kind, ""), path=path)


def main_menu(apps: Sequence[Option], voice: bool) -> tuple[Option, ...]:
    ring = [EMPTY] * 8
    ring[UP], ring[DOWN], ring[LEFT] = WINDOWS, ACTIONS, SPEAK if voice else DICTATE
    for slot, app in zip(APP_SLOTS, apps, strict=False):
        ring[slot] = app
    return tuple(ring)


def action_menu(context: Context) -> tuple[Option, ...]:
    first, second = BY_SCENE.get(context.scene, ELSEWHERE)
    if context.editing or context.secret:
        first = KEYBOARD
    return (BUTTONS, first, COPY, OBJECTS, second, LAYOUTS, PASTE, QUICK)


def palm_menu(context: Context) -> tuple[Option, ...]:
    """Uma opção por dedo, do polegar ao mínimo."""
    first, second = BY_SCENE.get(context.scene, ELSEWHERE)
    return (QUICK, KEYBOARD if context.editing else first, second, COPY, PASTE)


def layout_menu(names: Sequence[str]) -> tuple[Option, ...]:
    ring = [EMPTY] * 8
    for slot, name in zip((UP, RIGHT, DOWN, UP_RIGHT, DOWN_RIGHT, UP_LEFT), names, strict=False):
        ring[slot] = Option(f"layout:{name}", name, "layout")
    ring[LEFT] = Option("do:save-layout", "Guardar este", "save")
    return tuple(ring)


def action_of(option_id: str) -> Action | None:
    kind, _, value = option_id.partition(":")
    return Action(value) if kind == "act" and value in Action._value2member_map_ else None
