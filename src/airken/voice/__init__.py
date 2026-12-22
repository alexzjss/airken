"""Voz: o airken pede, um processo do Flyboard ouve, entende e age. Tudo no próprio PC."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

__all__ = ["Voice", "find_flyboard"]

BRIDGE = Path(__file__).with_name("bridge.py")


def _python(root: Path) -> Path:
    if sys.platform == "win32":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def _is_flyboard(root: Path) -> bool:
    return (root / "flyboard" / "app" / "build.py").is_file()


def find_flyboard(configured: str = "") -> Path | None:
    """A pasta do Flyboard: a dos ajustes ou uma das óbvias. Prefere uma já instalada."""
    if configured:
        root = Path(configured).expanduser()
        return root if _is_flyboard(root) else None
    here, home = Path(__file__).resolve(), Path.home()
    parents = [*here.parents[3:5], home, home / "Desktop", home / "Documents", home / "Downloads"]
    parents += [home / "Documents" / "GitHub", home / "source" / "repos", home / "GitHub"]
    names = ("flyboard", "flyboard-main")
    found = [p / n for p in parents for n in names if _is_flyboard(p / n)]
    found += [root / "flyboard-main" for root in found if _is_flyboard(root / "flyboard-main")]
    return next((root for root in found if _python(root).exists()), found[0] if found else None)


class Voice:
    """``on_event`` recebe cada mensagem da ponte, na thread de leitura."""

    def __init__(self, on_event: Callable[[dict], None]) -> None:
        self._on_event = on_event
        self._process: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self.ready = False  # carregado e com fala
        self.error = ""

    def start(self, configured: str = "") -> bool:
        """Falso, com ``error`` preenchido, se não há Flyboard utilizável."""
        if self._process is not None:
            return True
        root = find_flyboard(configured)
        if root is None:
            self.error = "Não encontrei a pasta do Flyboard. Baixe-o ao lado da pasta do airken."
            return False
        python = _python(root)
        if not python.exists():
            self.error = "O Flyboard ainda não foi instalado: rode scripts\\install_windows.ps1."
            return False
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        try:
            self._process = subprocess.Popen(
                [str(python), str(BRIDGE), str(root)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                encoding="utf-8",
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            self.error = f"Não foi possível iniciar o Flyboard: {error}"
            return False
        self.error = ""
        threading.Thread(
            target=self._read, args=(self._process,), name="airken-voice", daemon=True
        ).start()
        return True

    @property
    def running(self) -> bool:
        return self._process is not None

    def listen(self, mode: str = "command") -> None:
        self._send(do="listen", mode=mode)

    def stop_listening(self, discard: bool = False) -> None:
        self._send(do="stop", discard=discard)

    def run(self, text: str, mode: str = "command") -> None:
        self._send(do="run", text=text, mode=mode)

    def answer(self, number: int, yes: bool) -> None:
        self._send(do="answer", id=number, yes=yes)

    def cancel(self) -> None:
        self._send(do="cancel")

    def close(self) -> None:
        process, self._process, self.ready = self._process, None, False
        if process is None:
            return
        self._send_to(process, do="quit")
        try:
            process.stdin.close()
        except OSError:
            pass
        # Ele precisa derrubar o servidor do modelo antes de sair; o airken não espera por isso
        threading.Thread(target=_finish, args=(process,), name="airken-voice-end").start()

    def _send(self, **data) -> None:
        if (process := self._process) is not None:
            self._send_to(process, **data)

    def _send_to(self, process: subprocess.Popen, **data) -> None:
        with self._lock:
            try:
                process.stdin.write(json.dumps(data, ensure_ascii=False) + "\n")
                process.stdin.flush()
            except (OSError, ValueError):
                log.debug("A ponte de voz já fechou")

    def _read(self, process: subprocess.Popen) -> None:
        for line in process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if process is not self._process:
                return
            if event.get("ev") == "ready":
                self.ready = bool(event.get("speech"))
            self._emit(event)
        if process is self._process:
            self._process, self.ready = None, False
            self._emit({"ev": "closed"})

    def _emit(self, event: dict) -> None:
        try:
            self._on_event(event)
        except Exception:
            log.exception("Falha ao tratar um evento da voz")


def _finish(process: subprocess.Popen) -> None:
    try:
        process.wait(timeout=6)
    except subprocess.TimeoutExpired:
        process.kill()
