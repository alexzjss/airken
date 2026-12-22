"""Prática do rosto: apontar, apertar com a boca e com a mão, arrastar, rolar e usar os braços.

Como em ``tutorial``, os comandos são os de verdade e nada chega ao Windows. A primeira lição já
é a única preparação que existe, e a da boca aprende quanto cada pessoa a abre.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass

from airken.config import Config
from airken.tutorial import CHEER, STUCK
from airken.types import (
    Action,
    ButtonDown,
    ButtonUp,
    Command,
    EngineState,
    Face,
    GrabEnd,
    GrabStart,
    Scroll,
    Shortcut,
    Target,
)

INSIDE = 0.35  # s com o cursor dentro do botão
SCROLLED = 4.0  # cliques de roda
CARRIED = 0.15  # telas
FAR_FACE = 0.08  # altura do rosto na imagem: menor que isto, ele treme demais
EASY, NEED = 0.22, (0.18, 0.50)  # boca: limiar durante a lição e entre quais ele fica depois
SLACK = 0.03  # telas: o ímã dos botões faz o mesmo no uso real
BIG = (
    Target(0.10, 0.36, 0.26, 0.50, "button"),
    Target(0.74, 0.36, 0.90, 0.50, "button"),
    Target(0.42, 0.70, 0.58, 0.84, "button"),
)
SMALL = tuple(Target(x, 0.52, x + 0.04, 0.57, "button") for x in (0.42, 0.48, 0.54))


@dataclass(frozen=True, slots=True)
class Step:
    id: str
    text: str
    how: str
    again: str  # se a pessoa empacar
    gesture: str = ""  # o desenho, em ``catalog``
    items: tuple[Target, ...] = ()
    goals: tuple[int, ...] = ()  # qual de ``items``, em ordem
    needs: str = ""  # campo de ``config.face``
    arms: bool = False

    @property
    def steps(self) -> int:
        return max(len(self.goals), 1)


STEPS = (
    Step("center", "Olhe para o ponto, com o rosto virado para ele", "Um segundo parado basta.",
         "Fique parado um instante, de frente para o meio da tela"),
    Step("move", "Vire o rosto: o cursor vai para onde ele aponta",
         "Pare em cima do botão marcado.",
         "Mova a cabeça, não só os olhos. Devagar, o cursor fica mais preciso",
         items=BIG, goals=(0, 1, 2)),
    Step("mouth", "Pare no botão e abra a boca", "Abra e feche: é um clique.",
         "Abra bem a boca, como num “á”, e feche", items=BIG, goals=(1, 0), needs="mouth"),
    Step("hand", "Pare no botão e feche a mão", "Juntar polegar e indicador também vale.",
         "Mostre a mão aberta para o celular, ao lado do corpo, e feche", "grab", BIG, (2, 1),
         needs="hand"),
    Step("small", "Agora os pequenos, do jeito que preferir",
         "Chegue perto, vá devagar e clique.",
         "O cursor não precisa estar bem no meio: perto já vale", items=SMALL, goals=(2, 0)),
    Step("drag", "Na janela, feche a mão, vire o rosto para a direita e abra",
         "O punho leva a janela. Pinça ou boca aberta arrastam o que está embaixo do cursor.",
         "Primeiro feche a mão e espere um instante; só depois vire o rosto", "grab",
         needs="hand"),
    Step("right", "Segure por um segundo sem mexer o rosto", "Boca ou mão. É o botão direito.",
         "Mantenha fechado até o anel se completar", items=BIG, goals=(2,)),
    Step("scroll", "Palma aberta e parada: incline a mão",
         "A página rola enquanto ela estiver inclinada.",
         "Espere um instante com a palma de frente antes de inclinar", "knob"),
    Step("sweep", "Varra com o braço para um lado", "Um movimento largo troca de janela.",
         "Mova o braço todo, do ombro, com o cotovelo à vista", "sweep", arms=True),
    Step("up", "Mão fechada: suba o braço e abra", "A janela do cursor vai à tela cheia.",
         "Feche bem a mão, suba depressa e abra no alto", "throw", arms=True),
    Step("down", "Mão aberta no alto: desça e feche", "Essa janela é minimizada.",
         "Desça depressa e feche a mão embaixo", "throw", arms=True),
)  # fmt: skip
THROWS = {"up": "maximize", "down": "minimize"}


@dataclass(frozen=True, slots=True)
class LessonView:
    """O que a tela da prática desenha."""

    index: int = 0
    total: int = 0
    step: Step | None = None
    text: str = ""
    how: str = ""
    note: str = ""
    done: int = 0
    goal: int = -1
    cursor: tuple[float, float] | None = None
    level: float = 0.0  # do anel do botão direito
    mouth: float | None = None  # 0..1 até apertar; ``None`` se não vê o rosto
    hand: float | None = None
    holding: bool = False
    rolled: float = 0.0
    cheer: bool = False
    finished: bool = False


def wanted(config: Config) -> tuple[Step, ...]:
    face = config.face
    on = {"": True, "mouth": face.mouth, "hand": face.hand}
    return tuple(s for s in STEPS if on[s.needs] and (config.big.arms or not s.arms))


def _over(item: Target, place: tuple[float, float], slack: float = 0.0) -> bool:
    x, y = place
    return item.x0 - slack <= x <= item.x1 + slack and item.y0 - slack <= y <= item.y1 + slack


class FaceTutorial:
    """``feed``, ``pose`` e ``see`` vêm da thread do pipeline; o resto, da interface."""

    face = True

    def __init__(self, config: Config, aspect: float = 16 / 9) -> None:
        self.aspect, self._config = aspect, config.face
        self.lessons = wanted(config)
        self._lock = threading.RLock()
        self._index = 0
        self._peaks: list[float] = []
        self._usual = config.face.mouth_need
        self._cursor: tuple[float, float] | None = None
        self._level = 0.0
        self._mouth: float | None = None
        self._hand: float | None = None
        self._by = ""  # quem apertou por último
        self._ready = False
        self._sees = "Procurando seu rosto…"
        self._away = False
        self._clear()

    def _clear(self) -> None:
        self._done, self._note, self._rolled = 0, "", 0.0
        self._since = self._cheer = self._in = None
        self._stuck = self._holding = False
        self._from: tuple[float, float] | None = None
        self._widest = 0.0
        step = self._step
        # Mais fácil enquanto se aprende; no fim da lição fica o que serve para esta pessoa
        self._config.mouth_need = EASY if step is not None and step.id == "mouth" else self._usual

    @property
    def _step(self) -> Step | None:
        return self.lessons[self._index] if self._index < len(self.lessons) else None

    @property
    def _goal(self) -> int:
        step = self._step
        if step is None or self._done >= len(step.goals) or self._cheer is not None:
            return -1
        return step.goals[self._done]

    # --- o que o pipeline conta ---

    def see(self, nose, mouth, hand, face: Face | None, t: float) -> None:
        with self._lock:
            step = self._step
            self._ready, self._away = nose.ready, nose.away
            if mouth.down:
                self._by = "mouth"
            elif hand.down:
                self._by = "hand"
            if step is None:
                return
            self._mouth = mouth.level if face is not None else None
            self._hand = hand.level if hand.seen(t) else None
            if face is None:
                self._sees = "Não vejo seu rosto: vire o celular para ele"
            elif face.size < FAR_FACE:
                self._sees = "Seu rosto está longe: aproxime o celular"
            else:
                self._sees = ""
            if self._cheer is not None:
                return
            if step.id == "mouth" and face is not None:
                self._widest = max(self._widest, face.mouth)
                if self._stuck and self._widest > NEED[0]:
                    self._config.mouth_need = max(0.6 * self._widest, 0.12)
                if mouth.down and mouth.peak:
                    self._peaks = [*self._peaks[-3:], mouth.peak]
            if step.id == "center" and nose.ready:
                self._done = 1
            if step.id != "move" or self._goal < 0:
                return
            if nose.xy is None or not _over(step.items[self._goal], nose.xy):
                self._in = None
            elif self._in is None:
                self._in = t
            elif t - self._in >= INSIDE:
                self._done, self._in = self._done + 1, None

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
            self._cursor, self._level = state.cursor, state.pinch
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
                if step.id == "mouth":
                    self._learn()

    def _learn(self) -> None:
        if self._peaks:
            half = 0.55 * sorted(self._peaks)[len(self._peaks) // 2]
            self._usual = round(min(max(half, NEED[0]), NEED[1]), 2)

    def _heard(self, step: Step, command: Command) -> None:
        match step.id, command:
            case (("mouth" | "hand" | "small"), ButtonDown(x, y, "left")):
                self._clicked(step, (x, y))
            case (("mouth" | "hand" | "small"), ButtonDown()):
                self._note = "Esse foi o botão direito: solte mais rápido"
            case "right", ButtonDown(x, y, "right"):
                if _over(step.items[self._goal], (x, y), SLACK):
                    self._done += 1
                else:
                    self._note = "Quase: leve o cursor até o botão marcado"
            case "right", ButtonDown():
                self._note = "Esse foi o clique comum: segure até o anel fechar"
            case "drag", (GrabStart(x, y) | ButtonDown(x, y, "left")):
                self._from, self._holding = (x, y), True
            case "drag", (GrabEnd(x, y) | ButtonUp(x, y, "left")):
                if self._from is not None and math.dist(self._from, (x, y)) >= CARRIED:
                    self._done += 1
                else:
                    self._note = "Isso clicou: segure fechado, vire o rosto e só então abra"
                self._from, self._holding = None, False
            case "scroll", Scroll(_, dy):
                self._rolled += dy
                self._done = int(abs(self._rolled) >= SCROLLED)
            case "sweep", Shortcut(Action.NEXT_WINDOW | Action.PREV_WINDOW):
                self._done += 1

    def _clicked(self, step: Step, place: tuple[float, float]) -> None:
        if self._goal < 0:
            return
        if not _over(step.items[self._goal], place, SLACK if step.id != "small" else 0.012):
            self._note = "Clicou, mas fora do botão marcado"
        elif step.id != "small" and self._by != step.id:
            wanted_ = "a boca" if step.id == "mouth" else "a mão"
            self._note = f"Valeu, mas nesta lição use {wanted_}"
        else:
            self._done += 1

    # --- interface ---

    @property
    def view(self) -> LessonView:
        with self._lock:
            step, total = self._step, len(self.lessons)
            if step is None:
                return LessonView(total, total, finished=True)
            note = self._sees or self._note
            if not note and step.id == "hand" and self._hand is None:
                note = "Não vejo sua mão: erga-a aberta, ao lado do corpo"
            if step.id != "center" and not self._ready and not self._sees:
                note = "Olhe para o meio da tela por um segundo"
            elif self._away and not self._sees:
                note = "O cursor travou? Olhe para o meio e segure a boca aberta ou a mão fechada"
            return LessonView(
                self._index, total, step, step.text, step.again if self._stuck else step.how,
                note, self._done, self._goal, self._cursor, self._level, self._mouth, self._hand,
                self._holding, self._rolled, self._cheer is not None,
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

    def close(self) -> None:
        """Sair no meio da lição da boca não deixa o limiar fácil valendo."""
        with self._lock:
            self._config.mouth_need = self._usual
