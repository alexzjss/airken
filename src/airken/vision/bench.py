"""Mede o tempo de inferência por delegate: ``python -m airken.vision.bench [arquivo]``."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

from airken.config import VisionConfig
from airken.types import Frame
from airken.vision.model import ModelError, ensure_model
from airken.vision.tracker import HandTracker, TrackerError

_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load_frames(path: Path | None, limit: int) -> list[np.ndarray]:
    """Quadros RGB do arquivo (decodificados antes, para não entrar na medida)."""
    if path is None:
        return [np.zeros((720, 1280, 3), dtype=np.uint8)]
    import cv2  # vem junto com o mediapipe; só o bench precisa

    if path.suffix.lower() in _IMAGE_SUFFIXES:
        # imdecode em vez de imread: imread falha com caminhos acentuados no Windows.
        data = np.fromfile(path, dtype=np.uint8) if path.is_file() else np.empty(0, np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
        return [] if image is None else [cv2.cvtColor(image, cv2.COLOR_BGR2RGB)]
    capture = cv2.VideoCapture(str(path))
    frames = []
    try:
        while len(frames) < limit:
            ok, image = capture.read()
            if not ok:
                break
            frames.append(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
    finally:
        capture.release()
    return frames


def run(delegate: str, model: Path, frames: list[np.ndarray], count: int) -> str:
    tracker = HandTracker(VisionConfig(delegate=delegate), model)
    try:
        times, with_hand = [], 0
        for seq in range(count):
            # Carimbos sintéticos a 30 fps, como num vídeo real.
            frame = Frame(frames[seq % len(frames)], seq, 1.0 + seq / 30)
            start = time.perf_counter()
            result = tracker.process(frame)
            times.append((time.perf_counter() - start) * 1000)
            with_hand += bool(result.hands)
        used = tracker.delegate
    finally:
        tracker.close()
    note = "" if used.lower() == delegate else f" (caiu para {used} no meio)"
    return (
        f"{delegate.upper()}: mediana {np.median(times):.1f} ms, "
        f"p90 {np.percentile(times, 90):.1f} ms, "
        f"mão encontrada em {with_hand}/{count} quadros{note}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mede o tempo de inferência do rastreador.")
    parser.add_argument("arquivo", nargs="?", type=Path, help="imagem ou vídeo com uma mão")
    parser.add_argument("-n", "--quadros", type=int, default=100, help="inferências por delegate")
    args = parser.parse_args(argv)
    count = max(1, args.quadros)

    frames = load_frames(args.arquivo, count)
    if not frames:
        print(f"Não foi possível ler o arquivo: {args.arquivo}", file=sys.stderr)
        return 1
    try:
        model = ensure_model()
    except ModelError as error:
        print(error, file=sys.stderr)
        return 1

    if args.arquivo is None:
        print("Sem arquivo: usando imagem preta, que mede só o detector de palma.")
    height, width = frames[0].shape[:2]
    print(f"Entrada {width}x{height}, {count} inferências por delegate.")
    worked = False
    for delegate in ("gpu", "cpu"):
        try:
            print(run(delegate, model, frames, count))
            worked = True
        except TrackerError as error:
            first = str(error).splitlines()[0]
            print(f"{delegate.upper()}: indisponível. {first[:200]}")
    return 0 if worked else 1


if __name__ == "__main__":
    sys.exit(main())
