"""O palco: menus, saltos e encaixes que ficam entre os gestos e o Windows.

Existe para a mão andar pouco. Tudo se abre em volta do cursor e se escolhe por direção, não por
pontaria. Um só gesto novo, segurar polegar e médio, leva a tudo; os outros só mudam de sentido
enquanto algo está aberto: clicar escolhe, fechar a mão ou puxá-la cancela, empurrar confirma.

Sem relógio nem sistema próprios: o tempo vem de quem chama e o Windows fica atrás de ``Shell``.
"""

from __future__ import annotations

import json
import math
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Protocol

from airken.config import StageConfig
from airken.objects.ink import Ink
from airken.stage import dial, hop, menus
from airken.stage.album import Album, Folder
from airken.stage.hub import Hub
from airken.stage.keyboard import AirKeyboard
from airken.stage.space import Space
from airken.stage.viewer import Model, Viewer
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    CloseGrabbed,
    Command,
    Context,
    EngineState,
    Flick,
    GrabEnd,
    GrabMove,
    GrabStart,
    Mode,
    MoveTo,
    Option,
    ReleaseAll,
    ResizeStart,
    RingEnd,
    RingMove,
    RingStart,
    Scene,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
    StageView,
    Target,
    TargetSet,
    TargetSource,
    Zoom,
)
from airken.zones import LABELS, NEXT_SCREEN, SCREENS, ZONES, zone_at

__all__ = ["Shell", "Stage"]

DEAD = 0.015  # m; perto do centro ainda não há escolha
FAR = 0.045  # m; indo tão longe, o próximo menu abre sem esperar
DWELL = 0.35  # s sobre uma opção que abre outro menu
SWITCH = math.radians(8)  # folga para trocar de opção na divisa entre duas
HAND_RADIUS = 0.05  # m de mão que levam o ponto até as opções
STEP = 0.022  # m por cartão ou botão, segurando
RING_ROOM = 0.21  # alturas de tela em volta do centro
PICK_FROM = 0.045  # alturas; num anel solto, mais perto do centro que isto é fechar
IDLE_CLOSE = 7.0  # s com um menu solto sem ninguém mexer nele
KEYS_CLOSE = 45.0  # s sem digitar nada
ZOOM = 2.0
TAP_SIZE = 0.012  # alturas de tela; uma pinça que andou menos que isto é um toque
ASK_SECONDS, ASK_HOLD = 15.0, 0.5
PAUSE = 1.0  # s sem passos
SHORT_FLICK = 0.045  # m; até aqui é "o próximo", além é "lá longe"
CARRIED = 0.12  # alturas de tela até uma janela agarrada poder encaixar
THROW = 0.035  # m; com algo na mão, menos que isto ainda é só mirar
MANY, BAR = 5, 0.955  # para andar só saltando; a barra de tarefas não conta como conteúdo
REMEMBER = 1.5  # s; depois de um clique a tela é lida de novo e o foco não pode sumir
FEW = 3  # com menos elementos que isto conhecidos, o cursor comum é melhor
SWEEP_EVERY, SWEEP_FRESH, SETTLE = 1.0, 3.0, 0.15
MAX_LABELS = 80
COLUMNS, MAX_CARDS = 4, 12
HELP_AFTER = 1.8  # s com o anel aberto e nada escolhido até aparecer a cola
HELP_CLOSE = 25.0
SCENES = ("space", "hub", "model", "album")  # ocupam a tela toda
FIST_CLOSES = 0.5  # s de mão fechada para sair delas
CARD, CARD_GAP = (0.20, 0.22), 0.02  # frações da tela


class Shell(Protocol):
    """O que os menus pedem ao sistema. Nada aqui bloqueia."""

    def apps(self) -> Sequence[Option]: ...

    def windows(self) -> Sequence[Option]:
        """Abertas, da frente para trás."""
        ...

    def layouts(self) -> Sequence[str]: ...

    def run(self, option_id: str) -> None: ...

    def ask_levels(self) -> None:
        """Lê volume e brilho em segundo plano; ``level`` os dá depois."""
        ...

    def level(self, name: str) -> float | None: ...

    def set_level(self, name: str, value: float) -> None: ...


