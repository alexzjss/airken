"""Presença, lembretes, respostas e o painel rápido, sem Windows nem câmera."""

import datetime as dt

import pytest

from airken.companion import Companion, Notice
from airken.config import Config, PresenceConfig
from airken.desktop.room import Track
from airken.presence import Presence
from airken.reminders import Item, Reminders
from airken.types import Face
from airken.voice import when
from airken.voice.speaker import Speaker

FAR = 1e9


class Life:
    """Passa o tempo em passos de 0,3 s, como o app."""

    def __init__(self, **config):
        self.presence = Presence(PresenceConfig(**config))
        self.t, self.log = 100.0, []

    def go(self, seconds, seen, idle=FAR, face=None):
        for _ in range(round(seconds / 0.3)):
            self.t += 0.3
            self.log += [(e, self.t) for e in self.presence.update(self.t, seen, idle, face)]
        return self

    @property
    def events(self):
        return [e for e, _ in self.log]


def test_leaving_pauses_warns_locks_and_coming_back_undoes():
    life = Life()
    life.go(60, True)
    left = life.t
    life.go(130, False)
    assert life.events == ["pause", "warn", "lock"]
    assert [round(t - left) for _, t in life.log] == [10, 105, 120]
    life.go(3, True)
    assert life.events[-1] == "back" and life.presence.gone == pytest.approx(131, abs=1)
    assert not life.presence.away


@pytest.mark.parametrize(
    ("before", "seen", "idle"),
    [
        (True, False, 0.5),  # fora da imagem, mas digitando
        (True, None, FAR),  # câmera tapada, no escuro ou desconectada
        (False, False, FAR),  # a câmera nunca viu ninguém: não sabe nada
    ],
)
def test_doubt_never_locks(before, seen, idle):
    life = Life()
    life.go(60, before, idle=0.1 if not before else FAR)
    life.go(400, seen, idle)
    assert "lock" not in life.events and "pause" not in life.events


def test_a_camera_that_rarely_sees_the_person_is_not_trusted():
    life = Life()
    for _ in range(30):
        life.go(0.6, True).go(1.8, False)
    life.go(300, False)
    assert life.events == []


def test_a_glimpse_of_someone_passing_is_not_a_return():
    life = Life(lock=False)
    life.go(60, True).go(30, False).go(0.3, True).go(5, False)
    assert life.events == ["pause"]


def test_rest_counts_sitting_time_and_a_real_break_restarts_it():
    life = Life(rest_minutes=50, lock=False)
    life.go(45 * 60, True).go(200, False).go(45 * 60, True)
    assert "rest" not in life.events
    life.go(6 * 60, True)
    assert life.events.count("rest") == 1


def test_slouching_is_told_once_and_moving_the_phone_is_not_slouching():
    up, down = Face(0, 0, 0, 0.5, 0.40, 0.20), Face(0, 0, 0, 0.5, 0.52, 0.20)
    life = Life()
    life.go(200, True, face=up).go(240, True, face=down)
    assert life.events == []
    life.go(120, True, face=down)
    assert life.events == ["slouch"]
    other = Life()
    other.go(200, True, face=up).go(900, True, face=Face(0, 0, 0, 0.5, 0.80, 0.20))
    assert other.events == []


# --- lembretes ---


def test_reminders_survive_and_old_timers_do_not_ring(tmp_path):
    now = [1000.0]
    path = tmp_path / "reminders.json"
    first = Reminders(path, lambda: now[0])
    first.add(1060)
    first.add(1030, "tirar o pão")
    now[0] = 1031
    assert first.due() == [Item(1030, "tirar o pão")] and first.due() == []
    first.add(1100, "ligar para a Ana")
    now[0] = 9000
    again = Reminders(path, lambda: now[0])
    assert again.pending == [Item(1100, "ligar para a Ana")]  # o timer velho não toca
    path.write_text("{", "utf-8")
    assert Reminders(path).pending == []


