"""Obtenção do modelo do MediaPipe: baixado uma vez e conferido por SHA-256."""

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
    """Devolve o caminho do modelo, baixando-o se faltar ou estiver corrompido."""
    try:
        folder = data_dir() / "models"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / MODEL_NAME
        if target.is_file() and _sha256(target) == MODEL_SHA256:
            if progress:
                progress(1.0)
            return target
        _download(folder, target, progress, timeout)
    except OSError as error:
        raise ModelError(
            f"Não foi possível gravar o modelo de mãos na pasta de dados: {error}"
        ) from error
    return target


def _download(
    folder: Path, target: Path, progress: Callable[[float], None] | None, timeout: float
) -> None:
    # Temporário na mesma pasta para que a troca final seja atômica.
    handle, name = tempfile.mkstemp(dir=folder, suffix=".part")
    temp = Path(name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(handle, "wb") as out:
            try:
                _fetch(out, digest, progress, timeout)
            except (OSError, ValueError, http.client.HTTPException) as error:
                raise ModelError(
                    "Falha ao baixar o modelo de mãos. Verifique a internet e tente de novo "
                    f"(detalhe: {error})."
                ) from error
        if digest.hexdigest() != MODEL_SHA256:
            raise ModelError(
                "O modelo de mãos baixado está incompleto ou foi alterado no caminho "
                "(SHA-256 não confere). Tente de novo em outra rede."
            )
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)


def _fetch(out, digest, progress, timeout: float) -> None:
    deadline = time.monotonic() + _DEADLINE_S
    with urllib.request.urlopen(MODEL_URL, timeout=timeout) as response:
        total = int(response.headers.get("Content-Length") or MODEL_SIZE)
        received = 0
        # read1 devolve o que já chegou, para o prazo total ser conferido mesmo em rede lenta.
        while chunk := response.read1(65536):
            out.write(chunk)
            digest.update(chunk)
            received += len(chunk)
            if received > 4 * MODEL_SIZE:
                raise ValueError("resposta grande demais")
            if time.monotonic() > deadline:
                raise TimeoutError("o download demorou demais")
            if progress and total > 0:
                progress(min(received / total, 1.0))
