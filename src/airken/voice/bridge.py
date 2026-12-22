"""Roda DENTRO do Python do Flyboard, em processo separado, e conversa com o airken por linhas JSON.

Assim o airken não carrega os modelos de fala nem depende das bibliotecas do Flyboard, e as teclas
dele (F8 e F9 são de ambos) nunca brigam. O Flyboard ainda muda bastante: aqui só se usa a
montagem (``build``), o núcleo (``kernel.handle``) e a transcrição, conferindo o que existe.

Este arquivo não importa nada do airken.
"""

from __future__ import annotations

import inspect
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

RATE, FRAME = 16_000, 320  # 20 ms
SILENCE = 0.9  # s calado depois de falar encerra sozinho
NOTHING = 6.0  # s sem voz alguma desiste
LONGEST = 45.0
LLAMA_PORT = 8091
SERVER_WAIT = 90.0

_out = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
_out_lock = threading.Lock()


def send(event: str, **data) -> None:
    with _out_lock:
        try:
            _out.write(json.dumps({"ev": event, **data}, ensure_ascii=False) + "\n")
            _out.flush()
        except (OSError, ValueError):
            os._exit(0)  # o airken fechou


class Questions:
    """O ``UserIO`` do Flyboard: quem responde é a mão, no airken."""

    def __init__(self) -> None:
        self._answers: queue.Queue[tuple[int, bool]] = queue.Queue()
        self._number = 0

    def confirm(self, prompt: str) -> bool:
        self._number += 1
        send("ask", id=self._number, text=str(prompt))
        deadline = time.monotonic() + 30
        while (left := deadline - time.monotonic()) > 0:
            try:
                number, yes = self._answers.get(timeout=left)
            except queue.Empty:
                break
            if number == self._number:  # uma resposta atrasada não vale para a pergunta nova
                return yes
        return False

    def answer(self, number: int, yes: bool) -> None:
        self._answers.put((number, yes))

    def notify(self, message: str) -> None:
        send("say", text=str(message))


class Listener:
    """O microfone só fica aberto enquanto se fala."""

    def __init__(self, stt, on_text) -> None:
        self._stt, self._on_text = stt, on_text
        self._stop = threading.Event()
        self._discard = False
        self._heard = threading.Event()  # acabou de gravar; falta só transcrever
        self._thread: threading.Thread | None = None

    def start(self, mode: str) -> None:
        if self._thread and self._thread.is_alive():
            if not self._heard.is_set():
                return  # já está ouvindo
            self._thread.join(timeout=5)
        self._heard.clear()
        self._stop.clear()
        self._discard = False
        self._thread = threading.Thread(target=self._run, args=(mode,), daemon=True)
        self._thread.start()

    def stop(self, discard: bool) -> None:
        self._discard = self._discard or discard
        self._stop.set()

    def _run(self, mode: str) -> None:
        try:
            pcm = self._record()
        except Exception as error:
            send("heard", text="", mode=mode, error=f"Microfone indisponível: {error}")
            return
        finally:
            self._heard.set()
        if self._discard:
            return
        send("thinking")
        try:
            text = self._stt.transcribe(pcm).strip() if pcm else ""
        except Exception as error:
            send("heard", text="", mode=mode, error=f"Falha ao reconhecer a fala: {error}")
            return
        if not self._discard:
            self._on_text(text, mode)

    def _record(self) -> bytes:
        import sounddevice

        voiced = _voice_detector()
        audio, first, last = bytearray(), None, 0.0
        with sounddevice.RawInputStream(
            samplerate=RATE, blocksize=FRAME, channels=1, dtype="int16"
        ) as stream:
            began = time.monotonic()
            while not self._stop.is_set():
                frame = bytes(stream.read(FRAME)[0])
                audio += frame
                now = time.monotonic() - began
                if voiced(frame):
                    first, last = first if first is not None else now, now
                if first is None and now > NOTHING:
                    return b""
                if first is not None and now - last > SILENCE or now > LONGEST:
                    break
        return bytes(audio) if first is not None else b""


def _voice_detector():
    try:
        import webrtcvad

        vad = webrtcvad.Vad(2)
        return lambda frame: vad.is_speech(frame, RATE)
    except ImportError:
        import array

        def loud(frame: bytes) -> bool:
            samples = array.array("h", frame)
            return sum(abs(s) for s in samples) / len(samples) > 500

        return loud


def _server_up() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{LLAMA_PORT}/health", timeout=1) as reply:
            return reply.status == 200
    except OSError:
        return False