def test_cancel_takes_the_last_one_made():
    reminders = Reminders(clock=lambda: 0.0)
    reminders.add(100, "a")
    reminders.add(500)
    assert reminders.cancel() == Item(500) and reminders.cancel() == Item(100, "a")
    assert reminders.cancel() is None


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("15h30", (22, 15, 30)),
        ("tres e meia da tarde", (22, 15, 30)),
        ("tres", (22, 15, 0)),
        ("nove", (22, 21, 0)),
        ("vinte e duas", (22, 22, 0)),
        ("meio dia", (23, 12, 0)),
        ("8 da manha", (23, 8, 0)),
        ("meia noite", (23, 0, 0)),
    ],
)
def test_spoken_times_are_the_next_ones(said, expected):
    at = when.next_time(said, dt.datetime(2026, 12, 22, 14, 10))
    assert (at.day, at.hour, at.minute) == expected


def test_nonsense_is_no_time():
    assert when.next_time("25h00", dt.datetime.now()) is None
    assert when.next_time("banana", dt.datetime.now()) is None
    assert when.seconds("banana minutos") is None and when.seconds("zero minutos") is None


# --- companheiro ---


class FakeRoom:
    def __init__(self):
        self.did, self.is_locked, self.track = [], False, Track("Música", "Banda", True)

    def pause(self):
        self.did.append("pause")

    def resume(self):
        self.did.append("resume")

    def lock(self):
        self.did.append("lock")
        self.is_locked = True
        return True

    def locked(self):
        return self.is_locked

    def battery(self):
        return 80, True


class Rig:
    def __init__(self):
        self.now = dt.datetime(2026, 12, 22, 14, 10).timestamp()
        self.room, self.notices, self.flashed, self.spoken = FakeRoom(), [], [], []
        speaker = Speaker(lambda: None)
        speaker.say = self.spoken.append
        self.reminders = Reminders(clock=lambda: self.now)
        self.it = Companion(
            Config(),
            self.room,
            self.reminders,
            speaker,
            self.notices.append,
            self.flashed.append,
            now=lambda: self.now,
        )
        self.t = 0.0

    def go(self, seconds, seen):
        for _ in range(round(seconds / 0.3)):
            self.t += 0.3
            self.now += 0.3
            self.it.tick(self.t, seen, FAR)


def test_returning_waits_for_the_unlock_and_shows_what_was_missed():
    rig = Rig()
    rig.go(60, True)
    rig.it.remind("100", "", "tirar o pão")
    rig.go(130, False)
    assert rig.room.did == ["pause", "lock"]
    rig.notices.clear()
    rig.go(5, True)  # diante da tela de bloqueio
    assert rig.notices == [] and rig.room.did == ["pause", "lock"]
    rig.room.is_locked = False
    rig.go(1, True)
    assert rig.room.did[-1] == "resume" and [n.title for n in rig.notices] == ["tirar o pão"]


def test_only_what_airken_paused_is_resumed():
    rig = Rig()
    rig.it._config.presence.pause = False
    rig.go(60, True)
    rig.go(30, False)
    rig.go(3, True)
    assert rig.room.did == [] and rig.notices == []  # ausência curta: nem cumprimenta


def test_warning_disappears_when_the_person_comes_back():
    rig = Rig()
    rig.go(60, True)
    rig.go(110, False)
    assert rig.notices[-1].alert
    rig.go(2, True)
    assert Notice(seconds=0) in rig.notices and "lock" not in rig.room.did


def test_card_shows_the_day():
    rig = Rig()
    rig.it.timer(600)
    rig.it.remind("", "15h30", "ligar para a Ana")
    card = rig.it.card()
    assert (card.clock, card.date) == ("14:10", "terça, 22 de dezembro")
    assert [(r.text, r.detail) for r in card.rows] == [
        ("Timer", "10:00"),
        ("ligar para a Ana", "15:30"),
        ("Música", "Banda"),
        ("80%", "na tomada"),
    ]
    assert rig.spoken[0] == "Timer de 10 minutos"
    rig.go(601, True)
    assert rig.notices[-1].title == "O timer acabou"
    rig.it.time_left()
    assert rig.flashed[-1].startswith("Faltam 1 hora e 10")


def test_speaker_says_nothing_when_silenced():
    said = []
    speaker = Speaker(lambda: said.append)
    speaker.say("oi")
    speaker.hush()
    assert speaker._thread is None  # nem carregou a voz
    speaker.enabled = True
    speaker.say("oi")
    speaker.hush()
    speaker.close()
    assert said == ["oi", ""]
