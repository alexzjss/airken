"""Gravação de sessões de uso, para reproduzir no motor os movimentos reais de quem usa.

O arquivo é JSONL comprimido com gzip (``airken-AAAAMMDD-HHMMSS.jsonl.gz``): um cabeçalho
versionado, uma linha por quadro, leituras de rosto/corpo, marcas ("aqui deu errado") e
eventos.

Privacidade: o arquivo tem só números sobre mãos, rosto e corpo, o estado do motor, os
comandos e a configuração. Não grava imagens, texto digitado ou lido na tela, nomes de
janelas, IP, endereço (URL) nem token; ``capture.host`` é removido. O único texto livre é
a ``note`` de ``mark``, que quem chama deve preencher só com o que o próprio usuário
escreveu.

A escrita acontece em outra thread, para o disco nunca atrasar o cursor, e é descarregada
a cada segundo: se o programa cair, o arquivo continua legível até a última descarga.
"""

from __future__ import annotations

import gzip
import json
import logging
import platform
import queue
import re
import threading
import time
import zlib
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from enum import Enum
from functools import cache
from importlib import metadata
from pathlib import Path
from typing import get_args, get_type_hints

import numpy as np

from airken.config import Config, data_dir
from airken.types import BodyFrame, Command, EngineState, Face, Hand, HandFrame, Mode

log = logging.getLogger(__name__)

FORMAT = 1
MAX_SECONDS = 600.0  # uma gravação esquecida não pode encher o disco
FLUSH_SECONDS = 1.0
QUEUE_LIMIT = 3600  # 1 min a 60 Hz; além disso o disco travou e é melhor descartar

_COMMANDS = {cls.__name__: cls for cls in get_args(Command)}
_PRIVATE_KEYS = {"host", "url", "token", "ip", "address", "title", "window"}
_PRIVATE_TEXT = re.compile(r"https?://|\b\d{1,3}(\.\d{1,3}){3}\b")


@dataclass(frozen=True, slots=True)
class RecordedFrame:
    hands: HandFrame
    state: EngineState
    commands: tuple[Command, ...] = ()
    enabled: bool = True
    body: BodyFrame | None = None  # só no quadro em que chegou uma leitura nova


@dataclass(frozen=True, slots=True)
class Mark:
    t: float  # mesma base de tempo de HandFrame.t
    note: str = ""
    index: int = 0  # quantos quadros vieram antes


@dataclass(frozen=True, slots=True)
class Event:
    t: float
    kind: str
    data: dict = field(default_factory=dict)
    index: int = 0


@dataclass(slots=True)
class Session:
    header: dict
    frames: list[RecordedFrame] = field(default_factory=list)
    marks: list[Mark] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    end: dict | None = None  # None: a gravação não terminou direito

    def config(self) -> Config:
        """A configuração em uso no começo da gravação, com o perfil da mão."""
        config = Config()
        saved = self.header.get("config", {})
        for section in fields(config):
            target = getattr(config, section.name)
            for name, value in saved.get(section.name, {}).items():
                default = getattr(target, name, None)
                if isinstance(default, float) and type(value) is int:
                    value = float(value)
                if default is not None and type(value) is type(default):
                    setattr(target, name, value)
        return config


