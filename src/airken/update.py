"""Versão nova: pergunta ao GitHub, baixa o instalador e o confere antes de abrir.

A única coisa que sai do PC é o pedido da página pública de versões; nada identifica a pessoa.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from airken import __version__

log = logging.getLogger(__name__)

LATEST = "https://api.github.com/repos/alexzjss/airken/releases/latest"
DOWNLOADS = "https://github.com/alexzjss/airken/releases/download/"
PAGE = "https://github.com/alexzjss/airken/releases/latest"
INSTALLER = "airken-instalador.exe"
FIRST, EVERY = 8.0, 12 * 3600.0  # s depois de abrir; s entre perguntas
TIMEOUT = 15.0
MAX_SIZE = 1024**3
MAX_NOTES = 4000


class UpdateError(Exception):
    """A mensagem é em português e pronta para mostrar."""


@dataclass(frozen=True, slots=True)
class Release:
    version: str
    notes: str = ""
    url: str = ""  # do instalador; vazio = só a página
    sha256: str = ""


def _numbers(version: str) -> tuple[int, ...]:
    if not re.fullmatch(r"v?\d+(\.\d+){1,3}", version):
        return ()
    return tuple(int(part) for part in version.lstrip("v").split("."))


def newer(version: str, than: str = __version__) -> bool:
    return _numbers(version) > _numbers(than)


def read(data: object) -> Release | None:
    """Lê a resposta do GitHub; nulo se ela não tiver a forma esperada."""
    if not isinstance(data, dict) or not isinstance(tag := data.get("tag_name"), str):
        return None
    if not _numbers(tag):
        return None
    notes = data.get("body") if isinstance(data.get("body"), str) else ""
    url = digest = ""
    for asset in data.get("assets") or ():
        if isinstance(asset, dict) and asset.get("name") == INSTALLER:
            url, digest = str(asset.get("browser_download_url")), str(asset.get("digest"))
    found = re.fullmatch(r"sha256:([0-9a-f]{64})", digest)
    if not found or not url.startswith(DOWNLOADS):  # sem ter como conferir, não se instala
        url, found = "", None
    return Release(tag.lstrip("v"), notes.strip()[:MAX_NOTES], url, found[1] if found else "")


def fetch() -> Release | None:
    request = urllib.request.Request(LATEST, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return read(json.loads(response.read(2**20)))


def download(release: Release, folder: Path, progress: Callable[[float], None]) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target, part = folder / INSTALLER, folder / f"{INSTALLER}.part"
    digest, received = hashlib.sha256(), 0
    try:
        with urllib.request.urlopen(release.url, timeout=TIMEOUT) as response, part.open("wb") as f:
            total = int(response.headers.get("Content-Length") or 0)
            while chunk := response.read1(1 << 18):
                f.write(chunk)
                digest.update(chunk)
                received += len(chunk)
                if received > MAX_SIZE:
                    raise UpdateError("O instalador veio grande demais.")
                if total:
                    progress(min(received / total, 1.0))
        if digest.hexdigest() != release.sha256:
            raise UpdateError("O instalador chegou diferente do publicado. Tente de novo.")
        part.replace(target)
    except OSError as error:
        raise UpdateError(f"Não foi possível baixar a versão nova: {error}") from error
    finally:
        part.unlink(missing_ok=True)
    return target


def source_folder() -> Path | None:
    """A pasta do projeto, quando o airken roda direto dela."""
    root = Path(__file__).resolve().parents[2]
    return root if (root / "atualizar.bat").is_file() and (root / ".git").exists() else None


def way() -> str:
    """Como esta cópia se atualiza: pelo instalador, pela pasta do Git ou só pela página."""
    if sys.platform != "win32":
        return "page"
    if getattr(sys, "frozen", False):
        return "installer"
    return "source" if source_folder() else "page"


def launch(command: list[str], folder: Path | None = None, console: bool = False) -> None:
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE" if console else "DETACHED_PROCESS", 0)
    subprocess.Popen(command, cwd=folder, creationflags=flags, close_fds=True)


class Updater:
    """``on_found`` e ``on_done`` são chamados fora da thread da interface."""

    def __init__(
        self,
        folder: Path,
        on_found: Callable[[Release], None],
        on_progress: Callable[[str], None] = lambda text: None,
        on_done: Callable[[str], None] = lambda error: None,
    ) -> None:
        self._folder = folder
        self._on_found, self._on_progress, self._on_done = on_found, on_progress, on_done
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._working = False
        self.release: Release | None = None

    def set_enabled(self, enabled: bool) -> None:
        if enabled and self._thread is None:
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(self._stop,), name="airken-update", daemon=True
            )
            self._thread.start()
        elif not enabled and self._thread is not None:
            self._stop.set()
            self._thread = None

    def close(self) -> None:
        self.set_enabled(False)

    def check(self) -> Release | None:
        """Levanta ``OSError`` ou ``ValueError`` se o GitHub não respondeu direito."""
        found = fetch()
        if found is None or not newer(found.version):
            return None
        self.release = found
        self._on_found(found)
        return found

    def _run(self, stop: threading.Event) -> None:
        wait = FIRST
        while not stop.wait(wait):
            wait = EVERY
            try:
                if self.check():
                    return
            except (OSError, ValueError):  # sem internet não é problema de ninguém
                log.info("Não deu para procurar versão nova", exc_info=True)

    def install(self) -> None:
        """Baixa e abre o instalador; ``on_done("")`` quer dizer: agora feche o airken."""
        if self._working or self.release is None:
            return
        self._working = True
        threading.Thread(target=self._install, name="airken-install", daemon=True).start()

    def _install(self) -> None:
        error = ""
        try:
            if way() == "source":
                folder = source_folder()
                launch(["cmd", "/c", str(folder / "atualizar.bat"), "abrir"], folder, console=True)
            elif way() == "installer" and self.release.url:
                path = download(
                    self.release,
                    self._folder,
                    lambda done: self._on_progress(f"Baixando a versão nova… {done:.0%}"),
                )
                launch([str(path), "/SILENT", "/CLOSEAPPLICATIONS"])
            else:
                error = "page"
        except UpdateError as problem:
            error = str(problem)
        except OSError as problem:
            error = f"Não foi possível abrir o instalador: {problem}"
        self._working = False
        self._on_done(error)
