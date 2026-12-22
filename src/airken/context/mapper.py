"""Traduz os comandos do motor conforme o app em primeiro plano. Puro: sem relógio nem sistema.

Só a rolagem com dois dedos e a palma parada mudam de sentido; o resto sempre passa intacto.
Sinais de ``Scroll``: dedos para cima dão dy < 0 e dedos para a direita dão dx < 0, porque o
conteúdo acompanha a mão. Medidas em cliques de roda; com a velocidade padrão, 1,3 = 1 cm de mão.

Chamar ``map`` a cada passo, mesmo sem comandos: os passos de volume e as decisões pendentes
dependem do tempo.
"""

from __future__ import annotations

import math
from dataclasses import replace

from airken.types import (
    Action,
    Command,
    Context,
    ReleaseAll,
    Scene,
    Scroll,
    ScrollEnd,
    ScrollStart,
    Shortcut,
    Zoom,
)

# --- Vídeo ---
LOCK = 0.8  # cliques até escolher entre volume e tempo
UNLOCK = 0.35  # s com os dedos parados até poder trocar de eixo
VOLUME_STEP, SEEK_STEP = 1.3, 2.6  # 1 cm e 2 cm de mão por passo
VOLUME_EVERY, SEEK_EVERY = 0.03, 0.18  # s entre passos; os players perdem setas mais rápidas
VOLUME_QUEUE, SEEK_QUEUE = 12, 4  # passos que ainda saem depois do movimento

# --- Trocar de faixa e girar fotos ---
SKIP_TRAVEL, SKIP_WITHIN = 5.0, 0.3  # cliques (5 cm) e s
MUSIC = 3.0  # s
QUARTER, TURN_LOST = 55.0, 0.6  # graus para um quarto de volta; s
ASIDE = (Action.NEXT_WINDOW, Action.PREV_WINDOW)

# --- Voltar e avançar ---
FLICK_TRAVEL, FLICK_SPEED = 5.0, 45.0  # cliques (4 cm) e cliques/s (0,35 m/s)
FLICK_SHORT = 2.5  # basta se os dedos soltaram em velocidade
STRAIGHT = 2.0  # quantas vezes mais horizontal que vertical
EARLY, EARLY_TRAVEL = 0.08, 1.0  # quem começa devagar está rolando: decide logo
DECIDE = 0.18  # s; o máximo que a rolagem horizontal espera
FRAME = 0.05  # s; o primeiro deslocamento aconteceu desde o quadro anterior
SLIDE_SPEED, SLIDE_WINDOW = 20.0, 0.4  # aqui não há rolagem com que confundir
SAME_AGAIN = 0.25  # s até aceitar outro no mesmo sentido
RETURN = 0.9  # s em que o sentido oposto é só a mão voltando

# (dedos para a esquerda, dedos para a direita)
FLICKS = {
    Scene.BROWSER: (Action.FORWARD, Action.BACK),
    Scene.SLIDES: (Action.NEXT_SLIDE, Action.PREV_SLIDE),
}

# O que a palma varrendo para os lados faz ali, em vez de trocar de janela
SWEEPS = {
    (Scene.BROWSER, Action.NEXT_WINDOW): Action.NEXT_TAB,
    (Scene.BROWSER, Action.PREV_WINDOW): Action.PREV_TAB,
    (Scene.PHOTOS, Action.NEXT_WINDOW): Action.SEEK_FORWARD,
    (Scene.PHOTOS, Action.PREV_WINDOW): Action.SEEK_BACK,
}

HINTS = {
    Scene.GENERAL: "Dois dedos rolam a página",
    Scene.BROWSER: "Dois dedos rolam; impulso para a direita volta, para a esquerda avança",
    Scene.VIDEO: "Dois dedos: sobe e desce o volume, para os lados avança ou volta o vídeo",
    Scene.PHOTOS: "Palma para os lados passa as fotos",
    Scene.SLIDES: "Impulso com dois dedos: esquerda avança o slide, direita volta",
}


