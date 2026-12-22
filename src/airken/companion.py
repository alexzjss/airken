"""O assistente em volta dos gestos: presença, timers, painel rápido e respostas.

Junta as partes e decide o que fazer com cada uma; não toca na interface: o que aparece sai por
``show`` e ``flash``. ``tick`` vem sempre da mesma thread; os pedidos, de qualquer uma.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass

from airken.config import Config
from airken.desktop.room import Room
from airken.presence import Presence
from airken.reminders import Item, Reminders
from airken.types import Face
from airken.voice.speaker import Speaker
from airken.voice.when import next_time, spoken

log = logging.getLogger(__name__)

GREET_AFTER = 45.0  # s fora para valer um cumprimento
PANEL, NOTICE, DUE = 6.0, 10.0, 20.0  # s que cada aviso fica
WEEK = ("segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo")
MONTHS = (
    "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
    "outubro", "novembro", "dezembro",
)  # fmt: skip


@dataclass(frozen=True, slots=True)
class Row:
    icon: str
    text: str
    detail: str = ""


@dataclass(frozen=True, slots=True)
class Card:
    clock: str
    date: str
    rows: tuple[Row, ...] = ()


@dataclass(frozen=True, slots=True)
class Notice:
    """Título por cima do painel; vazio = só o painel. ``seconds=0`` esconde."""

    title: str = ""
    seconds: float = PANEL
    alert: bool = False


class Companion:
    def __init__(
        self,
        config: Config,
        room: Room,
        reminders: Reminders,
        speaker: Speaker,
        show: Callable[[Notice], None],
        flash: Callable[[str], None],
        sound: Callable[[str], None] = lambda name: None,
        now: Callable[[], float] = time.time,
    ) -> None:
        self._config = config
        self._room, self._reminders, self._speaker = room, reminders, speaker
        self._show, self._flash, self._sound, self._now = show, flash, sound, now
        self.presence = Presence(config.presence)
        self._missed: list[Item] = []  # venceram sem ninguém para ver
        self._paused = False
        self._away_for: float | None = None  # voltou, mas a tela ainda está bloqueada
        self._warned = False

    # --- presença ---

    def tick(self, t: float, seen: bool | None, idle: float, face: Face | None = None) -> None:
        for event in self.presence.update(t, seen, idle, face):
            self._on_presence(event)
        if self._away_for is not None and not self._room.locked():
            gone, self._away_for = self._away_for, None
            self._welcome(gone)
        for item in self._reminders.due():
            if self.presence.away or self._away_for is not None:
                self._missed.append(item)
            self._ring(item)

    def stand_down(self) -> None:
        """O celular saiu, ou a pessoa apertou F8: ninguém está sendo observado."""
        if self._warned:
            self._show(Notice(seconds=0))
        self._warned = self._paused = False
        self._away_for = None
        self.presence.reset()

    def _on_presence(self, event: str) -> None:
        wanted = self._config.presence
        match event:
            case "pause":
                self._away_for = None
                if wanted.pause and not self._room.locked():
                    self._paused = True
                    self._room.pause()
            case "warn" if not self._room.locked():
                self._warned = True
                self._sound("open")
                self._show(Notice("Bloqueando o PC em instantes", 15.0, alert=True))
                self._speaker.say("Vou bloquear o computador. Volte para a câmera para cancelar.")
            case "lock" if not self._room.locked():
                self._warned = False
                self._show(Notice(seconds=0))
                if not self._room.lock():
                    log.warning("O Windows não aceitou bloquear a tela")
            case "back":
                if self._warned:
                    self._warned = False
                    self._show(Notice(seconds=0))
                self._away_for = self.presence.gone
            case "rest":
                minutes = round(wanted.rest_minutes)
                self._show(Notice("Hora de levantar um pouco", NOTICE))
                self._speaker.say(f"Você está aí há {spoken(minutes * 60)}. Que tal levantar?")
            case "slouch":
                self._flash("Endireite as costas")

    def _welcome(self, gone: float) -> None:
        wanted = self._config.presence
        if self._paused and wanted.resume:
            self._room.resume()
        self._paused = False
        missed, self._missed = self._missed, []
        if missed:
            self._show(Notice(" · ".join(item.label for item in missed)[:90], DUE, alert=True))
        elif wanted.resume and gone >= GREET_AFTER:
            self._show(Notice("Bom ter você de volta"))

    def _ring(self, item: Item) -> None:
        self._sound("alarm")
        self._show(Notice(item.text or "O timer acabou", DUE, alert=True))
        self._speaker.say(f"Lembrete: {item.text}" if item.text else "O timer acabou")

    # --- painel rápido ---

    def panel(self) -> None:
        self._show(Notice())

    def card(self) -> Card:
        """O painel de agora. Barato: pode ser pedido várias vezes por segundo."""
        now = dt.datetime.fromtimestamp(self._now())
        rows = []
        for item in self._reminders.pending[:3]:
            if item.text:
                at = dt.datetime.fromtimestamp(item.at)
                day = "" if at.date() == now.date() else f"{WEEK[at.weekday()]}, "
                rows.append(Row("bell", item.text, f"{day}{at:%H:%M}"))
            else:
                rows.append(Row("timer", "Timer", _countdown(item.at - self._now())))
        if track := self._room.track:
            icon = "play" if track.playing else "pause"
            rows.append(Row(icon, track.title, track.artist))
        if battery := self._room.battery():
            percent, plugged = battery
            rows.append(Row("battery", f"{percent}%", "na tomada" if plugged else ""))
        date = f"{WEEK[now.weekday()]}, {now.day} de {MONTHS[now.month - 1]}"
        return Card(f"{now:%H:%M}", date, tuple(rows))

    # --- pedidos falados ---

    def answer(self, text: str) -> None:
        """Na tela e, se a pessoa quer, em voz alta."""
        self._flash(text)
        self._speaker.say(text)

    def ask(self, what: str) -> None:
        now = dt.datetime.fromtimestamp(self._now())
        self.panel()
        match what:
            case "time":
                self._speaker.say(f"São {now.hour} e {now.minute}" if now.minute else _hour(now))
            case "battery":
                battery = self._room.battery()
                self._speaker.say(
                    f"Bateria em {battery[0]} por cento" if battery else "Este PC não tem bateria"
                )
            case "music":
                track = self._room.track
                self._speaker.say(
                    f"{track.title}, de {track.artist}" if track and track.artist else ""
                )

    def timer(self, seconds: int) -> None:
        self._reminders.add(self._now() + seconds)
        self.answer(f"Timer de {spoken(seconds)}")

    def remind(self, wait: str, clock: str, what: str) -> bool:
        now = dt.datetime.fromtimestamp(self._now())
        at = now + dt.timedelta(seconds=int(wait)) if wait else next_time(clock, now)
        if at is None:
            return False
        self._reminders.add(at.timestamp(), what)
        day = "" if at.date() == now.date() else "amanhã, "
        self.answer(f"Lembro {day}às {at:%H:%M}: {what}")
        return True

    def cancel_timer(self) -> None:
        item = self._reminders.cancel()
        if item is None:
            self.answer("Não há timer nem lembrete")
        else:
            self.answer(f"Cancelado: {item.label}")

    def time_left(self) -> None:
        pending = self._reminders.pending
        item = next((i for i in pending if not i.text), pending[0] if pending else None)
        if item is None:
            self.answer("Não há timer nem lembrete")
        else:
            self.answer(f"Faltam {spoken(item.at - self._now())}")

    def lock(self) -> None:
        if not self._room.lock():
            self.answer("O Windows não deixou bloquear")

    def hush(self) -> None:
        self._speaker.hush()


def _countdown(left: float) -> str:
    left = max(int(left + 0.999), 0)
    hours, rest = divmod(left, 3600)
    text = f"{rest // 60:02d}:{rest % 60:02d}"
    return f"{hours}:{text}" if hours else text


def _hour(now: dt.datetime) -> str:
    return "É uma hora" if now.hour == 1 else f"São {now.hour} horas"
