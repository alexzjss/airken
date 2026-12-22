"""Teclado no ar: as teclas, a mira pegajosa e o que cada uma manda ao Windows.

A janela onde se escreve continua com o foco: o teclado é só um desenho, e cada tecla sai como
digitação comum. Nada do que se digita é guardado; num campo de senha nem aparece na tela.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from airken.stage import hop
from airken.types import Option, Target
from airken.words import suggest

STICK = 0.22  # quanto da tecla o cursor precisa passar da borda para trocar
REACH = 0.05  # alturas de tela em volta do teclado que ainda valem
REPEAT_AFTER, REPEAT_EVERY = 0.45, 0.08  # s; apagar segurando
WIDTH, ROW, GAP = 0.70, 0.072, 0.006  # frações da tela
LOW, HIGH = 0.955, 0.045  # onde o teclado encosta embaixo ou em cima
SUGGESTIONS = 4

ACCENTS = {"´": "\u0301", "`": "\u0300", "~": "\u0303", "^": "\u0302"}
_LETTERS = ("1234567890", "qwertyuiop", "asdfghjklç", "zxcvbnm")
_SYMBOLS = ("1234567890", "@#$%&*()-_", "+=/\\|<>[]{", "}\"':;!?")


@dataclass(frozen=True, slots=True)
class Key:
    id: str  # o próprio caractere, ou o nome de uma tecla especial
    wide: float = 1.0


def _rows(symbols: bool) -> tuple[tuple[Key, ...], ...]:
    a, b, c, d = _SYMBOLS if symbols else _LETTERS
    return (
        tuple(map(Key, a)),
        tuple(map(Key, b)),
        tuple(map(Key, c)),
        (Key("shift", 1.5), *map(Key, d), Key("back", 1.5)),
        (Key("layer", 1.3), *map(Key, "´~^"), Key("space", 2.9), Key(","), Key("."),
         Key("enter", 1.4)),
    )  # fmt: skip


LABELS = {"shift": "Maiúscula", "back": "Apagar", "space": "espaço", "enter": "Enter"}
GLYPHS = {"shift": "shift", "back": "backspace", "enter": "enter"}


class AirKeyboard:
    def __init__(self, top: bool = False, secret: bool = False) -> None:
        self.top, self.secret = top, secret
        self.word = ""  # a palavra em curso, só para completar
        self.shift = self.caps = self.symbols = False
        self._down: tuple[int, float, float] | None = None  # tecla, início, última repetição
        self._lay()

    def keep_secret(self, secret: bool) -> None:
        self.secret, self.word = secret, ""
        self._lay()

    def _lay(self) -> None:
        rows = _rows(self.symbols)
        left = 0.5 - WIDTH / 2
        words = () if self.secret else suggest(self.word, SUGGESTIONS)
        height = ROW * (len(rows) + 1)
        top = HIGH if self.top else LOW - height
        options: list[Option] = []
        boxes: list[Target] = []
        share = WIDTH / SUGGESTIONS
        for index in range(SUGGESTIONS):
            word = words[index] if index < len(words) else ""
            options.append(Option(f"word:{word}" if word else "", word))
            boxes.append(self._cell(left + index * share, top, share, "word"))
        for number, row in enumerate(rows, 1):
            unit, x = WIDTH / sum(key.wide for key in row), left
            for key in row:
                options.append(self._option(key.id))
                boxes.append(self._cell(x, top + number * ROW, unit * key.wide, "key"))
                x += unit * key.wide
        self.options, self.boxes = tuple(options), tuple(boxes)

    @staticmethod
    def _cell(x: float, y: float, width: float, kind: str) -> Target:
        half = GAP / 2
        return Target(x + half * 0.6, y + half, x + width - half * 0.6, y + ROW - half, kind)

    def _option(self, key: str) -> Option:
        if key == "layer":
            return Option("layer", "ABC" if self.symbols else "!?#")
        if key == "shift":
            return Option("shift", "FIXA" if self.caps else LABELS[key], GLYPHS[key])
        if key in LABELS:
            return Option(key, LABELS[key], GLYPHS.get(key, ""))
        return Option(f"key:{key}", key.upper() if self.upper and key.isalpha() else key)

    @property
    def upper(self) -> bool:
        return self.shift or self.caps

    def aim(self, x: float, y: float, held: int, aspect: float) -> int:
        """A tecla mirada. A atual só é largada quando o cursor entra bem na vizinha."""
        if 0 <= held < len(self.boxes) and self.options[held].id:
            box = self.boxes[held]
            dx, dy = STICK * min(box.width, 0.07), STICK * box.height
            if box.x0 - dx <= x <= box.x1 + dx and box.y0 - dy <= y <= box.y1 + dy:
                return held
        first, last = self.boxes[0], self.boxes[-1]
        away_x = max(first.x0 - x, x - last.x1, 0.0) * aspect
        away_y = max(first.y0 - y, y - last.y1, 0.0)
        if max(away_x, away_y) > REACH:
            return -1
        found = hop.nearest(self.boxes, x, y, aspect)
        return found if self.options[found].id else -1

    def press(self, index: int, t: float) -> tuple[str, ...]:
        """O que mandar ao Windows, como ids de ação do ``Shell``."""
        if not 0 <= index < len(self.options) or not (key := self.options[index].id):
            return ()
        self._down = (index, t, t) if key == "back" else None
        sent = self._press(key)
        self._lay()
        return sent

    def _press(self, key: str) -> tuple[str, ...]:
        kind, _, value = key.partition(":")
        if kind == "word":
            old, self.word = self.word, ""
            self.shift = False
            return (f"retype:{len(old)}:{value} ",)
        if key == "shift":
            # De novo sem digitar nada: fica presa, como nos celulares
            self.shift, self.caps = not self.upper, self.shift and not self.caps
            return ()
        if key == "layer":
            self.symbols = not self.symbols
            return ()
        if key == "back":
            self.word = self.word[:-1]
            return ("key:back",)
        if key in ("space", "enter"):
            self.word = ""
            return ("key:enter",) if key == "enter" else ("text: ",)
        char = value.upper() if self.upper and value.isalpha() else value
        if char in ACCENTS and self.word:
            joined = unicodedata.normalize("NFC", self.word[-1] + ACCENTS[char])
            if len(joined) == 1:
                self.word = self.word[:-1] + joined
                return (f"retype:1:{joined}",)
        self.shift = False
        self.word = self.word + char if char.isalpha() else ""
        return (f"text:{char}",)

    def erase(self) -> tuple[str, ...]:
        sent = self._press("back")
        self._lay()
        return sent

    def next_field(self) -> None:
        """O teclado foi para outro campo: a palavra em curso ficou no anterior."""
        self.word = ""
        self._lay()

    def release(self) -> None:
        self._down = None

    def hold(self, t: float) -> tuple[str, ...]:
        if self._down is None:
            return ()
        index, since, last = self._down
        if t - since < REPEAT_AFTER or t - last < REPEAT_EVERY:
            return ()
        sent = self._press("back")
        self._lay()
        self._down = (index, since, t)
        return sent
