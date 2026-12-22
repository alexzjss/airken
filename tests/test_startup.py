"""Iniciar com o Windows, com um registro de mentira."""

import sys

import pytest

from airken import startup


class Key(dict):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeRegistry:
    HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = "HKCU", 2, 1

    def __init__(self):
        self.keys = {}

    def OpenKey(self, root, path, reserved=0, access=0):
        if path not in self.keys:
            raise FileNotFoundError(path)
        return self.keys[path]

    def CreateKeyEx(self, root, path, reserved=0, access=0):
        return self.keys.setdefault(path, Key())

    def QueryValueEx(self, key, name):
        if name not in key:
            raise FileNotFoundError(name)
        return key[name], self.REG_SZ

    def SetValueEx(self, key, name, reserved, kind, value):
        key[name] = value

    def DeleteValue(self, key, name):
        if name not in key:
            raise FileNotFoundError(name)
        del key[name]


@pytest.fixture
def registry(monkeypatch):
    fake = FakeRegistry()
    monkeypatch.setattr(startup, "_registry", lambda: fake)
    return fake


def test_enable_and_disable(registry):
    assert not startup.starts_with_windows()
    startup.set_start_with_windows(False)  # já desligado, sem chave nenhuma
    startup.set_start_with_windows(True)
    assert startup.starts_with_windows()
    assert registry.keys[startup.RUN_KEY]["airken"] == startup.command()
    startup.set_start_with_windows(False)
    assert not startup.starts_with_windows()


def test_disabled_in_task_manager(registry):
    startup.set_start_with_windows(True)
    registry.keys[startup.APPROVED_KEY] = Key(airken=b"\x03" + bytes(11))
    assert not startup.starts_with_windows()
    startup.set_start_with_windows(True)
    assert startup.starts_with_windows()


def test_command_uses_pythonw_with_quotes(tmp_path):
    scripts = tmp_path / "Meu Projeto" / ".venv" / "Scripts"
    scripts.mkdir(parents=True)
    (scripts / "pythonw.exe").touch()
    line = startup.command(str(scripts / "python.exe"))
    assert line == f'"{scripts / "pythonw.exe"}" -m airken --tray'
    assert startup.wants_tray(["airken", "--tray"]) and not startup.wants_tray(["airken"])


@pytest.mark.skipif(sys.platform == "win32", reason="mexeria no registro real")
def test_no_op_off_windows():
    startup.set_start_with_windows(True)
    assert not startup.starts_with_windows()