class Stage:
    """``map`` recebe os comandos dos gestos e devolve os que devem chegar ao Windows."""

    def __init__(
        self, shell: Shell, targets: TargetSource | None = None, config: StageConfig | None = None
    ) -> None:
        self._shell = shell
        self._targets = targets
        self.config = config or StageConfig()
        self.aspect = 16 / 9
        self.size = 1.0  # dos menus, como a pessoa escolheu
        # O que ela pôs em cada lugar do anel: posição → opção. As outras seguem automáticas
        self.rings: Callable[[str], Mapping[int, Option]] = lambda menu: {}
        self.neighbours: frozenset[str] = frozenset()  # lados com outro monitor
        self.can_listen = False
        # "start"; "stop" = terminou de falar; "discard" = desistiu
        self.on_listen: Callable[[str], None] = lambda what: None
        self.on_sound: Callable[[str], None] = lambda name: None
        # Dá a função que pontua cada elemento pelo costume
        self.usual: Callable[[float], Callable[[Target], float]] = lambda aspect: lambda item: 0.0
        # Pegar, jogar, escanear: "take", "scan", "left"… ou o número de um item da bandeja
        self.on_object: Callable[[str], None] = lambda what: None
        self.tray: Callable[[], Sequence[Option]] = lambda: ()
        # Os gestos que servem agora: título e um por opção (``airken.cheat``)
        self.cheat: Callable[[Context, bool], tuple[str, Sequence[Option]]] = lambda *_: ("", ())
        self.carrying = False  # há algo na mão: o peteleco o joga
        self.ink = Ink()
        self.keyboard: AirKeyboard | None = None
        self.presenting = False
        self._auto = False  # começou sozinha, com os slides: termina com eles
        self._declined = False  # saiu no meio destes slides: não volta até os próximos
        self._zoom: tuple[float, float] | None = None
        self.album = Folder()  # o que o álbum mostra ao abrir
        self.model: Callable[[], Model] = Model  # o objeto aberto no visualizador
        self._scene: Space | Viewer | Hub | Album | None = None  # ocupa a tela toda até ser fechada
        self._fist: float | None = None  # quando a mão fechou com uma dessas aberta
        self._clock: float | None = None
        self.moved_to: tuple[float, float] | None = None  # o motor precisa seguir daqui
        self._lock = threading.RLock()  # perguntas chegam de outra thread
        self._context = Context()
        self._ask: tuple[str, Callable[[bool], None], float] | None = None
        self._ask_down: float | None = None
        self._changed = self._swept = -math.inf
        self._steps: tuple[tuple[Target, ...], float] = ((), -math.inf)  # o foco anda entre estes
        self._t = 0.0
        self._view = StageView()
        self._lent: StageView | None = None
        self._offered: StageView | None = None
        self._beside: StageView | None = None
        self.closer: StageView | None = None  # a segunda olhada: ampliação ou cartões
        self._known: tuple[tuple[Target, ...], float] = ((), -math.inf)
        # Com o olhar no comando, quem clica é ele. Falso = ele não está
        self.on_press: Callable[[str, int], bool] = lambda button, count: False
        self.on_number: Callable[[int], bool] = lambda number: False
        # Cliques pedidos por escolha ou por voz: onde (None = no cursor), botão e quantos
        self._clicks: list[tuple[tuple[float, float] | None, str, int]] = []
        self._pointer = (0.5, 0.5)
        self._dial = dial.Dial(shell.level, shell.set_level)
        self._clear()

    # --- para a interface e o pipeline ---

    @property
    def view(self) -> StageView:
        if self._view.kind:
            return self._view
        return self.closer or self._lent or self._beside or self._offered or self._view

    def lend(self, view: StageView | None) -> None:
        """Mostra algo que não é menu daqui; qualquer menu ou pergunta tem a vez."""
        self._lent = view

    def surround(self, view: StageView | None) -> None:
        """O que há no lado da mesa para onde a pessoa olha."""
        self._beside = view

    def offer(self, view: StageView | None) -> None:
        """O cartão de sugestão: só aparece se nada mais ocupa a tela."""
        self._offered = view

    @property
    def asking(self) -> bool:
        return self._ask is not None

    def pick(self, option: Option) -> None:
        """Faz o que a opção diz, escolhida fora de um menu."""
        with self._lock:
            if option.menu:
                self._open(option.menu, self._pointer, sticky=True)
            elif option.id:
                self._run(option.id)

    @property
    def open(self) -> bool:
        """Há algo a confirmar ou cancelar."""
        return self._menu not in ("", "draw") or self._ask is not None

    @property
    def can_flick(self) -> bool:
        if self._menu:
            return self._sticky and self._view.kind == "ring"
        if self.presenting:
            return self._ask is None
        if self.carrying:
            return self._ask is None
        return self._ask is None and len(self._everywhere()) >= FEW

    @property
    def can_step(self) -> bool:
        """Há bastante conhecido na tela para andar sem cursor nenhum."""
        if self._menu or self._scene is not None or self.presenting or self.carrying:
            return False
        if self._ask is not None:
            return False
        items = self._everywhere()
        if sum(item.y1 < BAR for item in items) >= MANY:
            self._steps = items, self._t
        return self._t - self._steps[1] < REMEMBER

    @property
    def known(self) -> tuple[Sequence[Target], bool]:
        """O que dá para escolher agora, e se são opções de um menu nosso."""
        if self._view.kind and self._view.kind != "zone":
            return self._view.boxes, True
        if found := self._everywhere():
            self._known = found, self._t
        return (self._known[0] if self._t - self._known[1] < REMEMBER else ()), False

    @property
    def numbered(self) -> bool:
        """Há números na tela esperando um deles."""
        return self._view.kind == "labels" or (self.closer is not None and self.closer.sticky)

    def near(self, place: tuple[float, float]) -> tuple[float, float]:
        """O elemento mais perto do ponto, se o foco anda saltando; senão, o próprio ponto."""
        items = self._steps[0] if self.can_step else ()
        found = hop.nearest(items, *place, self.aspect)
        return hop.centre(items[found]) if found >= 0 else place

    def reset(self) -> None:
        with self._lock:
            self._stop_listening("discard")
            self._answer(False)
            self.ink.clear()
            self.presenting, self._zoom, self._clock = False, None, None
            self._clear()
            self._clicks.clear()

    def ask(self, prompt: str, reply: Callable[[bool], None]) -> None:
        """Pergunta de sim ou não. ``reply`` é chamado uma única vez."""
        with self._lock:
            self._answer(False)
            self._close()
            self._ask, self._ask_down = (prompt, reply, self._t), None
            if self.presenting:
                self._zoom = None
            self._view = StageView("ask", prompt)

    def answer(self, yes: bool) -> bool:
        """Resposta vinda de fora (voz ou painel). Falso se não havia pergunta."""
        with self._lock:
            had = self._ask is not None
            self._answer(yes)
            return had

    def gesture(self, name: str) -> None:
        """``push`` escolhe e ``pull`` cancela o que estiver aberto.

        Uma pergunta só se cancela assim: enviar ou apagar algo exige a pinça segurada, porque a
        câmera às vezes vê um empurrão onde não houve.
        """
        with self._lock:
            if self._ask is not None:
                if name == "pull":
                    self._answer(False)
            elif isinstance(self._scene, Album):
                if name == "pull":
                    self._scene.open()
                    self._after_scene(False)
            elif self._scene is not None:
                return  # empurrar e puxar também acontecem ao girar um objeto
            elif self._view.kind == "dial":
                return  # girar também muda o tamanho da mão na imagem
            elif self._menu and name == "pull":
                self._cancel()
            elif self._menu and self._sticky and self._view.selected >= 0:
                self._choose(self._view.selected)

    def undo_scene(self) -> bool:
        """Desfaz dentro do álbum. Falso se não é ele que está aberto."""
        with self._lock:
            if not isinstance(self._scene, Album):
                return False
            self._scene.undo()
            self._view = self._scene.view
            return True

    def show(self, menu: str) -> None:
        """Abre um menu sem passar pelo anel. ``draw`` ou ``keys`` de novo sai."""
        with self._lock:
            if menu == "present":
                self._present(not self.presenting)
                return
            if self._ask is None:
                same = self._menu == menu and menu in ("draw", "keys", "help", *SCENES)
                self._close()
                if same:
                    self.on_sound("cancel")
                    return
                self._open(menu, self._pointer, sticky=True)

    @property
    def showing(self) -> str:
        return self._view.kind

    def wipe(self) -> None:
        with self._lock:
            self.ink.clear()
            if self._menu == "draw":
                self._view = replace(self._view, reading=str(self.ink.revision))

    def choose_label(self, number: int) -> bool:
        if self.closer is not None and not self._view.kind:
            return self.on_number(number)
        with self._lock:
            boxes = self._view.boxes if self._view.kind == "labels" else ()
            if not 0 < number <= len(boxes):
                return False
            self._choose(number - 1)
            return True

    def press(self, button: str = "left", count: int = 1) -> None:
        """Clica onde o cursor está, no próximo passo."""
        if self.on_press(button, count):
            return
        with self._lock:
            self._clicks.append((None, button, count))

    def listening(self, title: str) -> None:
        with self._lock:
            if self._menu == "listen":
                self._view = replace(self._view, title=title)

    def heard(self) -> None:
        """A fala terminou por conta própria: o aviso some sem pedir nada ao microfone."""
        with self._lock:
            if self._menu == "listen":
                held, self._menu = not self._sticky, ""
                self._close()
                self._muted = RingEnd if held else None

    def close(self) -> None:
        with self._lock:
            self._close()

    # --- passo ---

    def map(
        self,
        commands: Sequence[Command],
        state: EngineState,
        t: float,
        context: Context | None = None,
    ) -> tuple[Command, ...]:
        with self._lock:
            if (gap := t - self._t) > PAUSE:
                # Com o controle desligado este relógio parou; o que abriu nesse meio começa agora
                self._chosen_t += gap
                self._acted_t += gap
                if self._ask is not None:
                    self._ask = (*self._ask[:2], self._ask[2] + gap)
            self._t = t
            self._context = context or Context()
            self._pointer = state.cursor or self._pointer
            self._follow_slides()
            out: list[Command] = []
            for command in commands:
                self._take(command, out)
            self._pass_time(state, t)
            clicks, self._clicks = self._clicks, []
            for place, button, count in clicks:
                if place is not None:
                    self._go(place, out)
                spot = place or self._pointer
                out += (ButtonDown(*spot, button), ButtonUp(*spot, button)) * count
                self._changed = t
            return tuple(out)

    def _take(self, command: Command, out: list[Command]) -> None:
        if isinstance(command, ReleaseAll):
            self._zone = ""
            self._muted = None
            if self._menu and not self._sticky:
                self._cancel()
            if self._view.kind == "zone":
                self._view = StageView()
            if self.keyboard is not None:
                self.keyboard.release()
            if self.presenting:
                self.ink.end()
                self._view = self._rest_view()
            if self._scene is not None:
                self._fist = None
                self._scene.let_go()
            out.append(command)
            return
        if self._muted is not None:  # o resto de um gesto que já serviu para escolher
            if isinstance(command, self._muted):
                self._muted = None
                return
            if not isinstance(command, MoveTo):
                return
        if self._ask is not None:
            self._take_asked(command, out)
        elif self._menu == "draw":
            self._draw(command, out)
        elif self.keyboard is not None:
            self._type(command, out)
        elif self._scene is not None:
            self._take_scene(command, out)
        elif self._menu and not self._sticky:
            self._take_held(command, out)
        elif self._menu:
            self._take_sticky(command, out)
        elif self.presenting:
            self._take_present(command, out)
        else:
            self._take_free(command, out)

    def _take_free(self, command: Command, out: list[Command]) -> None:
        match command:
            case RingStart(x, y):
                if self.config.ring:
                    self._open("main", (x, y))
                else:
                    out += (ButtonDown(x, y, "right"), ButtonUp(x, y, "right"))
            case RingMove() | RingEnd():
                pass
            case Flick():
                self._jump(command, out)
            case GrabStart(x, y):
                self._zone, self._zone_t = "", self._t
                self._taken = x, y
                out.append(command)
            case GrabMove(x, y):
                self._aim_zone(x, y)
                out.append(command)
            case GrabEnd(throw=throw):
                zone = "" if throw else command.zone or self._zone
                self._zone = ""
                if self._view.kind == "zone":
                    self._view = StageView()
                if zone:
                    self.on_sound("snap")
                out.append(replace(command, zone=zone))
                self._changed = self._t
            case CloseGrabbed():
                self._zone, self._view = "", StageView()
                self._changed = self._t
                out.append(command)
            case Zoom(amount=0.0):
                pass  # as duas mãos só giraram: isso serve ao visualizador
            case ButtonUp() | Scroll() | ScrollEnd() | Shortcut() | Zoom():
                self._changed = self._t  # a tela pode ter mudado
                out.append(command)
            case _:
                out.append(command)

    # --- petelecos ---

    def _everywhere(self) -> tuple[Target, ...]:
        if self._targets is None:
            return ()
        found: TargetSet = self._targets.everywhere()
        if self._t - found.t > SWEEP_FRESH or found.t < self._changed + SETTLE:
            return ()
        return found.targets

    def _jump(self, flick: Flick, out: list[Command]) -> None:
        if self.carrying and math.hypot(flick.dx, flick.dy) >= THROW:
            across = abs(flick.dx) > abs(flick.dy)
            side = ("right" if flick.dx > 0 else "left") if across else None
            self._go((flick.x, flick.y), out)  # quem anda é o objeto, não o cursor
            self.on_object(side or ("down" if flick.dy > 0 else "up"))
            return
        items = self._everywhere() or (self._steps[0] if self.can_step else ())
        here, end = (flick.x, flick.y), (flick.end_x, flick.end_y)
        if math.hypot(flick.dx, flick.dy) < SHORT_FLICK:
            found = hop.neighbour(items, *here, flick.dx, flick.dy, self.aspect)
        else:
            found = hop.thrown(items, here, end, self.aspect, self.usual(self.aspect))
        if found >= 0:  # sem nada por perto, o cursor já está onde a mão o deixou
            self.on_sound("hop")
            self._go(hop.centre(items[found]), out)

    def _go(self, place: tuple[float, float], out: list[Command]) -> None:
        self.moved_to = self._cursor = place
        out.append(MoveTo(*place, exact=True))

    # --- desenho ---

    def _draw(self, command: Command, out: list[Command]) -> None:
        """A pinça risca; nada chega ao programa que está embaixo."""
        ink = self.ink
        match command:
            case MoveTo(x, y):
                ink.move(x, y)
                out.append(replace(command, exact=True))
            case ButtonDown(x, y, "left"):
                ink.start(x, y)
            case ButtonUp(button="left"):
                ink.end()
            case ButtonDown():
                ink.undo()
            case GrabStart():
                self._muted = GrabEnd
                if ink.empty:
                    self._cancel()
                    return
                ink.clear()
                self.on_sound("cancel")
            case RingStart():
                self._muted = RingEnd
                self._cancel()
                return
        if (reading := str(ink.revision)) != self._view.reading:
            self._view = replace(self._view, reading=reading)

    # --- teclado ---

    def _type(self, command: Command, out: list[Command]) -> None:
        keys = self.keyboard
        match command:
            case MoveTo(x, y):
                found = keys.aim(x, y, self._view.selected, self.aspect)
                if found != self._view.selected:
                    self._view = replace(self._view, selected=found)
                out.append(replace(command, exact=True))
            case ButtonDown(x, y, "left"):
                # O motor volta o clique para onde a mão mirava antes de pinçar
                found = keys.aim(x, y, self._view.selected, self.aspect)
                self._view = replace(self._view, selected=found)
                self._send_keys(keys.press(found, self._t))
                self.on_sound("key" if found >= 0 else "cancel")
            case ButtonDown():  # polegar no médio apaga, sem ir até a tecla
                self._send_keys(keys.erase())
                self.on_sound("key")
            case ButtonUp():
                keys.release()
            case GrabStart():
                self._muted = GrabEnd
                self._cancel()
            case RingStart():
                self._muted = RingEnd
                self._cancel()

    def _send_keys(self, sent: Sequence[str]) -> None:
        for option_id in sent:
            self._shell.run(option_id)
        self._chosen_t = self._changed = self._t
        self._view = replace(
            self._view,
            options=self.keyboard.options,
            boxes=self.keyboard.boxes,
            reading="" if self.keyboard.secret else self.keyboard.word,
        )

    # --- central, janelas no espaço e visualizador ---

    def _take_scene(self, command: Command, out: list[Command]) -> None:
        scene = self._scene
        match command:
            case MoveTo():
                out.append(replace(command, exact=True))
            case GrabStart():
                self._fist = self._t  # ou é o primeiro de dois punhos; o tempo dirá
                return
            case GrabEnd():
                if self._fist is not None:
                    self._cancel()
                return
            case RingStart():
                self._muted = RingEnd
                self._cancel()
                return
            case ButtonDown(button="right"):
                self._muted = ButtonUp
                self._cancel()
                return
        if not isinstance(command, MoveTo):
            self._chosen_t = self._t
        scene.take(command, self._t)
        self._after_scene(isinstance(command, ButtonDown))

    def _pass_scene_time(self, t: float) -> None:
        self._scene.step(t)
        if self._fist is not None and t - self._fist >= FIST_CLOSES:
            self._cancel()
            self._muted = GrabEnd
        elif t - self._chosen_t > self._scene.idle:
            self._cancel()
        else:
            self._after_scene(False)

    def _after_scene(self, pressed: bool) -> None:
        scene = self._scene
        asked, scene.asked = scene.asked, []
        menu = getattr(scene, "menu", "")
        if scene.over or menu:
            self._close()
            if pressed:
                self._muted = ButtonUp
        elif (view := scene.view) != self._view:
            self._view = view
        if menu:
            self._open(menu, self._pointer, sticky=True)
            if self._view.kind == "ring":
                self.moved_to = self._view.center
        for option_id in asked:
            self._run(option_id)

    # --- apresentação ---

    def _follow_slides(self) -> None:
        slides = self._context.scene is Scene.SLIDES
        if not slides:
            self._declined = False
            if self.presenting and self._auto:
                self._present(False)
        elif self.config.present and not self.presenting and not self._declined:
            if self._ask is None and not self._menu:
                self._present(True)
                self._auto = True

    def _present(self, on: bool) -> None:
        self._close()
        self.presenting, self._auto = on, False
        self._zoom = None
        self.ink.aspect = self.aspect
        self.ink.clear()
        if not on:
            self._clock = None
            self._declined = self._context.scene is Scene.SLIDES
        self._view = self._rest_view()
        self.on_sound("open" if on else "cancel")

    def _rest_view(self) -> StageView:
        """O que fica na tela sem menu aberto: nada, ou o que a apresentação mostra."""
        if not self.presenting:
            return StageView()
        clock = ""
        if self._clock is not None:
            clock = "{}:{:02}".format(*divmod(int(self._t - self._clock), 60))
        return StageView(
            "present",
            clock,
            self._zoom or (0.5, 0.5),
            progress=0.0 if self._zoom is None else ZOOM,
            reading=str(self.ink.revision),
        )

    def _take_present(self, command: Command, out: list[Command]) -> None:
        """Pinça risca, toque de pinça amplia, peteleco troca de slide. Nada clica no slide."""
        ink = self.ink
        match command:
            case MoveTo(x, y):
                ink.move(x, y)
                out.append(replace(command, exact=True))
            case ButtonDown(x, y, "left"):
                ink.start(x, y)
            case ButtonUp(x, y, "left"):
                small = ink.size < TAP_SIZE
                ink.end()
                if small:
                    ink.undo()
                    self._zoom = None if self._zoom else (x, y)
                    self.on_sound("hop")
            case ButtonDown():
                ink.undo()
            case Flick(dx=dx, dy=dy):
                if abs(dx) > abs(dy):
                    self._turn_slide(Action.NEXT_SLIDE if dx < 0 else Action.PREV_SLIDE, out)
            case Shortcut(action):
                if action in (Action.NEXT_SLIDE, Action.PREV_SLIDE):
                    self._turn_slide(action, out)
                else:
                    out.append(command)
            case GrabStart():
                self._muted = GrabEnd
                if self._zoom is not None or not ink.empty:
                    self._zoom = None
                    ink.clear()
                    self.on_sound("cancel")
            case RingStart(x, y):
                self._open("present", (x, y))
        if not self._menu:
            self._view = self._rest_view()

    def _turn_slide(self, action: Action, out: list[Command]) -> None:
        self._zoom = None
        self.ink.clear()  # o que foi riscado era daquele slide
        self.on_sound("hop")
        out.append(Shortcut(action))

    # --- encaixes ---

    def _aim_zone(self, x: float, y: float) -> None:
        if not self.config.zones:
            return
        zone = zone_at(x, y)
        if self._taken is not None:
            # Quem pega a janela já no alto da tela não está pedindo tela cheia
            far = math.hypot((x - self._taken[0]) * self.aspect, y - self._taken[1])
            if far < CARRIED or zone == zone_at(*self._taken):
                return
            self._taken = None
        side = f"screen-{zone}"
        if zone and zone == self._zone_base:
            if zone in self.neighbours and self._t - self._zone_t >= NEXT_SCREEN:
                zone = side
        else:
            self._zone_base, self._zone_t = zone, self._t
        if zone == self._zone:
            return
        self._zone = zone
        if not zone:
            self._view = StageView()
            return
        base = "left" if zone == "screen-left" else "right" if zone in SCREENS else zone
        box = Target(*ZONES[base], kind=zone)
        self._view = StageView("zone", LABELS[zone], boxes=(box,))

    # --- menus ---

    def _clear(self) -> None:
        self._menu = ""
        self._sticky = False
        self._origin = (0.0, 0.0)  # mão, em metros, quando este menu abriu
        self._hand = (0.0, 0.0)
        self._cell = 0
        self._chosen_t = self._acted_t = self._t
        self._repeated = False
        self._zone = self._zone_base = ""
        self._zone_t = 0.0
        self._taken: tuple[float, float] | None = None  # onde pegou, até a janela sair dali
        self._muted: type[Command] | None = None
        self._cursor: tuple[float, float] = self._view.center
        self.keyboard = self._scene = self._fist = None
        self._view = self._rest_view()

    def _close(self, listening: str = "stop") -> None:
        self._stop_listening(listening)
        if isinstance(self._scene, Album) and (plan := self._scene.leaving()):
            self.on_object("sort:" + json.dumps(plan))
        muted = self._muted
        if self._menu == "draw":
            self.ink.clear()
        if self._view.kind:
            self._changed = self._t  # o que foi visto com o menu por cima não vale
        self._clear()
        self._muted = muted

    def _cancel(self) -> None:
        self._close("discard")
        self.on_sound("cancel")

    def _open(self, menu: str, center: tuple[float, float], sticky: bool = False) -> None:
        options: tuple[Option, ...] = ()
        boxes: tuple[Target, ...] = ()
        kind, title, selected = "ring", "", -1
        self._cursor = center
        if menu == "main":
            self._shell.ask_levels()  # prontos caso a mão gire
            options = menus.main_menu(self._shell.apps(), self.can_listen)
        elif menu == "actions":
            options, title = menus.action_menu(self._context), "Ações"
        elif menu == "quick":
            options, title = menus.QUICK_MENU, "Central"
        elif menu == "layouts":
            options, title = menus.layout_menu(self._shell.layouts()), "Arranjos"
        elif menu == "windows":
            kind, title = "grid", "Janelas"
            options = tuple(self._shell.windows())[:MAX_CARDS]
            boxes = cards(len(options))
            selected = min(1, len(options) - 1)  # a anterior: soltar já troca para ela
        elif menu == "objects":
            options, title = menus.OBJECT_MENU, "Objetos"
        elif menu == "tray":
            kind, title = "grid", "Bandeja"
            options = tuple(self.tray())
            boxes = cards(len(options))
            selected = 0 if options else -1
        elif menu == "present":
            options, title = menus.PRESENT_MENU, "Apresentação"
        elif menu == "keys":
            kind, sticky = "keys", True
            # Do lado oposto ao que se escreve: o campo não pode ficar embaixo das teclas
            keys = AirKeyboard(top=center[1] > 0.55, secret=self._context.secret)
            self.keyboard, options, boxes = keys, keys.options, keys.boxes
        elif menu == "draw":
            kind, sticky = "draw", True
            self.ink.aspect = self.aspect
        elif menu == "labels":
            kind, title = "labels", "Botões"
            boxes = self._everywhere()[:MAX_LABELS]
            selected = hop.nearest(boxes, *center, self.aspect)
        elif menu == "listen":
            kind, title = "listen", "Ouvindo…"
        elif menu == "help":
            kind = "help"
            title, options = self.cheat(self._context, self.presenting)
        elif menu in SCENES:
            self._open_scene(menu)
            return
        if kind == "ring":
            center = self._fit(center)
            if own := self.rings(menu):
                options = tuple(own.get(slot, option) for slot, option in enumerate(options))
        self._menu, self._sticky = menu, sticky
        self._origin, self._cell = self._hand, selected
        self._chosen_t = self._acted_t = self._t
        self._repeated = False
        self._view = StageView(kind, title, center, options, selected, sticky=sticky, boxes=boxes)
        self.on_sound("open")
        if menu == "listen":
            self.on_listen("start")
        elif kind in ("grid", "labels") and not boxes:
            empty = {"windows": "Nenhuma janela", "tray": "Bandeja vazia"}
            self._view = replace(self._view, title=empty.get(menu, "Procurando botões…"))

    def _open_scene(self, name: str) -> None:
        shell = self._shell
        if name == "space":
            windows = tuple(shell.windows())[:MAX_CARDS]
            self._scene = Space(
                windows, cards(len(windows)), self.aspect, self.neighbours, self.on_sound
            )
        elif name == "album":
            self._scene = Album(self.album, self.aspect, self.on_sound)
        elif name == "model":
            self._scene = Viewer(lambda: self.model(), self.aspect, self.on_sound)
        else:
            shell.ask_levels()
            self._scene = Hub(
                shell.windows, lambda: self.tray(), shell.level, shell.set_level, self.on_sound
            )
        self._menu, self._sticky, self._fist = name, True, None
        self._chosen_t = self._t
        self._view = self._scene.view
        self.on_sound("open")

    def _fit(self, center: tuple[float, float]) -> tuple[float, float]:
        """O anel inteiro cabe na tela, mesmo aberto na barra de tarefas."""
        x, y = center
        room = min(RING_ROOM * self.size, 0.5)
        side = min(room / self.aspect, 0.5)
        return min(max(x, side), 1 - side), min(max(y, room), 1 - room)

    def _stop_listening(self, what: str) -> None:
        if self._menu == "listen":
            self.on_listen(what)

    # segurando: a mão escolhe pela direção em que foi

    def _take_held(self, command: Command, out: list[Command]) -> None:
        match command:
            case RingMove(dx, dy, turn) if self._view.kind == "dial":
                self._turn(dx, turn, out)
            case RingMove(dx, dy, turn) if self._turns(dx, dy, turn):
                self._menu = "dial"
                self._dial.open(turn, dx)
                self._show_dial()
                self.on_sound("open")
            case RingEnd() if self._view.kind == "dial":
                self._close()
            case RingMove(dx, dy):
                self._steer(dx, dy)
            case RingEnd(dx, dy):
                self._steer(dx, dy)
                self._release()

    def _turns(self, dx: float, dy: float, turn: float) -> bool:
        near = math.hypot(dx, dy) < dial.OPENS_WITHIN
        return self.config.dial and self._menu == "main" and near and abs(turn) >= dial.OPENS

    def _turn(self, x: float, angle: float, out: list[Command]) -> None:
        if self._dial.move(x):
            self.on_sound("tick")
        commands, notch = self._dial.turn(angle, self._t)
        out += commands
        if notch:
            self.on_sound("tick")
        self._show_dial()

    def _show_dial(self) -> None:
        knob = self._dial
        view = StageView(
            "dial",
            dial.KNOBS[knob.knob].label,
            self._view.center,
            dial.KNOBS,
            knob.knob,
            progress=round(knob.place, 3),
            reading=knob.reading,
        )
        if view != self._view:
            self._view = view

    def _steer(self, dx: float, dy: float) -> None:
        self._hand = (dx, dy)
        x, y = dx - self._origin[0], dy - self._origin[1]
        view = self._view
        if view.kind == "help":
            if math.hypot(x, y) >= DEAD:  # voltou a escolher: o anel continua de onde estava
                origin = self._origin
                self._open("main", view.center)
                self._origin = origin
                self._steer(dx, dy)
        elif view.kind == "ring":
            selected = self._sector(x, y, view)
            hand = (x / HAND_RADIUS, y / HAND_RADIUS)
            self._select(selected, hand)
        elif view.kind == "grid" and view.boxes:
            columns = min(COLUMNS, len(view.boxes))
            row, column = divmod(self._cell, columns)
            column = min(max(column + round(x / STEP), 0), columns - 1)
            row = min(max(row + round(y / STEP), 0), (len(view.boxes) - 1) // columns)
            self._select(min(row * columns + column, len(view.boxes) - 1), (0.0, 0.0))
        elif view.kind == "labels" and view.boxes:
            if math.hypot(x, y) >= STEP:
                here = hop.centre(view.boxes[view.selected])
                found = hop.neighbour(view.boxes, *here, x, y, self.aspect)
                self._origin = (dx, dy)
                if found >= 0:
                    self._select(found, (0.0, 0.0))

    def _sector(self, x: float, y: float, view: StageView) -> int:
        if math.hypot(x, y) < DEAD:
            return -1
        count = len(view.options)
        angle, width = math.atan2(x, -y) % math.tau, math.tau / count
        if view.selected >= 0:
            off = (angle - view.selected * width + math.pi) % math.tau - math.pi
            if abs(off) < width / 2 + SWITCH:
                return view.selected
        found = round(angle / width) % count
        return found if view.options[found].id else -1

    def _select(self, selected: int, hand: tuple[float, float]) -> None:
        if selected != self._view.selected:
            self._chosen_t = self._acted_t = self._t
            self._repeated = False
            if selected >= 0:
                self.on_sound("tick")
        if selected != self._view.selected or hand != self._view.hand:
            self._view = replace(self._view, selected=selected, hand=hand)

    def _release(self) -> None:
        """Soltou os dedos: age, ou deixa o menu aberto para quem ainda está lendo."""
        view = self._view
        if self._menu == "listen":
            self._close()
        elif view.kind == "labels" and not view.boxes:
            self._sticky = True
            self._view = replace(view, sticky=True)
        elif view.kind != "ring":
            if view.selected >= 0 and view.boxes:
                self._choose(view.selected)
            else:
                self._cancel()
        elif view.selected < 0:
            self._chosen_t = self._t
            self._sticky = True
            self._view = replace(view, sticky=True, hand=(0.0, 0.0))
            self.moved_to = view.center
        else:
            self._choose(view.selected)

    def _choose(self, index: int) -> None:
        view = self._view
        if view.kind == "labels":
            place = hop.centre(view.boxes[index])
            self._close()
            self._clicks.append((place, "left", 1))
            return
        option = view.options[index]
        held = not self._sticky
        if option.menu == "windows" and held:
            # Direto para cima e solta: volta para a janela de antes, sem olhar o menu
            windows = self._shell.windows()
            self._close()
            if len(windows) > 1:
                self._run(windows[1].id)
            return
        if option.menu:
            self._open(option.menu, view.center, sticky=True)
            if self._view.kind == "ring":
                self.moved_to = self._view.center
            return
        repeated = self._repeated
        if option.repeat and self._sticky:
            self._chosen_t = self._t  # volume: o menu fica para o próximo clique
        else:
            self._close()
        if option.id and not repeated:
            self._run(option.id)

    def _run(self, option_id: str) -> None:
        self.on_sound("choose")
        self._changed = self._t
        kind, _, value = option_id.partition(":")
        if option_id == "do:present-exit":
            self._present(False)
        elif option_id == "do:present-clock":
            self._clock = self._t if self._clock is None else None
            self._view = self._rest_view()
        elif option_id == "do:present-clear":
            self.ink.clear()
            self._view = self._rest_view()
        elif option_id == "do:present":
            self._present(True)
        elif option_id == "do:panel":
            self.on_object(value)
        elif kind in ("obj", "tray"):
            self.on_object(value)
        else:
            self._shell.run(option_id)

    # solto: o cursor anda pelo menu e clica

    def _take_sticky(self, command: Command, out: list[Command]) -> None:
        match command:
            case MoveTo(x, y):
                self._cursor = (x, y)
                self._select(self._under(x, y), (0.0, 0.0))
                out.append(command)
            case Flick(dx=dx, dy=dy) if self._view.kind == "ring":
                self._view = replace(self._view, selected=-1)
                found = self._sector(dx, dy, self._view)
                if found >= 0:
                    self._choose(found)
            case ButtonDown(button="left") if self._menu == "listen":
                self._muted = ButtonUp
                self._close()  # um toque diz "terminei"
            case ButtonDown(x, y, "left"):
                self._muted = ButtonUp
                found = self._under(x, y)
                if found >= 0:
                    self._choose(found)
                else:
                    self._cancel()
            case ButtonDown():
                self._muted = ButtonUp
                self._cancel()
            case GrabStart():
                self._muted = GrabEnd
                self._cancel()
            case RingStart():
                self._muted = RingEnd
                self._cancel()
            case ScrollStart():
                self._muted = ScrollEnd
            case Shortcut() | ResizeStart():
                self._close()
                out.append(command)

    def _under(self, x: float, y: float) -> int:
        view = self._view
        if view.kind == "labels":
            return hop.nearest(view.boxes, x, y, self.aspect)
        if view.kind == "grid":
            for index, box in enumerate(view.boxes):
                if box.x0 <= x <= box.x1 and box.y0 <= y <= box.y1:
                    return index
            return -1
        if view.kind == "ring":
            dx, dy = (x - view.center[0]) * self.aspect, y - view.center[1]
            away = math.hypot(dx, dy)
            if PICK_FROM * self.size <= away <= RING_ROOM * self.size * 1.25:
                return self._sector(dx, dy, view) if away >= DEAD else -1
        return -1

    # --- perguntas ---

    def _take_asked(self, command: Command, out: list[Command]) -> None:
        match command:
            case MoveTo():
                out.append(command)
            case ButtonDown(button="left"):
                self._ask_down = self._t
            case ButtonUp(button="left"):
                self._ask_down = None  # um toque comum não aprova nada
            case GrabStart():
                self._muted = GrabEnd
                self._answer(False)

    def _answer(self, yes: bool) -> None:
        if self._ask is None:
            return
        _, reply, _ = self._ask
        if self._ask_down is not None:
            self._muted = ButtonUp
        self._ask, self._ask_down, self._view = None, None, StageView()
        self.on_sound("choose" if yes else "cancel")
        reply(yes)

    # --- tempo ---

    def _pass_time(self, state: EngineState, t: float) -> None:
        if self._ask is not None:
            if t - self._ask[2] > ASK_SECONDS:
                self._answer(False)
            elif self._ask_down is not None and t - self._ask_down >= ASK_HOLD:
                self._answer(True)
            else:
                done = 0.0 if self._ask_down is None else (t - self._ask_down) / ASK_HOLD
                self._view = replace(self._view, progress=round(done, 2))
        elif self._scene is not None:
            self._pass_scene_time(t)
        elif self._menu:
            self._pass_menu_time(t)
        elif self.presenting and self._clock is not None:
            self._view = self._rest_view()
        covered = self._view.kind and not (self._menu == "labels" and not self._view.boxes)
        if state.mode is not Mode.IDLE and self._targets is not None and not covered:
            stale = self._targets.everywhere().t < self._changed + SETTLE
            wait = SETTLE if stale else SWEEP_EVERY
            if t - self._swept >= max(wait, 0.3) and t - self._changed >= SETTLE:
                self._swept = t
                self._targets.look_everywhere()

    def _pass_menu_time(self, t: float) -> None:
        view = self._view
        if self._menu == "labels" and not view.boxes and (found := self._everywhere()):
            boxes = found[:MAX_LABELS]
            near = hop.nearest(boxes, *self._cursor, self.aspect)
            self._view = view = replace(view, title="Botões", boxes=boxes, selected=near)
        if self.keyboard is not None:
            if self.keyboard.secret != self._context.secret:  # Enter pode levar a outro campo
                self.keyboard.keep_secret(self._context.secret)
                self._send_keys(())
            if sent := self.keyboard.hold(t):
                self._send_keys(sent)
            if t - self._chosen_t > KEYS_CLOSE:
                self._cancel()
            return
        if self._sticky:
            wait = HELP_CLOSE if self._menu == "help" else IDLE_CLOSE
            if self._menu not in ("listen", "draw") and t - self._chosen_t > wait:
                self._cancel()
            return
        if self._menu == "main" and view.kind == "ring" and view.selected < 0 and self.config.help:
            if t - self._chosen_t >= HELP_AFTER:
                origin = self._origin
                self._open("help", view.center)
                self._origin = origin
            return
        if view.kind != "ring" or view.selected < 0:
            return
        option = view.options[view.selected]
        x, y = self._hand[0] - self._origin[0], self._hand[1] - self._origin[1]
        if option.menu and (t - self._chosen_t >= DWELL or math.hypot(x, y) >= FAR):
            self._open(option.menu, view.center)
        elif option.repeat and t - self._chosen_t >= DWELL:
            if t - self._acted_t >= option.repeat:
                self._acted_t, self._repeated = t, True
                self._shell.run(option.id)


def cards(count: int) -> tuple[Target, ...]:
    """Cartões das janelas, em linhas de quatro no meio da tela."""
    if count <= 0:
        return ()
    width, height = CARD
    columns = min(COLUMNS, count)
    rows = (count + columns - 1) // columns
    left = 0.5 - (columns * width + (columns - 1) * CARD_GAP) / 2
    top = 0.5 - (rows * height + (rows - 1) * CARD_GAP) / 2
    found = []
    for index in range(count):
        row, column = divmod(index, columns)
        x, y = left + column * (width + CARD_GAP), top + row * (height + CARD_GAP)
        found.append(Target(x, y, x + width, y + height, "card"))
    return tuple(found)


def fingers(count: int, flip: bool) -> tuple[Target, ...]:
    """Uma fileira na ordem em que os dedos aparecem; o primeiro é o polegar."""
    width, step = 0.14, 0.155
    left = 0.5 - (step * (count - 1) + width) / 2
    row = [
        Target(left + i * step, 0.42, left + i * step + width, 0.58, "card") for i in range(count)
    ]
    return tuple(row[::-1] if flip else row)
