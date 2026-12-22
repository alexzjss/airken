"""Ler uma pasta para o álbum e pôr os arquivos onde a pessoa os jogou.

Nada é sobrescrito nem apagado de vez: nome repetido ganha um número, e a Lixeira é a do Windows.
"""

from __future__ import annotations

import logging
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from airken.offers import UNFINISHED
from airken.stage.album import Folder

log = logging.getLogger(__name__)

MOST = 300
SPARE = ("Depois", "Guardar")  # criadas só quando algo é jogado nelas


def read(folder: Path) -> Folder:
    """Os arquivos, do mais novo ao mais velho, e as duas subpastas usadas por último."""
    files, inside = [], []
    for entry in folder.iterdir():
        name = entry.name
        if name.startswith((".", "~$")) or name.lower() == "desktop.ini":
            continue
        try:
            changed = entry.stat().st_mtime
            if entry.is_dir():
                inside.append((changed, entry))
            elif entry.suffix.lower() not in UNFINISHED:
                files.append((changed, entry))
        except OSError:
            continue  # sumiu ou não se deixa ler
    recent = [path for _, path in sorted(inside, key=lambda item: -item[0])[:2]]
    recent += [folder / name for name in SPARE if folder / name not in recent][: 2 - len(recent)]
    left, right = ((path.name, str(path)) for path in recent)
    ordered = [str(path) for _, path in sorted(files, key=lambda item: -item[0])[:MOST]]
    return Folder(folder.name or str(folder), tuple(ordered), left, right)


def move(path: Path, folder: Path) -> Path | None:
    """Para onde foi; ``None`` se o arquivo não pôde sair do lugar."""
    try:
        folder.mkdir(exist_ok=True)
        place, n = folder / path.name, 2
        while place.exists():
            place, n = folder / f"{path.stem} ({n}){path.suffix}", n + 1
        shutil.move(path, place)
        return place
    except OSError:
        log.warning("Arquivo não pôde ser movido", exc_info=True)
        return None


def apply(
    plan: Sequence[tuple[str, str]], recycle: Callable[[list[str]], bool]
) -> tuple[list[tuple[Path, Path]], int, int]:
    """O que mudou de pasta (de, para), quantos foram à Lixeira e quantos falharam."""
    moved, binned = [], [path for path, folder in plan if not folder]
    failed = 0
    for source, folder in plan:
        if folder:
            place = move(Path(source), Path(folder))
            if place is None:
                failed += 1
            else:
                moved.append((Path(source), place))
    if binned and not recycle(binned):
        failed += sum(Path(path).exists() for path in binned)
        binned = [path for path in binned if not Path(path).exists()]
    return moved, len(binned), failed


def put_back(moved: Sequence[tuple[Path, Path]]) -> int:
    """Desfaz ``apply``; quantos voltaram."""
    done = 0
    for before, now in reversed(moved):
        if before.exists() or not now.exists():
            continue
        try:
            shutil.move(now, before)
            done += 1
        except OSError:
            log.warning("Arquivo não pôde voltar", exc_info=True)
    return done


def recycle(paths: list[str]) -> bool:
    """Lixeira do Windows. Falso se algo ficou para trás ou a pessoa cancelou."""
    if sys.platform != "win32":
        return False
    from airken.desktop._shell import recycle as send

    return send(paths)
