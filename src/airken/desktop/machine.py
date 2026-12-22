"""Quanto o PC está trabalhando: processador, memória e disco, em frações de 0 a 1."""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

EVERY = 1.0  # s; o processador só se mede entre dois instantes


@dataclass(frozen=True, slots=True)
class Load:
    cpu: float | None = None
    memory: float | None = None
    disk: float | None = None


class Machine:
    """Barato e sem thread: quem pergunta faz a leitura, no máximo uma vez por segundo."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._load = Load()
        self._read_t = -EVERY
        self._times: tuple[int, int] | None = None

    def load(self) -> Load:
        now = self._clock()
        if now - self._read_t >= EVERY:
            self._read_t = now
            try:
                self._load = Load(self._cpu(), _memory(), _disk())
            except (OSError, ValueError, IndexError):
                self._load = Load()
        return self._load

    def _cpu(self) -> float | None:
        before, self._times = self._times, _times()
        if before is None:
            return None
        idle, total = self._times[0] - before[0], self._times[1] - before[1]
        return min(max(1 - idle / total, 0.0), 1.0) if total > 0 else self._load.cpu


def _times() -> tuple[int, int]:
    """(parado, tudo), numa unidade qualquer."""
    if sys.platform != "win32":
        numbers = [int(n) for n in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
        return numbers[3] + numbers[4], sum(numbers)
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(
        ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
    ):
        raise OSError("GetSystemTimes")
    return idle.value, kernel.value + user.value  # o do kernel já inclui o parado


class _MemoryStatus(ctypes.Structure):
    _fields_ = (
        ("length", ctypes.c_uint32),
        ("load", ctypes.c_uint32),
        *((name, ctypes.c_uint64) for name in ("total", "free", "a", "b", "c", "d", "e")),
    )


def _memory() -> float:
    if sys.platform != "win32":
        lines = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        total, free = (int(lines[name].split()[0]) for name in ("MemTotal", "MemAvailable"))
        return 1 - free / total
    status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx")
    return status.load / 100


def _disk() -> float:
    drive = os.environ.get("SystemDrive", "C:") + "\\" if sys.platform == "win32" else "/"
    usage = shutil.disk_usage(drive)
    return usage.used / usage.total
