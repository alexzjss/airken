from airken.config import Config


def test_ida_e_volta(tmp_path):
    path = tmp_path / "config.json"
    config = Config()
    config.gestures.pointer_speed = 0.1
    config.save(path)
    assert Config.load(path) == config


def test_valores_invalidos_viram_padrao(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"capture": {"port": "x", "fps": 30, "zzz": 1}, "gestures": 3}')
    config = Config.load(path)
    assert config.capture.port == 8443
    assert config.capture.fps == 30
    path.write_text("{quebrado")
    assert Config.load(path) == Config()
