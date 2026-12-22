"""Sons curtos de confirmação, gerados aqui e tocados pelo Windows sem segurar ninguém."""

from __future__ import annotations

import logging
import sys
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

RATE = 44_100
# nome: (frequências em sequência, duração de cada uma em s, volume)
TONES = {
    "open": ((520, 780), 0.035, 0.10),
    "tick": ((1500,), 0.012, 0.05),
    "key": ((1250,), 0.010, 0.05),
    "hop": ((1100,), 0.018, 0.06),
    "choose": ((780, 1170), 0.040, 0.12),
    "snap": ((420, 640), 0.045, 0.12),
    "alarm": ((660, 880, 660, 880), 0.16, 0.20),
    "cancel": ((520, 360), 0.045, 0.10),
}


def _wave(notes: tuple[int, ...], seconds: float, volume: float) -> bytes:
    parts = []
    for note in notes:
        t = np.arange(int(RATE * seconds)) / RATE
        fade = np.exp(-t / (seconds / 3)) * np.minimum(t / 0.002, 1)  # sem estalo no começo
        parts.append(np.sin(2 * np.pi * note * t) * fade)
    return (np.concatenate(parts) * volume * 32767).astype("<i2").tobytes()


class Sounds:
    def __init__(self, folder: Path) -> None:
        self.enabled = True
        self._folder = folder
        self._play = None
        if sys.platform != "win32":
            return
        import winsound

        try:
            write_sounds(folder)
        except OSError:
            log.warning("Sem sons", exc_info=True)
            return
        flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
        self._play = lambda path: winsound.PlaySound(path, flags)

    def play(self, name: str) -> None:
        if not self.enabled or self._play is None or name not in TONES:
            return
        try:
            self._play(str(self._folder / f"{name}.wav"))
        except RuntimeError:  # sem saída de som
            log.debug("Som não tocado")


def write_sounds(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, spec in TONES.items():
        with wave.open(str(folder / f"{name}.wav"), "wb") as file:
            file.setnchannels(1)
            file.setsampwidth(2)
            file.setframerate(RATE)
            file.writeframes(_wave(*spec))
