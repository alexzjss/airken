"""A bandeja: o que foi pego, chegou do celular ou foi escaneado. Só na memória."""

from __future__ import annotations

import itertools
import re
import threading
from dataclasses import dataclass, replace
from pathlib import Path

from airken.types import Option

MOST = 12
LONGEST = 1_000_000  # caracteres
_LINK = re.compile(r"https?://\S+", re.I)
_BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_RESERVED = re.compile(r"(?:con|prn|aux|nul|com\d|lpt\d)(?:\..*)?", re.I)
GLYPHS = {"text": "text", "link": "link", "image": "image", "files": "file"}


@dataclass(frozen=True, slots=True)
class Item:
    kind: str  # text, link, image ou files
    label: str
    text: str = ""
    html: str = ""
    image: bytes = b""  # PNG
    paths: tuple[str, ...] = ()
    id: int = 0


def text_item(text: str, html: str = "") -> Item | None:
    text = text[:LONGEST]
    label = re.sub(r"\s+", " ", text).strip()
    if not label:
        return None
    kind = "link" if _LINK.fullmatch(label) else "text"
    label = re.sub(r"^https?://(?:www\.)?", "", label, flags=re.I) if kind == "link" else label
    return Item(kind, label[:80], text, html[:LONGEST])


def files_item(paths: list[str]) -> Item | None:
    if not paths:
        return None
    first = Path(paths[0].replace("\\", "/")).name or paths[0]
    label = first if len(paths) == 1 else f"{first} e mais {len(paths) - 1}"
    return Item("files", label[:80], paths=tuple(paths))


def image_item(png: bytes, label: str = "Imagem") -> Item:
    return Item("image", label, image=png)


class Tray:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._items: tuple[Item, ...] = ()

    @property
    def items(self) -> tuple[Item, ...]:
        """Do mais novo ao mais velho."""
        return self._items

    def add(self, item: Item) -> Item:
        """Pegar de novo a mesma coisa só a traz para a frente."""
        with self._lock:
            item = replace(item, id=next(self._ids))
            rest = [i for i in self._items if replace(i, id=item.id) != item]
            self._items = (item, *rest)[:MOST]
            return item

    def get(self, number: int) -> Item | None:
        return next((item for item in self._items if item.id == number), None)

    def clear(self) -> None:
        with self._lock:
            self._items = ()

    def options(self) -> tuple[Option, ...]:
        """Para a grade do palco; imagens pedem miniatura com ``window`` negativo."""
        return tuple(
            Option(
                f"tray:{item.id}",
                item.label,
                GLYPHS[item.kind],
                window=-item.id if item.kind == "image" else 0,
            )
            for item in self._items
        )


def safe_name(name: str) -> str:
    """Nome de arquivo sem pasta nem nada que o Windows recuse ou interprete."""
    name = _BAD.sub(" ", name.replace("\\", "/").rsplit("/", 1)[-1])
    name = re.sub(r"\s+", " ", name).strip(" .")
    if _RESERVED.fullmatch(name):
        name = f"_{name}"
    stem, dot, end = name.rpartition(".")
    if dot and stem and len(end) <= 10:
        return f"{stem[:100].rstrip(' .')}.{end}"
    return name[:100].rstrip(" .") or "arquivo"


def free_path(folder: Path, name: str) -> Path:
    """Nunca sobrescreve: ``foto.jpg``, ``foto (2).jpg``…"""
    path = folder / safe_name(name)
    for n in itertools.count(2):
        if not path.exists():
            return path
        base = folder / safe_name(name)
        path = base.with_name(f"{base.stem} ({n}){base.suffix}")
    raise AssertionError
