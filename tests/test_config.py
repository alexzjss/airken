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


def test_poses_that_were_born_empty_get_their_new_use_once(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{"stage": {"horns": "", "three": "key:enter", "pinky": ""}}', "utf-8")
    config = Config.load(path)
    assert config.stage.horns == "do:draw" and config.stage.three == "key:enter"
    config.stage.horns = ""  # quem as desliga depois disso é obedecido
    config.save(path)
    assert Config.load(path).stage.horns == ""
