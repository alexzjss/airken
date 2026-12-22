"""Descobre o que está em primeiro plano, poucas vezes por segundo e em thread própria.

Privacidade: só se leem o nome do programa, a classe e o tamanho da janela, e o tipo e o estado
do elemento em foco. Títulos, textos, valores e endereços nunca são pedidos ao Windows; por isso
uma apresentação em tela cheia dentro do navegador é vista como vídeo.

Diagnóstico: ``python -m airken.context.watcher``.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from collections.abc import Callable
from typing import NamedTuple, Protocol

from airken.types import Context, Scene

log = logging.getLogger(__name__)

EVERY = 0.25  # s

BROWSERS = frozenset(
    f"{name}.exe"
    for name in (
        "chrome chromium msedge firefox zen brave opera opera_gx vivaldi arc librewolf waterfox "
        "floorp thorium iexplore duckduckgo comet"
    ).split()
)
PLAYERS = frozenset(
    f"{name}.exe"
    for name in (
        "vlc mpv mpvnet mpc-hc mpc-hc64 mpc-be mpc-be64 potplayer potplayermini potplayermini64 "
        "wmplayer microsoft.media.player video.ui netflix stremio stremio-shell-ng "
        "stremio-runtime plex plexhtpc kodi smplayer kmplayer kmplayer64 gom jellyfinmediaplayer "
        "disneyplus primevideo hbomax"
    ).split()
)
PHOTOS = frozenset(
    f"{name}.exe"
    for name in (
        "photos microsoft.photos photoviewer dllhost i_view32 i_view64 imageglass xnview xnviewmp "
        "honeyview nomacs jpegview faststone fsviewer picasaphotoviewer qview"
    ).split()
    if name != "dllhost"  # o visualizador antigo do Windows divide o processo com outras coisas
)
OFFICE = frozenset({"soffice.exe", "soffice.bin"})
SLIDESHOW_CLASS = "screenclass"  # PowerPoint apresentando
FRAME_CLASS = "ApplicationFrameWindow"
FRAME_HOST = "applicationframehost.exe"
DIALOG_CLASS = "#32770"  # mensagens, confirmações, abrir e salvar
SHELL_CLASSES = frozenset({"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"})

EDIT, COMBOBOX, DOCUMENT, BUTTON = 50004, 50003, 50030, 50000
FIELDS = {EDIT: "edit", COMBOBOX: "edit", BUTTON: "button"}


class Front(NamedTuple):
    """A janela em primeiro plano."""

    hwnd: int
    exe: str = ""
    class_name: str = ""
    fullscreen: bool = False
    own: bool = False


class Focus(NamedTuple):
    """O elemento com o foco do teclado, segundo a UIA."""

    kind: int
    enabled: bool = True
    password: bool = False
    has_text: bool = False
    has_value: bool = False
    read_only: bool = True


def classify(front: Front) -> Scene:
    exe = front.exe.lower()
    if front.class_name in SHELL_CLASSES:
        return Scene.GENERAL
    # O LibreOffice não dá classe própria à apresentação; tela cheia é o melhor sinal
    if front.class_name.lower() == SLIDESHOW_CLASS or (exe in OFFICE and front.fullscreen):
        return Scene.SLIDES
    if front.fullscreen and (exe in BROWSERS or exe in PLAYERS or exe == FRAME_HOST):
        return Scene.VIDEO
    if exe in PHOTOS:
        return Scene.PHOTOS
    return Scene.BROWSER if exe in BROWSERS else Scene.GENERAL


def is_editable(focus: Focus) -> bool | None:
    """``None`` quando a UIA não basta para decidir (o Word não declara "somente leitura")."""
    if not focus.enabled or focus.password:  # ninguém dita uma senha
        return False
    if focus.kind == EDIT:
        return not (focus.has_value and focus.read_only)
    if focus.kind == DOCUMENT:
        return not focus.read_only if focus.has_value else None
    if focus.kind == COMBOBOX:  # caixa de busca com sugestões; sem texto, é só uma lista
        return focus.has_text and focus.has_value and not focus.read_only
    return None


class Probe(Protocol):
    kind: int  # tipo do elemento em foco na última leitura de ``editing``; 0 = não se sabe
    secret: bool  # na última leitura de ``editing``, o foco era um campo de senha

    def front(self) -> Front | None: ...

    def editing(self, hwnd: int) -> bool: ...

    def close(self) -> None: ...


class ContextWatcher:
    def __init__(self, make_probe: Callable[[], Probe], every: float = EVERY) -> None:
        self._make_probe = make_probe
        self._every = every
        self._latest = Context()  # imutável; a troca de referência é atômica
        self._hwnd = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="airken-context", daemon=True)
        self._thread.start()

    def latest(self) -> Context:
        return self._latest

    def close(self) -> None:
        self._stop.set()
        if self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)

    def _run(self) -> None:
        try:
            probe = self._make_probe()
        except Exception:
            log.warning("Contexto indisponível", exc_info=True)
            return
        warned = False
        try:
            while not self._stop.is_set():
                try:
                    self._look(probe)
                except Exception:
                    if not warned:
                        log.exception("Falha ao ler o contexto")
                    warned = True
                    self._latest = Context()
                self._stop.wait(self._every)
        finally:
            probe.close()

    def _look(self, probe: Probe) -> None:
        front = probe.front()
        # Entre duas janelas não há nenhuma em foco, e o painel do airken não é o app em uso
        if front is None or front.own:
            return
        scene = classify(front)
        # A cena sai antes: descobrir o foco pode esperar pelo outro programa
        same, last = front.hwnd == self._hwnd, self._latest
        dialog = front.class_name == DIALOG_CLASS
        old = (last.editing, last.secret, last.field) if same else (False, False, "")
        self._latest = Context(scene, *old, dialog)
        self._hwnd = front.hwnd
        editing = probe.editing(front.hwnd)
        field = FIELDS.get(probe.kind, "")
        self._latest = Context(scene, editing, probe.secret, field, dialog)


def create_context_watcher() -> ContextWatcher | None:
    """``None`` fora do Windows ou se algo faltar; nunca levanta exceção."""
    if sys.platform != "win32":
        return None
    try:
        from airken.context._win32 import Win32Probe

        return ContextWatcher(Win32Probe)
    except Exception:
        log.warning("Contexto indisponível", exc_info=True)
        return None


def main(seconds: float = 20.0) -> None:
    from airken.context.mapper import ContextMapper
    from airken.desktop import set_dpi_awareness

    set_dpi_awareness()
    watcher = create_context_watcher()
    if watcher is None:
        print("O contexto só funciona no Windows.")
        return
    print(f"Troque de programa durante {seconds:.0f} s…")
    mapper, last, end = ContextMapper(), None, time.perf_counter() + seconds
    try:
        while time.perf_counter() < end:
            if (now := watcher.latest()) != last:
                last = now
                print(f"{now.scene.value:8} editando={now.editing}  {mapper.hint(now)}", flush=True)
            time.sleep(0.1)
    finally:
        watcher.close()


if __name__ == "__main__":
    main()
