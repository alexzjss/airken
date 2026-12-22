"""Obtenção dos modelos do MediaPipe: baixados uma vez e conferidos por SHA-256."""

from __future__ import annotations

import hashlib
import http.client
import os
import tempfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from airken.config import data_dir

MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/hand_landmarker/"
    "hand_landmarker/float16/1/hand_landmarker.task"
)
# Fixado: a versão "1" da URL é imutável, então qualquer diferença é corrupção ou adulteração.
MODEL_SHA256 = "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
MODEL_SIZE = 7_819_105
MODEL_NAME = "hand_landmarker.task"

_BASE = "https://storage.googleapis.com/mediapipe-models/"
FACE_URL = _BASE + "face_landmarker/face_landmarker/float16/1/face_landmarker.task"
FACE_SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
FACE_SIZE = 3_758_596
FACE_NAME = "face_landmarker.task"
POSE_URL = _BASE + "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
POSE_SHA256 = "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"
POSE_SIZE = 5_777_746
POSE_NAME = "pose_landmarker_lite.task"

_TIMEOUT_S = 30.0  # por operação de rede
_DEADLINE_S = 600.0  # total: uma conexão que só goteja não pode prender o app para sempre


class ModelError(Exception):
    """Falha ao obter o modelo; a mensagem é em português e pronta para mostrar."""


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def ensure_model(
    progress: Callable[[float], None] | None = None, *, timeout: float = _TIMEOUT_S
) -> Path:
    """Devolve o caminho do modelo de mãos, baixando-o se faltar ou estiver corrompido."""
    spec = (MODEL_NAME, MODEL_URL, MODEL_SHA256, MODEL_SIZE)
    return _ensure(spec, "de mãos", progress, timeout)


def ensure_face_model(
    progress: Callable[[float], None] | None = None, *, timeout: float = _TIMEOUT_S
) -> Path:
    spec = (FACE_NAME, FACE_URL, FACE_SHA256, FACE_SIZE)
    return _ensure(spec, "de rosto", progress, timeout)


def ensure_pose_model(
    progress: Callable[[float], None] | None = None, *, timeout: float = _TIMEOUT_S
) -> Path:
    spec = (POSE_NAME, POSE_URL, POSE_SHA256, POSE_SIZE)
    return _ensure(spec, "de corpo", progress, timeout)


def _ensure(
    spec: tuple[str, str, str, int],
    label: str,
    progress: Callable[[float], None] | None,
    timeout: float,
) -> Path:
    name, url, sha256, size = spec
    try:
        folder = data_dir() / "models"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / name
        if target.is_file() and _sha256(target) == sha256:
            if progress:
                progress(1.0)
            return target
        _download(folder, target, (url, sha256, size), label, progress, timeout)
    except OSError as error:
        raise ModelError(
            f"Não foi possível gravar o modelo {label} na pasta de dados: {error}"
        ) from error
    return target


def _download(
    folder: Path,
    target: Path,
    source: tuple[str, str, int],
    label: str,
    progress: Callable[[float], None] | None,
    timeout: float,
) -> None:
    url, sha256, size = source
    # Temporário na mesma pasta para que a troca final seja atômica.
    handle, name = tempfile.mkstemp(dir=folder, suffix=".part")
    temp = Path(name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(handle, "wb") as out:
            try:
                _fetch(out, digest, url, size, progress, timeout)
            except (OSError, ValueError, http.client.HTTPException) as error:
                raise ModelError(
                    f"Falha ao baixar o modelo {label}. Verifique a internet e tente de novo "
                    f"(detalhe: {error})."
                ) from error
        if digest.hexdigest() != sha256:
            raise ModelError(
                f"O modelo {label} baixado está incompleto ou foi alterado no caminho "
                "(SHA-256 não confere). Tente de novo em outra rede."
            )
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def _fetch(out, digest, url: str, size: int, progress, timeout: float) -> None:
    deadline = time.monotonic() + _DEADLINE_S
    with urllib.request.urlopen(url, timeout=timeout) as response:
        total = int(response.headers.get("Content-Length") or size)
        received = 0
        # read1 devolve o que já chegou, para o prazo total ser conferido mesmo em rede lenta.
        while chunk := response.read1(65536):
            out.write(chunk)
            digest.update(chunk)
            received += len(chunk)
            if received > 4 * size:
                raise ValueError("resposta grande demais")
            if time.monotonic() > deadline:
                raise TimeoutError("o download demorou demais")
            if progress and total > 0:
                progress(min(received / total, 1.0))