class SessionRecorder:
    def __init__(self, directory: Path | None = None) -> None:
        self._directory = directory
        self._lock = threading.Lock()
        self._queue: queue.Queue | None = None
        self._thread: threading.Thread | None = None
        self._path: Path | None = None
        self._active = False
        self._started = self._ended = 0.0
        self._frames = 0
        self._dropped = 0
        self._last_t: float | None = None
        self._body_t: float | None = None
        self.max_seconds = MAX_SECONDS
        self.limit_reached = False  # parou sozinha por tempo

    @property
    def active(self) -> bool:
        return self._active

    @property
    def seconds(self) -> float:
        if not self._started:
            return 0.0
        return (time.perf_counter() if self._active else self._ended) - self._started

    @property
    def frames(self) -> int:
        return self._frames

    def start(self, config: Config, meta: dict) -> Path:
        self.stop()
        directory = self._directory or data_dir() / "sessions"
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = directory / f"airken-{stamp}.jsonl.gz"
        number = 2
        while path.exists():
            path = directory / f"airken-{stamp}-{number}.jsonl.gz"
            number += 1
        header = {
            "k": "header",
            "format": FORMAT,
            "app": _version(),
            "started": datetime.now().isoformat(timespec="seconds"),
            "platform": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
            "config": _scrub(asdict(config)),
            "meta": _scrub(meta),
        }
        file = gzip.open(path, "wb", compresslevel=6)
        file.write(_line(header))
        file.flush(zlib.Z_SYNC_FLUSH)
        with self._lock:
            self._path = path
            self._frames = self._dropped = 0
            self._last_t = self._body_t = None
            self.limit_reached = False
            self._queue = queue.Queue(QUEUE_LIMIT)
            self._started = time.perf_counter()
            self._active = True
        self._thread = threading.Thread(
            target=self._write, args=(file, self._queue), name="airken-session", daemon=True
        )
        self._thread.start()
        return path

    def record(
        self,
        hands: HandFrame,
        state: EngineState,
        commands: tuple[Command, ...],
        enabled: bool,
        body: BodyFrame | None = None,
    ) -> None:
        """Só enfileira; a serialização e o disco ficam com a outra thread.

        ``body`` pode repetir a última leitura: ela só é gravada quando o ``t`` muda.
        """
        with self._lock:
            if not self._active:
                return
            if time.perf_counter() - self._started >= self.max_seconds:
                self.limit_reached = True
                self._finish()
                return
            if body is not None and body.t == self._body_t:
                body = None
            if self._put(("f", hands, state, tuple(commands), bool(enabled), body)):
                self._frames += 1
                self._last_t = hands.t
                if body is not None:
                    self._body_t = body.t

    def mark(self, note: str = "") -> None:
        with self._lock:
            if self._active:
                self._put(("mark", self._now(), str(note)))

    def event(self, kind: str, data: dict) -> None:
        with self._lock:
            if self._active:
                self._put(("event", self._now(), str(kind), _scrub(data)))

    def stop(self) -> Path | None:
        """Fecha o arquivo e devolve o caminho; None se não havia gravação."""
        with self._lock:
            if self._active:
                self._finish()
            thread, self._thread = self._thread, None
        if thread is None:
            return None
        thread.join(timeout=10)
        return self._path

    # --- interno ---

    def _now(self) -> float:
        # O tempo do último quadro ancora a marca mesmo que a base de tempo não seja a do PC.
        return time.perf_counter() if self._last_t is None else self._last_t

    def _put(self, item: tuple) -> bool:
        try:
            self._queue.put_nowait(item)
        except queue.Full:
            self._dropped += 1
            return False
        return True

    def _finish(self) -> None:
        """Com o lock tomado. O fim não pode se perder nem com a fila cheia."""
        self._active = False
        self._ended = time.perf_counter()
        end = {"k": "end", "frames": self._frames, "dropped": self._dropped}
        end["limit"] = self.limit_reached
        items = self._queue
        with items.mutex:
            items.queue.append(("end", end))
            items.not_empty.notify()

    def _write(self, file: gzip.GzipFile, items: queue.Queue) -> None:
        flushed = time.monotonic()
        try:
            with file:
                while True:
                    try:
                        item = items.get(timeout=FLUSH_SECONDS)
                    except queue.Empty:
                        item = None
                    if item is not None:
                        file.write(_line(_encode(item)))
                        if item[0] == "end":
                            return
                    if time.monotonic() - flushed >= FLUSH_SECONDS:
                        file.flush(zlib.Z_SYNC_FLUSH)
                        flushed = time.monotonic()
        except Exception:
            log.exception("Falha ao gravar a sessão")
            self._active = False
            self._ended = time.perf_counter()


def load_session(path: Path | str) -> Session:
    """Lê uma gravação, inclusive cortada no meio (o que veio depois do corte se perde)."""
    lines = _decompress(Path(path).read_bytes()).split(b"\n")
    session: Session | None = None
    for raw in lines[:-1]:  # o pedaço depois da última quebra está incompleto ou vazio
        try:
            data = json.loads(raw)
            kind = data["k"]
            if session is None:
                if kind != "header":
                    break
                if data["format"] > FORMAT:
                    raise ValueError("Gravação feita por uma versão mais nova do airken.")
                session = Session(header=data)
            elif kind == "f":
                session.frames.append(_decode_frame(data))
            elif kind == "mark":
                session.marks.append(Mark(data["t"], data["note"], len(session.frames)))
            elif kind == "event":
                session.events.append(
                    Event(data["t"], data["kind"], data["data"], len(session.frames))
                )
            elif kind == "end":
                session.end = data
        except (KeyError, TypeError, IndexError, json.JSONDecodeError):
            log.warning("Linha ilegível ignorada em %s", path)
    if session is None:
        raise ValueError(f"Não é uma gravação do airken: {path}")
    return session