def _start_server(root: Path) -> subprocess.Popen | None:
    """O mesmo servidor de ``scripts/start_flyboard.ps1``, com os modelos que ele cita."""
    found = sorted((root / "tools" / "llama").rglob("llama-server*"))
    program = next((p for p in found if p.suffix in ("", ".exe")), None)
    script = root / "scripts" / "start_flyboard.ps1"
    text = script.read_text("utf-8", "replace") if script.exists() else ""

    def named(variable: str, pattern: str) -> Path | None:
        if match := re.search(rf"\${variable}\s*=\s*'([^']+)'", text):
            path = root / match[1].replace("\\", "/")
            if path.is_file():
                return path
        files = [p for p in sorted((root / "models" / "flyboard").glob(pattern))]
        files = [p for p in files if ("mmproj" in p.name) == (variable == "mmproj")]
        return files[-1] if files else None

    model, projector = named("model", "*.gguf"), named("mmproj", "*mmproj*.gguf")
    if program is None or model is None:
        return None
    layers = "99" if _has_gpu(root) else "0"
    args = [str(program), "-m", str(model), "--host", "127.0.0.1", "--port", str(LLAMA_PORT)]
    args += ["--alias", "holo", "--jinja", "-c", "2048", "-np", "1", "-ngl", layers]
    args += ["--mmproj", str(projector)] if projector else []
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(
        args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags
    )
    deadline = time.monotonic() + SERVER_WAIT
    while time.monotonic() < deadline and process.poll() is None:
        if _server_up():
            return process
        time.sleep(0.5)
    process.kill()
    return None


def _has_gpu(root: Path) -> bool:
    try:
        return (root / "tools" / "llama" / "backend.txt").read_text().strip() != "cpu"
    except OSError:
        return False


def _build(root: Path, io: Questions, cancel):
    from flyboard.app.build import build

    accepted = inspect.signature(build).parameters
    models = root / "models" / "stt"
    speech = models / "faster-whisper-small"
    if not speech.is_dir():
        speech = next((p for p in sorted(models.glob("*")) if p.is_dir()), speech)
    options = {
        "platform": "windows" if sys.platform == "win32" else "auto",
        "skills": root / ".flyboard" / "skills",
        "journal": root / ".flyboard" / "journal.jsonl",
        "stt_model": speech,
        "stt_device": "cuda" if _has_gpu(root) else "cpu",
        "cancel": cancel,
    }
    if "vision_port" not in accepted:  # até dezembro de 2026 a calibração vinha de quem chama
        calibration = root / "configs" / "holo-fly-l9-q4_k_m-calibration.json"
        options["calibration"] = calibration if calibration.is_file() else None
    product = build(io, **{k: v for k, v in options.items() if k in accepted})
    if product.stt is None and speech.is_dir():  # sem as DLLs da CUDA, a CPU ainda serve
        from flyboard.speech.engines import FasterWhisper

        try:
            product.stt = FasterWhisper(speech, device="cpu")
        except Exception as error:
            send("log", text=f"fala indisponível: {error}")
    return product


def main() -> int:
    root = Path(sys.argv[1]).resolve()
    os.chdir(root)
    sys.path.insert(0, str(root))
    sys.stdout = sys.stderr  # nada além do protocolo pode sair pelo canal
    from flyboard.core.safety import CancelToken
    from flyboard.speech import COMMAND, DICTATION, Utterance

    io, cancel = Questions(), CancelToken()
    server = None if _server_up() else _start_server(root)
    jobs: queue.Queue[tuple[str, str] | None] = queue.Queue()
    built: queue.Queue = queue.Queue()

    def work() -> None:
        # Montar, usar e fechar na mesma thread: a UI Automation e o navegador exigem isso
        try:
            product = _build(root, io, cancel)
        except Exception as error:
            built.put(error)
            return
        built.put(product)
        try:
            while (job := jobs.get()) is not None:
                text, mode = job
                try:
                    kind = DICTATION if mode == "dictation" else COMMAND
                    outcome = product.kernel.handle(Utterance(text, kind))
                    reason = getattr(outcome, "reason", "")
                    send("done", ok=bool(outcome and outcome.ok), reason=str(reason or ""))
                except Exception as error:
                    send("done", ok=False, reason=f"{type(error).__name__}: {error}")
        finally:
            product.close()

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    product = built.get()
    if isinstance(product, Exception):
        if server is not None:
            server.kill()
        raise product
    listener = None
    if product.stt is not None:
        listener = Listener(product.stt, lambda text, mode: send("heard", text=text, mode=mode))
    origin = getattr(product, "origin", {})
    send("ready", speech=listener is not None, model=origin.get("policy") == "real")
    try:
        for line in sys.stdin:
            request = json.loads(line)
            match request.get("do"):
                case "listen" if listener:
                    listener.start(request.get("mode", "command"))
                case "stop" if listener:
                    listener.stop(discard=bool(request.get("discard")))
                case "run":
                    jobs.put((request["text"], request.get("mode", "command")))
                case "answer":
                    io.answer(int(request["id"]), bool(request["yes"]))
                case "cancel":
                    while not jobs.empty():  # o que ainda esperava também não vale mais
                        jobs.get_nowait()
                    cancel.cancel()
                    if listener:
                        listener.stop(discard=True)
                case "quit":
                    break
    finally:
        cancel.cancel()
        jobs.put(None)
        worker.join(timeout=4)
        if server is not None:
            server.kill()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:
        send("failed", text=f"{type(error).__name__}: {error}")
        raise
