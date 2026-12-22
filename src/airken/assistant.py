"""Une fala, menus e Windows: decide quem atende cada pedido.

Recebe eventos da thread que lê a ponte de voz. Não toca na interface: textos saem por ``say``.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable, Sequence

from airken.companion import Companion
from airken.desktop.shell import DesktopShell, NullShell, best_match
from airken.stage import Stage
from airken.voice import Voice
from airken.voice.commands import Intent, fix_dictation, number, plain, understand

log = logging.getLogger(__name__)

VOLUME_STEPS = 5  # cada passo do Windows vale 2%
FIX_SECONDS = 20.0  # curto: depois disso a pessoa já pode ter digitado outra coisa
_TYPE = re.compile(r"\s*(?:digit[ae]|escrev[ae]|digitar|escrever)[:,]?\s+(.+)", re.I | re.S)
_DICTATE = {"ditar", "ditado", "modo ditado", "comeca a ditar", "quero ditar"}
_END = {"parar ditado", "para de ditar", "fim do ditado", "terminei", "parar"}


class Assistant:
    def __init__(
        self,
        stage: Stage,
        shell: DesktopShell | NullShell,
        voice: Voice,
        say: Callable[[str], None],
        clock: Callable[[], float] = time.monotonic,
        companion: Companion | None = None,
    ) -> None:
        self._companion = companion
        self._teaching: str | None = None  # nome da rotina que está sendo mostrada
        self.on_object: Callable[[str], None] = lambda what: None
        self.on_speak: Callable[[bool], None] = lambda on: None
        self.macros: Callable[[], Sequence[tuple[str, str]]] = lambda: ()  # id e nome
        self._stage, self._shell, self._voice = stage, shell, voice
        self._say, self._clock = say, clock
        self._mode = "command"
        self._typed: tuple[str, float] | None = None  # último ditado, enquanto dá para corrigir
        self._active = True
        self._told = False  # o Flyboard já explicou como terminou o pedido
        self._told_failure = False
        self.on_status: Callable[[str], None] = lambda text: None
        stage.on_listen = self.on_listen

    # --- do palco ---

    def on_listen(self, what: str) -> None:
        if what == "start":
            self._active = True
            if self._companion:
                self._companion.hush()  # o microfone não pode ouvir a própria resposta
            self._voice.listen(self._mode)
        else:
            self._voice.stop_listening(discard=what == "discard")
            if what == "discard":
                self._mode = "command"

    def on_used(self) -> None:
        """A pessoa clicou em algo: o cursor de texto pode estar em outro lugar."""
        self._typed = None

    def cancel(self) -> None:
        """Parada de emergência: nada que chegue depois disto age."""
        self._active = False
        self._mode = "command"
        self._typed = self._teaching = None
        if self._companion:
            self._companion.hush()
        self._voice.cancel()

    # --- da voz ---

    def on_event(self, event: dict) -> None:
        match event.get("ev"):
            case "ready":
                self._stage.can_listen = bool(event.get("speech"))
                if not event.get("speech"):
                    self.on_status("O Flyboard abriu, mas sem reconhecimento de fala.")
                elif not event.get("model"):
                    self.on_status("Pronta. Sem o modelo do Flyboard, só frases diretas.")
                else:
                    self.on_status("Pronta.")
            case "closed" | "failed":
                self._stage.can_listen = False
                self._stage.heard()
                text = str(event.get("text") or "")
                if text:
                    self.on_status(f"O Flyboard não abriu: {text.splitlines()[0][:160]}")
                elif not self._told_failure:  # "closed" vem logo depois de "failed"
                    self.on_status("A voz parou. Desligue e ligue de novo.")
                self._told_failure = bool(text)
            case "thinking":
                self._stage.listening("Entendendo…")
            case "heard":
                self._heard(event)
            case "ask":
                self._ask(event)
            case "say" if self._active:
                self._told = True
                self._answer(str(event.get("text", ""))[:120])
            case "done" if self._active and not event.get("ok") and not self._told:
                log.info("Flyboard: %s", event.get("reason"))  # um código, não o pedido
                self._answer("Não consegui fazer isso")

    def _answer(self, text: str) -> None:
        if self._companion:
            self._companion.answer(text)
        else:
            self._say(text)

    def _ask(self, event: dict) -> None:
        question = int(event["id"])
        if self._active:
            self._stage.ask(str(event["text"]), lambda yes: self._voice.answer(question, yes))
        else:
            self._voice.answer(question, False)

    def _heard(self, event: dict) -> None:
        self._stage.heard()
        text = str(event.get("text") or "").strip()
        if not self._active:
            return
        if event.get("error"):
            self._mode = "command"
            self._say(str(event["error"])[:120])
        elif not text:
            ended, self._mode = self._mode == "dictation", "command"
            self._say("Fim do ditado" if ended else "Não ouvi nada")
        elif event.get("mode") == "dictation":
            self._dictate(text)
        else:
            self._command(text)

    # --- ditado ---

    def _dictate(self, text: str) -> None:
        if plain(text) in _END:
            self._mode = "command"
            self._say("Fim do ditado")
            return
        if not self._fix(text):
            self._type(text)
        self._listen_on()

    def _listen_on(self) -> None:
        """Ditado segue até um silêncio longo, "terminei" ou fechar a mão."""
        self._mode = "dictation"
        self._stage.show("listen")
        self._stage.listening("Ditando…")

    def _type(self, text: str) -> None:
        text = text.rstrip() + " "
        self._shell.run(f"text:{text}")
        self._typed = text, self._clock()

    def _fix(self, text: str) -> bool:
        if self._typed is None or self._clock() - self._typed[1] > FIX_SECONDS:
            return False
        last = self._typed[0]
        fixed = fix_dictation(text, last)
        if fixed is None:
            return False
        self._shell.run(f"retype:{len(last)}:{fixed}")
        self._typed = (fixed, self._clock()) if fixed else None
        self._say("Corrigido" if fixed else "Apagado")
        return True

    # --- comandos ---

    def _command(self, text: str) -> None:
        if self._fix(text):
            return
        if match := _TYPE.fullmatch(text):
            self._type(match[1])
            return
        if plain(text) in _DICTATE:
            self._listen_on()
            return
        self._typed = None
        intent = understand(text, labels=self._stage.showing == "labels")
        self._say(f"“{text}”"[:120])
        if intent is None or not self._run(intent):
            self._told = False
            self._voice.run(text)

    def _run(self, intent: Intent) -> bool:
        """Falso: ninguém aqui sabe fazer; o Flyboard tenta."""
        value = intent.value
        match intent.kind:
            case "window":
                self._shell.run(f"{'here' if intent.here else 'front'}:{value}")
            case "click":
                double = value == "double"
                self._stage.press("left" if double else value, 2 if double else 1)
            case "show":
                self._stage.show(value)
                if value == "labels":
                    self._voice.listen("command")  # só falta dizer o número
            case "label":
                if not self._stage.choose_label(int(value)):
                    self._say(f"Não há botão {value}")
            case "key":
                self._shell.run(f"key:{value}")
            case "volume" if value in "+-":
                for _ in range(VOLUME_STEPS):
                    self._shell.run("act:volume_up" if value == "+" else "act:volume_down")
            case "volume":
                self._shell.run(f"volume:{value}")
            case "layout-save":
                self._shell.run("do:save-layout")
            case "layout":
                names = list(self._shell.layouts())
                n = number(value)
                found = best_match(value, names) if n is None else -1
                if found < 0:
                    found = best_match(f"arranjo {value if n is None else n}", names)
                if found < 0:
                    self._answer("Não há esse arranjo nem essa rotina")
                else:
                    self._shell.run(f"layout:{names[found]}")
            case "open":
                return bool(self._shell.open(value))
            case "macro":
                known = list(self.macros())
                found = best_match(value, [name for _, name in known])
                if found < 0:
                    return False
                self._shell.run(known[found][0])
            case "layout-forget":
                names = list(self._shell.layouts())
                found = best_match(value, names)
                if found >= 0:
                    self._shell.forget_layout(names[found])
                self._answer(f"Apaguei: {names[found]}" if found >= 0 else "Não há essa rotina")
            case "teach":
                self._teaching = value.capitalize() or f"Rotina {len(self._shell.layouts()) + 1}"
                self._answer("Arrume a tela como quer e diga: pronto")
            case "taught" if self._teaching:
                self._shell.save_layout(self._teaching)
                self._teaching = None
            case "taught":
                return False
            case "object" if value == "wipe":
                if self._stage.showing != "draw":
                    return False
                self._stage.wipe()
            case "object":
                self.on_object(value)
            case "quiet":
                self._shell.run(f"quiet:{value}")
            case "speak" | "hush":
                self.on_speak(intent.kind == "speak")
                self._say("Vou responder falando" if intent.kind == "speak" else "Fico em silêncio")
            case "cancel":
                self._teaching = None
                self._stage.close()
            case _ if self._companion:
                return self._ask_companion(intent)
            case _:
                return False
        return True

    def _ask_companion(self, intent: Intent) -> bool:
        companion, value = self._companion, intent.value
        match intent.kind:
            case "timer":
                companion.timer(int(value))
            case "remind":
                return companion.remind(*value.split("|", 2))
            case "timer-cancel":
                companion.cancel_timer()
            case "timer-left":
                companion.time_left()
            case "panel":
                companion.ask(value)
            case "lock":
                companion.lock()
            case _:
                return False
        return True