def _decompress(blob: bytes) -> bytes:
    # Direto no zlib: o módulo gzip descarta o último pedaço de um arquivo truncado.
    decoder = zlib.decompressobj(wbits=31)
    out = []
    for start in range(0, len(blob), 4096):
        try:
            out.append(decoder.decompress(blob[start : start + 4096]))
        except zlib.error:
            break
    return b"".join(out)


def _version() -> str:
    try:
        return metadata.version("airken")
    except metadata.PackageNotFoundError:
        return "?"


def _scrub(value):
    """Tira endereços e tokens antes de irem para um arquivo que será compartilhado."""
    if isinstance(value, dict):
        return {str(k): _scrub(v) for k, v in value.items() if str(k).lower() not in _PRIVATE_KEYS}
    if isinstance(value, (list, tuple)):
        return [_scrub(v) for v in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = str(value)
    return "" if _PRIVATE_TEXT.search(text) else text


def _line(data: dict) -> bytes:
    return (json.dumps(data, separators=(",", ":"), ensure_ascii=False) + "\n").encode()


def _points(array: np.ndarray) -> list[float]:
    # float64 antes de arredondar: float32 voltaria com casas de lixo no JSON.
    return np.round(np.asarray(array, dtype=np.float64), 5).ravel().tolist()


def _value(value):
    if isinstance(value, Enum):
        return value.value
    return round(float(value), 5) if isinstance(value, float) else value


def _record_of(obj) -> dict:
    return {f.name: _value(getattr(obj, f.name)) for f in fields(obj)}


def _encode(item: tuple) -> dict:
    kind = item[0]
    if kind == "end":
        return item[1]
    if kind == "mark":
        return {"k": "mark", "t": item[1], "note": item[2]}
    if kind == "event":
        return {"k": "event", "t": item[1], "kind": item[2], "data": item[3]}
    _, hands, state, commands, enabled, body = item
    cursor = None if state.cursor is None else [round(float(v), 5) for v in state.cursor]
    line = {
        "k": "f",
        "f": [hands.seq, round(hands.t, 6), round(hands.aspect, 5), round(hands.t_done, 6)],
        "h": [
            [h.side, round(float(h.score), 3), _points(h.points), _points(h.world)]
            for h in hands.hands
        ],
        "s": [
            state.mode.value,
            cursor,
            _value(float(state.progress)),
            _value(float(state.pinch)),
            int(state.step),
        ],
        "c": [[type(c).__name__, _record_of(c)] for c in commands],
        "e": int(enabled),
    }
    if body is not None:
        line["b"] = [
            round(body.t, 6),
            round(body.aspect, 5),
            None if body.face is None else _record_of(body.face),
            None if body.pose is None else _points(body.pose),
        ]
    return line


@cache
def _enum_fields(cls) -> dict[str, type[Enum]]:
    """Campos cujo tipo é um Enum, opcional ou não: o JSON guarda só o valor."""
    found = {}
    for name, hint in get_type_hints(cls).items():
        for kind in (hint, *get_args(hint)):
            if isinstance(kind, type) and issubclass(kind, Enum):
                found[name] = kind
    return found


def _decode_command(name: str, values: dict) -> Command | None:
    cls = _COMMANDS.get(name)
    if cls is None:  # comando de outra versão
        return None
    try:
        for key, kind in _enum_fields(cls).items():
            if values.get(key) is not None:
                values[key] = kind(values[key])
        return cls(**values)
    except (TypeError, ValueError):
        return None


def _decode_body(data: list) -> BodyFrame:
    t, aspect, face, pose = data
    if face is not None:
        face.pop("eyes", None)  # gravações até a 0.15
    return BodyFrame(
        t,
        aspect,
        None if face is None else Face(**face),
        None if pose is None else np.array(pose, dtype=np.float32).reshape(33, 3),
    )


def _decode_frame(data: dict) -> RecordedFrame:
    seq, t, aspect, t_done = data["f"]
    hands = tuple(
        Hand(
            side=side,
            score=score,
            points=np.array(points, dtype=np.float32).reshape(21, 2),
            world=np.array(world, dtype=np.float32).reshape(21, 3),
        )
        for side, score, points, world in data["h"]
    )
    mode, cursor, progress, pinch, *step = data["s"]  # gravações antigas não têm o último
    state = EngineState(
        Mode(mode) if mode in Mode._value2member_map_ else Mode.IDLE,
        None if cursor is None else tuple(cursor),
        progress,
        pinch,
        step=bool(step and step[0]),
    )
    commands = tuple(c for n, v in data["c"] if (c := _decode_command(n, v)) is not None)
    return RecordedFrame(
        HandFrame(seq, t, aspect, hands, t_done),
        state,
        commands,
        bool(data["e"]),
        _decode_body(data["b"]) if "b" in data else None,
    )
