"""Comandos grandes: palma, duas mãos, cabeça e corpo.

Roda antes do motor fino e decide se o quadro ainda é dele. Sem relógio próprio: o tempo vem
de ``HandFrame.t``. Se a câmera parar, chame ``update`` com um ``HandFrame`` vazio e o tempo
atual, para um redimensionamento em curso terminar.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from airken.big.body import Body, wrists
from airken.big.hands import look
from airken.big.head import DRAGGING, Head
from airken.big.palm import PalmGestures
from airken.big.people import People
from airken.big.two_hands import TwoHands
from airken.config import BigConfig
from airken.types import Action, BodyFrame, Command, Hand, HandFrame, Mode, Shortcut

__all__ = ["BigGestures", "BigOutput", "People"]

STALE = 0.5
ASPECT_CHANGE = 0.02
LABEL_SECONDS = 0.25  # curto: o texto precisa sumir para o próximo gesto igual piscar de novo
SHORTCUT_GAP = 1.2  # levantar o braço logo após varrer para cima não reabre o que já abriu
ARM_TAIL = 1.0  # baixar o braço erguido não é varrer para baixo
LABELS = {
    Action.NEXT_WINDOW: "Próxima janela",
    Action.PREV_WINDOW: "Janela anterior",
    Action.TASK_VIEW: "Visão de tarefas",
    Action.SHOW_DESKTOP: "Área de trabalho",
    Action.PLAY_PAUSE: "Tocar/pausar",
}


@dataclass(frozen=True, slots=True)
class BigOutput:
    commands: tuple[Command, ...] = ()
    capture: bool = False  # o motor fino não deve receber este quadro
    paused: bool = False  # nada age; o motor fino deve ser reiniciado
    side: Literal["left", "right"] | None = None  # para onde a pessoa olha, se pausou por isso
    label: str = ""


class BigGestures:
    def __init__(self, config: BigConfig) -> None:
        self.config = config
        self._palm = PalmGestures()
        self._two = TwoHands()
        self._head = Head()
        self._body = Body()
        self.reset()

    def reset(self) -> None:
        for part in (self._palm, self._two, self._head, self._body):
            part.reset()
        self._t = self._body_t = self._shortcut_t = -math.inf
        self._aspect: float | None = None
        self.crossing = False  # braços cruzados pausam mesmo com o resto do corpo desligado
        self.arms_only = False  # o rosto é o mouse: palma erguida é só a mão pronta para clicar
        self._label = ""
        self._label_until = -math.inf

    @property
    def since(self) -> float | None:
        """Início da varredura em curso; até ali o cursor ainda era de quem aponta."""
        return self._palm.since

    @property
    def patient(self) -> bool:
        return self._head.patient

    @patient.setter
    def patient(self, on: bool) -> None:
        self._head.patient = on

    @property
    def travel(self) -> float:
        return self._palm.travel

    def busy(self) -> None:
        self._palm.busy()

    @property
    def turn(self) -> tuple[float, float] | None:
        """Graus que o rosto está virado para a direita e para cima, se já se sabe o centro."""
        return self._head.turn

    def recenter(self) -> None:
        """Chame ao trocar de monitor: para onde a pessoa olha agora vira o neutro."""
        self._head.recenter()

    def update(
        self,
        hands: HandFrame,
        body: BodyFrame | None,
        mode: Mode,
        cursor: tuple[float, float] | None = None,
        helper: Hand | None = None,
    ) -> BigOutput:
        """``helper``: a mão de apoio, cuja palma aberta não é um comando."""
        t = self._t = max(self._t, hands.t)
        config = self.config
        commands: list[Command] = list(self._rotated(hands.aspect))
        seen = look(hands)
        alone = [s for s in seen if s.hand is not helper]
        # O corpo vem de outra thread: logo após girar o celular ainda chega na proporção antiga
        if body is not None and (t - body.t > STALE or not _same(body.aspect, hands.aspect)):
            body = None
        fresh = body if body is not None and body.t > self._body_t else None
        if fresh is not None:
            self._body_t = fresh.t
        busy = self._two.active is not None or mode in DRAGGING

        if config.head:
            palm = any(s.flat() and abs(s.facing) > 0.6 for s in alone)
            self._head.update(t, fresh, mode, busy, palm)
        else:
            self._head.reset()
        if not (config.body or self.crossing):
            self._body.reset()
        elif fresh is not None:
            recent = t - self._shortcut_t < SHORTCUT_GAP
            extra, label = self._body.update(fresh, mode, busy, self._head.paused, recent)
            if not config.body:
                extra, label = (), label if label in ("Pausado", "Retomado") else ""
            commands += extra
            self.say(t, label)

        if self._body.paused or self._head.paused:
            commands += self._two.stop()
            self._two.reset()
            self._palm.reset()
            label = "Pausado" if self._body.paused else "Olhando para fora"
            return BigOutput(tuple(commands), False, True, self._head.side, label)

        capture, live = False, ""
        if config.two_hands:
            pair = wrists(body) if body is not None else None
            extra, capture, live = self._two.update(t, seen, mode, cursor, pair)
            commands += extra
        else:
            commands += self._two.stop()
            self._two.reset()

        if config.palm and not self.arms_only:
            # Com a outra mão erguida e aberta, a palma parada é apoio, não "tocar/pausar"
            pair = any(s.hand is helper and s.f.upright > 0.3 and s.f.openness > 0.5 for s in seen)
            blocked = capture or pair or t - self._body.arm_t < ARM_TAIL
            action, sweeping, hint = self._palm.update(t, alone, mode, blocked)
            capture = capture or sweeping
            ahead = self._palm.ahead
            live = live or hint or (LABELS[ahead] if ahead else "")
            if action is not None:
                commands.append(Shortcut(action))
                self.say(t, LABELS[action])
        else:
            self._palm.reset()

        if any(isinstance(c, Shortcut) for c in commands):
            self._shortcut_t = t
        if not live and t < self._label_until:
            live = self._label
        return BigOutput(tuple(commands), capture, False, None, live)

    def _rotated(self, aspect: float) -> tuple[Command, ...]:
        """Girar o celular muda todas as posições de uma vez; isso não pode parecer gesto."""
        before, self._aspect = self._aspect, aspect
        if before is None or _same(before, aspect):
            return ()
        ended = self._two.stop()
        self._two.reset()
        self._palm.reset()
        self._head.reset()
        self._body.forget()
        return ended

    def say(self, t: float, label: str) -> None:
        if label:
            self._label, self._label_until = label, t + LABEL_SECONDS


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= ASPECT_CHANGE * max(abs(a), abs(b))
