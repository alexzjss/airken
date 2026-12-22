"""Iniciar o airken junto com o Windows, pela chave Run do usuário (sem pedir administrador)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# O Gerenciador de Tarefas desativa um item aqui sem apagar o valor da chave Run.
APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
VALUE = "airken"
TRAY_FLAG = "--tray"


def wants_tray(argv: Sequence[str]) -> bool:
    """Iniciado com o Windows: fica só na bandeja, sem abrir o painel."""
    return TRAY_FLAG in argv


def command(executable: str | None = None) -> str:
    """Linha gravada no registro. ``pythonw`` não abre janela de console."""
    python = Path(executable or sys.executable)
    if getattr(sys, "frozen", False):  # instalado: o próprio programa é o executável
        return f'"{python}" {TRAY_FLAG}'
    windowless = python.with_name("pythonw.exe")
    if windowless.exists():
        python = windowless
    return f'"{python}" -m airken {TRAY_FLAG}'


def _registry():
    if sys.platform != "win32":
        return None
    import winreg

    return winreg


def _read(reg, key_path: str):
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, key_path) as key:
            return reg.QueryValueEx(key, VALUE)[0]
    except OSError:
        return None


def _delete(reg, key_path: str) -> None:
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, key_path, 0, reg.KEY_SET_VALUE) as key:
            reg.DeleteValue(key, VALUE)
    except FileNotFoundError:
        pass


def set_start_with_windows(enabled: bool) -> None:
    """Liga ou desliga; fora do Windows não faz nada. Pode levantar ``OSError``."""
    reg = _registry()
    if reg is None:
        return
    if not enabled:
        _delete(reg, RUN_KEY)
        return
    with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
        reg.SetValueEx(key, VALUE, 0, reg.REG_SZ, command())
    _delete(reg, APPROVED_KEY)  # pedido explícito vence uma desativação antiga


def starts_with_windows() -> bool:
    reg = _registry()
    if reg is None or not _read(reg, RUN_KEY):
        return False
    approved = _read(reg, APPROVED_KEY)
    return not (isinstance(approved, bytes) and approved[:1] and approved[0] & 1)
