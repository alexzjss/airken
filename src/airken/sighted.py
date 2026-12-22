"""Prática do olhar: mirar, confirmar de cada jeito, levar, rolar e usar os braços.

Como em ``tutorial``, os comandos são os de verdade e nada chega ao Windows. Só o que está
ligado é ensinado, e em cada lição só vale o jeito que ela ensina.
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace

from airken.config import Config, EyesConfig
from airken.stage import hop
from airken.tutorial import CHEER, STUCK
from airken.types import (
    Action,
    ButtonDown,
    Command,
    EngineState,
    GrabEnd,
    Mode,
    Scroll,
    Shortcut,
    StageView,
    Target,
)

LIT = 0.4  # s com o botão certo aceso
SCROLLED = 4.0  # cliques de roda
FAR = (
    Target(0.10, 0.36, 0.26, 0.50, "button"),
    Target(0.74, 0.36, 0.90, 0.50, "button"),
    Target(0.42, 0.70, 0.58, 0.84, "button"),
)
CLOSE = tuple(Target(x, 0.52, x + 0.06, 0.57, "button") for x in (0.40, 0.47, 0.54))
LETTERS = "ABC"


@dataclass(frozen=True, slots=True)
class Step:
    id: str
    text: str
    how: str
    again: str  # se a pessoa empacar
    gesture: str = ""  # o desenho, em ``catalog``
    items: tuple[Target, ...] = ()
    goals: tuple[int, ...] = ()  # qual de ``items``, em ordem
    needs: str = ""  # campo de ``config.eyes``
    arms: bool = False

    @property
    def steps(self) -> int:
        return max(len(self.goals), 1)


STEPS = (
    Step("look", "Olhe para o botão marcado", "Só olhe. Ele acende quando a mira chega nele.",
         "Vire um pouco a cabeça na direção dele: isso também empurra a mira",
         items=FAR, goals=(0, 1, 2)),
    Step("click", "Olhe para o botão e junte os dedos",
         "Polegar e indicador, onde a câmera veja a mão. Fechar e abrir a mão também vale.",
         "Comece com a mão aberta, sem cobrir o rosto", "click", FAR, (1, 0)),
    Step("dwell", "Agora sem as mãos: continue olhando",
         "O anel se fecha e clica sozinho. Só em botões.",
         "Olhe para o meio do botão e espere", items=FAR, goals=(2, 0), needs="dwell"),
    Step("blink", "Olhe para o botão e feche os olhos por meio segundo",
         "Os dois olhos. As piscadas de sempre não contam.",
         "Feche, conte “um” e abra", items=FAR, goals=(1,), needs="blink"),
    Step("closer", "Botões pequenos e juntos: confirme duas vezes",
         "Olhe e junte os dedos. Eles se separam; olhe para o certo e junte de novo.",
         "Nos cartões, também dá para mostrar o número com os dedos", "click", CLOSE, (2, 0),
         needs="second"),
    Step("carry", "Feche a mão, olhe para o lado direito da tela e abra",
         "A janela vai para onde você olha.",
         "Feche a mão olhando para a janela; só depois mude o olhar", "grab"),
    Step("scroll", "Palma aberta e parada: incline a mão",
         "A página rola enquanto ela estiver inclinada.",
         "Espere um instante com a palma de frente antes de inclinar", "knob"),
    Step("sweep", "Olhando para a tela, varra com o braço",
         "Um movimento largo para o lado troca de janela.",
         "Mova o braço todo, do ombro, com o cotovelo à vista", "sweep", arms=True),
    Step("up", "Mão fechada: suba o braço e abra", "A janela que você olha vai à tela cheia.",
         "Feche bem a mão, suba depressa e abra no alto", "throw", arms=True),
    Step("down", "Mão aberta no alto: desça e feche", "Essa janela é minimizada.",
         "Desça depressa e feche a mão embaixo", "throw", arms=True),
)  # fmt: skip
THROWS = {"up": "maximize", "down": "minimize"}


@dataclass(frozen=True, slots=True)
class SightView:
    """O que a tela da prática desenha."""

    index: int = 0
    total: int = 0
    step: Step | None = None
    text: str = ""
    how: str = ""
    note: str = ""
    done: int = 0
    goal: int = -1
    lit: int = -1  # o botão aceso
    dwell: float = 0.0
    gaze: tuple[float, float] | None = None  # frações da tela
    closer: StageView | None = None
    names: tuple[str, ...] = ()  # as letras do que ``closer`` mostra
    holding: bool = False
    rolled: float = 0.0
    cheer: bool = False
    finished: bool = False


def wanted(config: Config) -> tuple[Step, ...]:
    eyes = config.eyes
    on = {"": True, "dwell": eyes.dwell, "blink": eyes.blink, "second": eyes.closer or eyes.cards}
    return tuple(s for s in STEPS if on[s.needs] and (config.big.arms or not s.arms))


class SightTutorial:
    """``feed``, ``pose`` e ``see`` vêm da thread do pipeline; o resto, da interface."""

    sight = True

    def __init__(self, config: Config, aspect: float = 16 / 9) -> None:
        self.aspect, self._eyes = aspect, config.eyes
        self.lessons = wanted(config)
        self._lock = threading.RLock()
        self._index = 0
        self._clear()

    def _clear(self) -> None:
        self._done, self._note, self._rolled = 0, "", 0.0
        self._since = self._cheer = self._lit_t = None
        self._stuck = False
        self._lit, self._dwell, self._gaze, self._closer = -1, 0.0, None, None
        self._holding = False

    @property
    def _step(self) -> Step | None:
        return self.lessons[self._index] if self._index < len(self.lessons) else None

    @property
    def _goal(self) -> int:
        step = self._step
        if step is None or self._done >= len(step.goals) or self._cheer is not None:
            return -1
        return step.goals[self._done]

    # --- o que o pipeline pergunta ---

    @property
    def items(self) -> Sequence[Target]:
        with self._lock:
            return self._step.items if self._step and self._cheer is None else ()

    @property
    def seeing(self) -> EyesConfig:
        """Só o jeito da lição confirma; senão a permanência clicaria antes da pinça."""
        with self._lock:
            name = self._step.id if self._step else ""
        second = name == "closer"
        return replace(
            self._eyes, dwell=name == "dwell", blink=name == "blink",
            closer=second and self._eyes.closer, cards=second and self._eyes.cards,
        )  # fmt: skip

    def hit(self, place: tuple[float, float]) -> bool:
        with self._lock:
            return self._goal >= 0 and _named(self.items, place, self.aspect) == self._goal

    def see(self, aim, t: float) -> None:
        with self._lock:
            step = self._step
            if step is None:
                return
            self._lit = step.items.index(aim.item) if aim.item in step.items else -1
            self._dwell, self._closer = aim.dwell, aim.view
            self._gaze = (aim.gaze[0] / self.aspect, aim.gaze[1]) if aim.gaze else None
            if step.id != "look" or self._goal < 0:
                return
            if self._lit != self._goal or aim.gaze is None:
                self._lit_t = None
            elif self._lit_t is None:
                self._lit_t = t
            elif t - self._lit_t >= LIT:
                self._done, self._lit_t = self._done + 1, None

    def pose(self, name: str) -> None:
        with self._lock:
            step = self._step
            if step is None or self._cheer is not None or step.id not in THROWS:
                return
            if name.endswith(THROWS[step.id]):
                self._done += 1
            else:
                self._note = "Esse foi o contrário"

    def feed(self, commands: Sequence[Command], state: EngineState, t: float) -> None:
        with self._lock:
            step = self._step
            if step is None:
                return
            self._holding = state.mode is Mode.GRABBING
            if self._cheer is not None:
                if t - self._cheer >= CHEER:
                    self._index += 1
                    self._clear()
                return
            if self._since is None:
                self._since = t, self._done
            for command in commands:
                self._heard(step, command)
            if self._done != self._since[1]:
                self._since, self._note = (t, self._done), ""
            self._stuck = t - self._since[0] > STUCK
            if self._done >= step.steps:
                self._cheer = t

    def _heard(self, step: Step, command: Command) -> None:
        match step.id, command:
            case (("click" | "dwell" | "blink" | "closer"), ButtonDown(x, y)):
                if self.hit((x, y)):
                    self._done += 1
                elif step.id == "closer":
                    self._note = "Foi no vizinho. Olhe para o certo antes de confirmar"
                else:
                    self._note = "Clicou, mas fora do botão marcado. Espere ele acender"
            case "carry", GrabEnd(zone=zone) if zone:
                if zone == "full":
                    self._note = "Quase: olhe mais para o canto antes de abrir a mão"
                else:
                    self._done += 1
            case "carry", ButtonDown():
                self._note = "Isso clicou: com a mão fechada, olhe para o lado antes de abrir"
            case "scroll", Scroll(_, dy):
                self._rolled += dy
                self._done = int(abs(self._rolled) >= SCROLLED)
            case "sweep", Shortcut(Action.NEXT_WINDOW | Action.PREV_WINDOW):
                self._done += 1

    # --- interface ---

    @property
    def view(self) -> SightView:
        with self._lock:
            step, total = self._step, len(self.lessons)
            if step is None:
                return SightView(total, total, finished=True)
            closer = self._closer
            names = tuple(
                LETTERS[_named(step.items, place, self.aspect)] for place in _sources(closer)
            ) if closer and step.items else ()  # fmt: skip
            return SightView(
                self._index, total, step, step.text, step.again if self._stuck else step.how,
                self._note, self._done, self._goal, self._lit, self._dwell, self._gaze, closer,
                names, self._holding, self._rolled, self._cheer is not None,
            )  # fmt: skip

    def skip(self) -> None:
        with self._lock:
            if self._step is not None:
                self._index += 1
                self._clear()

    def back(self) -> None:
        with self._lock:
            self._index = max(self._index - 1, 0)
            self._clear()


def _named(items: Sequence[Target], place: tuple[float, float], aspect: float) -> int:
    return hop.nearest(items, *place, aspect)


def _sources(view: StageView | None) -> tuple[tuple[float, float], ...]:
    """Onde fica, na tela, o meio de cada caixa da segunda olhada."""
    if view is None:
        return ()
    if view.reading == "cards":
        return tuple(((x0 + x1) / 2, (y0 + y1) / 2) for x0, y0, x1, y1 in view.poses)
    x0, y0, x1, y1 = view.poses[0]
    middles = map(hop.centre, view.boxes)
    return tuple((x0 + x * (x1 - x0), y0 + y * (y1 - y0)) for x, y in middles)
