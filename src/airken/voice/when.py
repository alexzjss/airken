"""Durações e horas faladas: "uma hora e meia", "15h30", "às três da tarde"."""

from __future__ import annotations

import datetime as dt
import re

from airken.voice.commands import number, plain

_N = r"(?:\d{1,3}|[a-z]+(?: e (?:um|uma|dois|duas|tres|quatro|cinco|seis|sete|oito|nove))?)"
DURATION = (
    rf"(?:meia hora|(?:{_N} horas?)(?: e (?:meia|{_N}(?: minutos?)?))?"
    rf"|{_N} minutos?(?: e (?:meio|{_N}(?: segundos?)?))?|{_N} segundos?)"
)
CLOCK = (
    rf"(?:\d{{1,2}}h\d{{2}}|\d{{1,2}} ?h(?:oras?)?|meio dia(?: e meia)?|meia noite(?: e meia)?"
    rf"|{_N}(?: horas?)?(?: e (?:meia|{_N}))?)(?: (?:da|de) (?:manha|tarde|noite|madrugada))?"
)
_UNITS = {"hora": 3600, "minuto": 60, "segundo": 1}


def seconds(said: str) -> int | None:
    """``said`` já sem acentos."""
    if said == "meia hora":
        return 1800
    match = re.fullmatch(rf"({_N}) (hora|minuto|segundo)s?(?: e (.+))?", said)
    if not match or not (count := number(match[1])):
        return None
    unit = _UNITS[match[2]]
    total = count * unit
    if rest := match[3]:
        if rest in ("meia", "meio"):
            return total + unit // 2
        rest = re.sub(r" (?:minutos?|segundos?)$", "", rest)
        if (more := number(rest)) is None or unit == 1:
            return None
        total += more * unit // 60
    return total


def next_time(said: str, now: dt.datetime) -> dt.datetime | None:
    """A próxima vez que o relógio marca essa hora. Sem dizer o período, vale a mais próxima."""
    said, _, period = said.partition(" da ") if " da " in said else said.partition(" de ")
    if match := re.fullmatch(r"(\d{1,2})h(\d{2})", said):
        hour, minute = int(match[1]), int(match[2])
    elif match := re.fullmatch(r"(meio dia|meia noite)( e meia)?", said):
        hour, minute = 12 if match[1] == "meio dia" else 0, 30 if match[2] else 0
        period = "exato"
    else:
        said = re.sub(r" ?h(?:oras?)?\b", "", said)
        head, _, tail = said.partition(" e ")
        if (whole := number(said)) is not None and whole <= 23:
            hour, minute = whole, 0  # "vinte e duas"
        else:
            found, more = number(head), 30 if tail == "meia" else number(tail) if tail else 0
            if found is None or more is None:
                return None
            hour, minute = found, more
    if period in ("tarde", "noite") and hour < 12:
        hour += 12
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    options = [hour] if period or hour > 12 or hour == 0 else [hour, (hour + 12) % 24]
    times = [now.replace(hour=h, minute=minute, second=0, microsecond=0) for h in options]
    return min(t if t > now else t + dt.timedelta(days=1) for t in times)


def spoken(total: float) -> str:
    """``5400`` → ``1 hora e 30 minutos``."""
    total = max(round(total), 0)
    if total >= 600:
        total = round(total / 60) * 60
    parts = []
    for name, size in _UNITS.items():
        count, total = divmod(total, size)
        if count:
            parts.append(f"{count} {name}{'s' if count > 1 else ''}")
    return " e ".join(parts[:2]) or "0 segundos"


def split_reminder(text: str) -> tuple[str, str, str]:
    """``(o que lembrar, duração, hora)`` do que vem depois de "me lembra"; hora ou duração vazia.

    As palavras voltam como foram ditas, com acentos.
    """
    text = re.sub(r"(\d{1,2})\s*[:hH]\s*(\d{2})\b", r"\1h\2", text)
    words = [(word, plain(word)) for word in text.split()]
    words = [(word, flat) for word, flat in words if flat]
    said = " ".join(flat for _, flat in words)
    for kind, pattern in (
        ("in", rf"(?:em|daqui a|daqui|dentro de) ({DURATION})"),
        ("at", rf"(?:as|a|ao|pelas) ({CLOCK})"),
    ):
        for shape in (rf"(?:{pattern}) (?:de |que |para |pra )?(?P<what>.+)",
                      rf"(?:de |que |para |pra )?(?P<what>.+?) {pattern}"):  # fmt: skip
            match = re.fullmatch(shape, said)
            if not match:
                continue
            value = next(g for i, g in enumerate(match.groups(), 1) if i != _index(match) and g)
            valid = seconds(value) if kind == "in" else next_time(value, dt.datetime.now())
            if not valid:
                continue
            first = said[: match.start("what")].count(" ")
            count = match["what"].count(" ") + 1
            what = " ".join(word for word, _ in words[first : first + count]).strip(" .,!?")
            return what, value if kind == "in" else "", value if kind == "at" else ""
    return "", "", ""


def _index(match: re.Match) -> int:
    return match.re.groupindex["what"]