class ContextMapper:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._t = -math.inf  # chamada anterior
        self._music = -math.inf
        self._turned = (0.0, -math.inf)  # graus que as duas mãos giraram a foto, e quando
        self._flicked = (0, -math.inf)  # sentido e fim do último impulso aceito
        self._clear()

    def _clear(self) -> None:
        """Nenhum gesto em curso e nada por sair."""
        self._scene: Scene | None = None  # cena do ScrollStart; vale até o fim do gesto
        self._x = self._y = 0.0  # percurso da mão: + direita, + para cima
        self._background = False  # a música toca atrás de outro programa
        self._axis = ""  # vídeo: "", "x" ou "y"
        self._level = 0  # passos já contados neste eixo
        self._moved_t = -math.inf
        self._queue = 0  # passos por enviar, com sinal
        self._queue_axis = ""
        self._step_t = -math.inf
        self._phase = "undecided"  # impulso: undecided, scroll ou flick
        self._fired = False
        self._since: float | None = None

    def hint(self, context: Context) -> str:
        """Uma linha dizendo o que os gestos fazem aqui."""
        palm = "dita texto" if self._dictates(context) else "toca ou pausa"
        return f"{HINTS[context.scene]} · Palma parada {palm}"

    def music(self, t: float) -> None:
        """A palma acabou de mexer na música: por um tempo, dois dedos também são dela."""
        self._music = t + MUSIC

    def _is_music(self, context: Context, t: float) -> bool:
        return context.scene is not Scene.VIDEO and t < self._music

    def map(self, commands: tuple[Command, ...], context: Context, t: float) -> tuple[Command, ...]:
        out: list[Command] = []
        for command in commands:
            match command:
                case ScrollStart():
                    self._clear()
                    self._scene = context.scene
                    if self._is_music(context, t):
                        self._scene, self._background = Scene.VIDEO, True
                    out.append(command)
                case Scroll(dx, dy) if self._scene is Scene.VIDEO:
                    self._video(-dx, -dy, t)
                case Scroll(dx, dy) if self._scene in FLICKS and self._phase != "scroll":
                    self._flick(-dx, -dy, context, t, out)
                case ScrollEnd():
                    out += self._end(command, context, t)
                case Shortcut(Action.PLAY_PAUSE) if self._dictates(context):
                    out.append(Shortcut(Action.DICTATE))
                case Shortcut(action, times) if context.scene is Scene.VIDEO and action in ASIDE:
                    self._clear()
                    self._queue_axis = "x"
                    self._queue = times if action is Action.NEXT_WINDOW else -times
                case Zoom(turn=turn) if context.scene is Scene.PHOTOS:
                    out.append(command)
                    self._rotate(turn, t, out)
                case Shortcut(action) if (context.scene, action) in SWEEPS:
                    out.append(Shortcut(SWEEPS[context.scene, action]))
                case ReleaseAll():
                    self._clear()
                    out.append(command)
                case _:
                    out.append(command)
        # Dedos parados não geram Scroll, mas o prazo da decisão corre do mesmo jeito
        self._settle(t, out)
        self._drain(context, t, out)
        self._t = t
        return tuple(out)

    @staticmethod
    def _dictates(context: Context) -> bool:
        return context.editing and context.scene is not Scene.VIDEO

    # --- Vídeo: percurso vira passos contados, então a velocidade não muda o resultado ---

    def _video(self, right: float, up: float, t: float) -> None:
        if t - self._moved_t > UNLOCK:
            self._axis, self._level = "", 0
            self._x = self._y = 0.0
        self._moved_t = t
        self._since = self._since if self._since is not None else max(self._t, t - FRAME)
        self._x += right
        self._y += up
        if not self._axis:
            if max(abs(self._x), abs(self._y)) < LOCK:
                return
            self._axis = "x" if abs(self._x) > abs(self._y) else "y"
        if self._axis != self._queue_axis:
            self._queue, self._queue_axis = 0, self._axis
        horizontal = self._axis == "x"
        travel = self._x / SEEK_STEP if horizontal else self._y / VOLUME_STEP
        # Cada passo exige um percurso inteiro a partir do último: o tremor não vai e volta
        steps = math.trunc(travel - self._level + math.copysign(1e-9, travel - self._level))
        self._level += steps
        limit = SEEK_QUEUE if horizontal else VOLUME_QUEUE
        self._queue = max(-limit, min(limit, self._queue + steps))

    def _skip(self, way: int, t: float, out: list[Command]) -> None:
        """Impulso curto e solto: troca de faixa em vez de avançar o tempo."""
        self._queue = 0
        last, ended = self._flicked
        if t - ended >= (SAME_AGAIN if way == last else RETURN):
            self._flicked = (way, t)
            # Como num carrossel: levar para a esquerda traz a próxima
            out.append(Shortcut(Action.PREV_TRACK if way > 0 else Action.NEXT_TRACK))

    def _rotate(self, turn: float, t: float, out: list[Command]) -> None:
        angle, last = self._turned
        angle = turn + (angle if t - last < TURN_LOST else 0.0)
        if abs(angle) >= QUARTER:
            # Só há atalho para um lado: três quartos dão a volta pelo outro
            out += [Shortcut(Action.ROTATE)] * (1 if angle > 0 else 3)
            angle -= math.copysign(90.0, angle)
        self._turned = (angle, t)

    def _drain(self, context: Context, t: float, out: list[Command]) -> None:
        if not self._queue:
            return
        horizontal = self._queue_axis == "x"
        if context.scene is not Scene.VIDEO and (horizontal or not self._background):
            self._queue = 0  # as setas cairiam em outro programa
            return
        if horizontal and self._since is not None and t - self._since <= SKIP_WITHIN:
            return  # ainda pode ser o impulso que troca de faixa
        if t - self._step_t < (SEEK_EVERY if horizontal else VOLUME_EVERY) - 1e-6:
            return
        more = self._queue > 0
        self._queue -= 1 if more else -1
        self._step_t = t
        if horizontal:
            out.append(Shortcut(Action.SEEK_FORWARD if more else Action.SEEK_BACK))
        else:
            out.append(Shortcut(Action.VOLUME_UP if more else Action.VOLUME_DOWN))

    # --- Impulso horizontal: navegador e slides ---

    def _flick(self, right: float, up: float, context: Context, t: float, out: list) -> None:
        if self._phase == "flick":
            return  # um por gesto; o resto do movimento não rola nada
        slides = self._scene is Scene.SLIDES
        if self._since is None or (slides and t - self._since > SLIDE_WINDOW):
            self._since = max(self._t, t - FRAME)
            self._x = self._y = 0.0
        self._x += right
        self._y += up
        if abs(self._x) < STRAIGHT * abs(self._y):
            if not slides:
                self._as_scroll(out)
            return
        elapsed = max(t - self._since, 1e-3)
        speed = SLIDE_SPEED if slides else FLICK_SPEED
        if abs(self._x) >= FLICK_TRAVEL and abs(self._x) / elapsed >= speed:
            self._fire(context, t, out)

    def _fire(self, context: Context, t: float, out: list[Command]) -> None:
        if context.scene is not self._scene:  # o app mudou no meio: não age no novo
            if self._scene is not Scene.SLIDES:
                self._as_scroll(out)
            return
        self._phase = "flick"
        way = 1 if self._x > 0 else -1
        last, ended = self._flicked
        if t - ended < (SAME_AGAIN if way == last else RETURN):
            return
        self._flicked, self._fired = (way, t), True
        out.append(Shortcut(FLICKS[self._scene][way > 0]))

    def _as_scroll(self, out: list[Command]) -> None:
        """Era rolagem comum: devolve o que ficou retido e não olha mais este gesto."""
        self._phase = "scroll"
        if self._x or self._y:
            out.append(Scroll(-self._x, -self._y))
        self._x = self._y = 0.0

    def _settle(self, t: float, out: list[Command]) -> None:
        if self._scene is not Scene.BROWSER or self._phase != "undecided" or self._since is None:
            return
        elapsed = t - self._since
        if elapsed >= DECIDE or (elapsed >= EARLY and abs(self._x) < EARLY_TRAVEL):
            self._as_scroll(out)

    def _end(self, end: ScrollEnd, context: Context, t: float) -> list[Command]:
        scene, out = self._scene, []
        if scene is Scene.VIDEO and self._since is not None and t - self._since <= SKIP_WITHIN:
            if abs(self._x) >= max(SKIP_TRAVEL, STRAIGHT * abs(self._y)):
                self._skip(1 if self._x > 0 else -1, t, out)
        if scene in FLICKS and self._phase == "undecided" and self._since is not None:
            speed = SLIDE_SPEED if scene is Scene.SLIDES else FLICK_SPEED
            fast = abs(end.vx) >= max(speed, STRAIGHT * abs(end.vy)) and end.vx * self._x < 0
            straight = abs(self._x) >= max(FLICK_SHORT, STRAIGHT * abs(self._y))
            if fast and straight:
                self._fire(context, t, out)
            elif scene is Scene.BROWSER:
                self._as_scroll(out)
        if self._fired:
            # A mão ainda volta depois de soltar: o prazo conta do fim do gesto
            self._flicked = (self._flicked[0], t)
        still = scene in (Scene.VIDEO, Scene.SLIDES) or self._phase == "flick"
        self._scene = None  # os passos de vídeo já contados ainda saem
        self._phase, self._since, self._fired = "undecided", None, False
        return [*out, replace(end, vx=0.0, vy=0.0) if still else end]
